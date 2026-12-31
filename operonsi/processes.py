"""Own and stop process trees, never select processes by executable name."""
from contextlib import contextmanager
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil


class _WindowsJob:
    """Kernel ownership survives the installer parent exiting before its child."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64),
                        ('flags', wintypes.DWORD), ('min_working_set', ctypes.c_size_t),
                        ('max_working_set', ctypes.c_size_t), ('active_processes', wintypes.DWORD),
                        ('affinity', ctypes.c_size_t), ('priority', wintypes.DWORD),
                        ('scheduling', wintypes.DWORD)]

        class Limits(ctypes.Structure):
            _fields_ = [('basic', BasicLimits), ('io', ctypes.c_uint64 * 6),
                        ('process_memory', ctypes.c_size_t), ('job_memory', ctypes.c_size_t),
                        ('peak_process_memory', ctypes.c_size_t), ('peak_job_memory', ctypes.c_size_t)]

        self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                     ctypes.c_void_p, wintypes.DWORD]
        self.api.SetInformationJobObject.restype = wintypes.BOOL
        self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.api.AssignProcessToJobObject.restype = wintypes.BOOL
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.CloseHandle.restype = wintypes.BOOL
        self.api.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.api.TerminateJobObject.restype = wintypes.BOOL
        self.api.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                       ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
        self.api.QueryInformationJobObject.restype = wintypes.BOOL
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = Limits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def attach(self, process):
        import ctypes
        if not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None

    def active_processes(self):
        """Query containment, including children whose original parent exited."""
        import ctypes
        from ctypes import wintypes
        class Accounting(ctypes.Structure):
            _fields_ = [('times', ctypes.c_int64 * 4), ('page_faults', wintypes.DWORD),
                        ('total', wintypes.DWORD), ('active', wintypes.DWORD),
                        ('terminated', wintypes.DWORD)]
        value = Accounting()
        if not self.handle or not self.api.QueryInformationJobObject(
                self.handle, 1, ctypes.byref(value), ctypes.sizeof(value), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(value.active)

    def stop(self):
        import ctypes
        from ctypes import wintypes

        class Accounting(ctypes.Structure):
            _fields_ = [('times', ctypes.c_int64 * 4), ('page_faults', wintypes.DWORD),
                        ('total', wintypes.DWORD), ('active', wintypes.DWORD),
                        ('terminated', wintypes.DWORD)]

        if not self.api.TerminateJobObject(self.handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())
        deadline = time.monotonic() + 5
        while True:
            accounting = Accounting()
            if not self.api.QueryInformationJobObject(self.handle, 1, ctypes.byref(accounting),
                                                       ctypes.sizeof(accounting), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if not accounting.active:
                return
            if time.monotonic() >= deadline:
                raise TimeoutError('Owned installer processes did not stop')
            time.sleep(.01)


@contextmanager
def owned_process(args, **options):
    """Bound an installer and its descendants to one cancellable operation.

    Windows starts suspended until attached to a nested job, eliminating the
    spawn-before-registration race. POSIX gives the operation its own session.
    Always stop descendants before closing pipes: an orphan may hold them open.
    """
    owner = _WindowsJob() if os.name == 'nt' else None
    if owner:
        options['creationflags'] = options.get('creationflags', 0) | 0x00000004
        # Explicit lpApplicationName avoids Windows' MAX_PATH limit when it
        # would otherwise parse an absolute executable out of the command line.
        if (not options.get('executable') and not options.get('shell')
                and isinstance(args, (list, tuple)) and args and os.path.isabs(args[0])):
            from operonsi.bytecode import executable_path
            options['executable'] = executable_path(args[0])
    else:
        options['start_new_session'] = True
    process = None
    try:
        with subprocess.Popen(args, **options) as process:
            try:
                if owner:
                    owner.attach(process)
                    psutil.Process(process.pid).resume()
                yield process
            finally:
                if owner:
                    try:
                        owner.stop()
                    finally:
                        owner.close()
                else:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=5)
    finally:
        if owner:
            owner.close()
            if process is not None and process.returncode is not None:
                # Popen otherwise waits for GC to release this native handle;
                # an exception traceback can keep the terminated PID alive.
                process._handle.Close()
                try:
                    psutil.Process(process.pid).wait(timeout=1)
                except psutil.NoSuchProcess:
                    pass


def stop_tree(process):
    if process.poll() is not None:
        return
    try:
        root = psutil.Process(process.pid)
        # Stop dispatch before enumerating descendants. Then freeze children
        # before terminating them, so a worker cannot spawn a replacement.
        root.suspend()
        children = root.children(recursive=True)
        for child in children:
            try: child.suspend()
            except psutil.NoSuchProcess: pass
        for child in reversed(children):
            try: child.kill()
            except psutil.NoSuchProcess: pass
        process.kill()
        process.wait(timeout=10)
        psutil.wait_procs(children, timeout=5)
    except psutil.NoSuchProcess:
        process.wait(timeout=10)
    finally:
        if process.poll() is None:
            try: psutil.Process(process.pid).resume()
            except psutil.NoSuchProcess: pass


# ------------------------------------------------------- tree registry ----
#
# A tree owns every process it starts: jobs, the service host, MCP helpers and
# the on-demand gateway.  Each tree has one registry file inside the fixed
# root's runtime area (<root>/run/processes/<tree_fp>.json), next to the run
# lease run/trees/<tree_fp>.lock, so no process writes runtime state into a
# versioned tree directory.  Entries carry the start token (create time) and
# argv so a stale PID that the OS reused is never signalled by accident.

REGISTRY_SCHEMA = "operonsi-tree-processes/1"
_LIVE = {}
_LIVE_LOCK = threading.Lock()
_LOCK_TIMEOUT = 30.0


def _safe_key(tree_fp):
    safe = "".join(char for char in str(tree_fp or "") if char.isalnum() or char in "-_.")
    return safe or "root"


def registry_path(root, tree_fp=None):
    """Where one tree's process registry lives (never inside the tree)."""
    return Path(root) / "run" / "processes" / (_safe_key(tree_fp) + ".json")


def registry_lock_path(root, tree_fp=None):
    return registry_path(root, tree_fp).with_suffix(".json.lock")


def resolve_tree_identity(code_root=None):
    """Return (fixed_root, tree_fp) for the running tree, else (None, "").

    OPERONSI_FIXED_ROOT/OPERONSI_TREE_FP let an installer or a supervised worker
    state its tree explicitly; otherwise a directory installed below
    <root>/versions/ is resolved through trees.json.  A development checkout
    has no tree and therefore no registry.
    """
    env_root = os.environ.get("OPERONSI_FIXED_ROOT", "").strip()
    env_tree = os.environ.get("OPERONSI_TREE_FP", "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve(), env_tree
    code = Path(code_root or Path(__file__).resolve().parents[1]).resolve()
    versions = code.parent
    if versions.name != "versions":
        return None, ""
    root = versions.parent
    try:
        from .tree_registry import TreeRegistry
        for record in TreeRegistry(root).trees():
            try:
                if Path(str(record.get("path") or "")).resolve() == code:
                    return root.resolve(), str(record.get("tree_fp") or "")
            except OSError:
                continue
    except Exception:
        return None, ""
    return root.resolve(), ""


def _identity(tree_fp=None, root=None, code_root=None):
    if root is not None:
        return Path(root).expanduser().resolve(), str(tree_fp or "")
    resolved_root, resolved_tree = resolve_tree_identity(code_root)
    if tree_fp is not None:
        resolved_tree = str(tree_fp)
    return resolved_root, resolved_tree


def _empty_document(root, tree_fp):
    return {"schema": REGISTRY_SCHEMA, "tree_fp": str(tree_fp or ""),
            "root": str(root) if root is not None else "", "updated_at": 0,
            "processes": {}}


def _read_document(root, tree_fp):
    try:
        document = json.loads(registry_path(root, tree_fp).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_document(root, tree_fp)
    if not isinstance(document, dict) or not isinstance(document.get("processes"), dict):
        return _empty_document(root, tree_fp)
    return document


def _update(root, tree_fp, mutate):
    """Locked read-modify-write of one registry with an atomic replace."""
    from .engine.fs import FileLock, atomic_json
    with FileLock(registry_lock_path(root, tree_fp), timeout=_LOCK_TIMEOUT):
        document = _read_document(root, tree_fp)
        mutate(document)
        document["schema"] = REGISTRY_SCHEMA
        document["tree_fp"] = str(tree_fp or "")
        document["root"] = str(root)
        document["updated_at"] = time.time()
        atomic_json(registry_path(root, tree_fp), document)
        return document


def _proc_start_token(pid):
    """Kernel start identity; compared so a recycled PID is never killed."""
    try:
        return "psutil:%.6f" % psutil.Process(int(pid)).create_time()
    except Exception:
        pass
    try:
        fields = Path("/proc/%d/stat" % int(pid)).read_text(encoding="utf-8").split()
        return "proc:" + fields[21]
    except (OSError, IndexError, ValueError):
        return ""


def _posix_cmdline(pid):
    try:
        raw = Path("/proc/%d/cmdline" % int(pid)).read_bytes()
    except OSError:
        return None
    parts = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
    return parts or None


def _windows_probe(pid):
    """tasklist/wmic fallback used only when psutil cannot read the process."""
    try:
        listed = subprocess.run(["tasklist", "/FI", "PID eq %d" % int(pid),
                                 "/FO", "CSV", "/NH"], capture_output=True,
                                text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return {"alive": None, "cmdline": None, "start_token": ""}
    output = (listed.stdout or "").strip()
    if listed.returncode != 0 or not output or "No tasks" in output or "INFO:" in output:
        return {"alive": False, "cmdline": None, "start_token": ""}
    try:
        detail = subprocess.run(["wmic", "process", "where", "processid=%d" % int(pid),
                                 "get", "commandline", "/format:list"],
                                capture_output=True, text=True, timeout=5)
        for line in (detail.stdout or "").splitlines():
            if line.strip().startswith("CommandLine="):
                value = line.split("=", 1)[1].strip()
                return {"alive": True, "cmdline": [value] if value else None,
                        "start_token": ""}
    except (OSError, subprocess.SubprocessError):
        pass
    return {"alive": True, "cmdline": None, "start_token": ""}


def probe_process(pid):
    """Best-effort state of one PID; never signals it.

    alive is None only when the platform cannot answer at all, and an
    unreadable command line stays None so callers choose the safe branch.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return {"alive": False, "cmdline": None, "start_token": ""}
    if pid <= 0:
        return {"alive": False, "cmdline": None, "start_token": ""}
    try:
        process = psutil.Process(pid)
        if process.status() == getattr(psutil, "STATUS_ZOMBIE", "zombie"):
            return {"alive": False, "cmdline": None, "start_token": ""}
        return {"alive": True, "cmdline": list(process.cmdline()) or None,
                "start_token": "psutil:%.6f" % process.create_time()}
    except psutil.NoSuchProcess:
        return {"alive": False, "cmdline": None, "start_token": ""}
    except psutil.AccessDenied:
        token = _proc_start_token(pid)
        cmdline = _posix_cmdline(pid) if os.name != "nt" else None
        return {"alive": True, "cmdline": cmdline, "start_token": token}
    except Exception:
        if os.name == "nt":
            return _windows_probe(pid)
    if os.name == "nt":
        return _windows_probe(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return {"alive": False, "cmdline": None, "start_token": ""}
    except PermissionError:
        pass
    except OSError:
        return {"alive": False, "cmdline": None, "start_token": ""}
    return {"alive": True, "cmdline": _posix_cmdline(pid),
            "start_token": _proc_start_token(pid)}


def _command_matches(recorded, current):
    """True/False for a decision, None when argv is unreadable."""
    recorded = [str(item) for item in (recorded or [])]
    if not recorded or not current:
        return None
    current = [str(item) for item in current]
    if current == recorded:
        return True
    if len(current) >= len(recorded) and os.path.basename(current[0]) == os.path.basename(recorded[0]):
        if current[1:len(recorded)] == recorded[1:]:
            return True
    # Shebang launchers insert the interpreter before a script path.
    if len(recorded) == 1 and recorded[0] in current:
        return True
    return False


def _classify(entry, probe):
    """dead / managed / foreign / unverified; only managed may be signalled."""
    if not probe.get("alive"):
        return "dead"
    recorded_token = str(entry.get("start_token") or "")
    current_token = str(probe.get("start_token") or "")
    if recorded_token and current_token and recorded_token != current_token:
        return "foreign"
    match = _command_matches(entry.get("cmd") or [], probe.get("cmdline"))
    if match is True:
        return "managed"
    if match is False:
        return "foreign"
    if recorded_token and current_token == recorded_token:
        return "managed"
    return "unverified"


def register_process(root, tree_fp, pid, *, kind="job", label="", cmd=None,
                     owner_pid=None, pgid=None, started_at=None, start_token=None):
    """Record one live child atomically before it does any work."""
    root = Path(root).expanduser().resolve()
    pid = int(pid)
    probe = probe_process(pid)
    cmd = [str(item) for item in (cmd or [])]
    entry = {
        "pid": pid,
        "pgid": int(pgid if pgid is not None else pid),
        "kind": str(kind),
        "label": str(label or (os.path.basename(cmd[0]) if cmd else "%s:%d" % (kind, pid))),
        "cmd": cmd,
        "started_at": float(started_at if started_at is not None else time.time()),
        "start_token": str(start_token if start_token is not None else (probe.get("start_token") or "")),
        "owner_pid": int(owner_pid if owner_pid is not None else os.getpid()),
        "cwd": None,
    }
    _update(root, tree_fp, lambda document: document["processes"].__setitem__(str(pid), entry))
    return entry


def unregister_process(root, tree_fp, pid, started_at=None):
    """Drop one PID; a newer entry for the same PID is left alone."""
    root = Path(root).expanduser().resolve()
    pid = int(pid)

    def mutate(document):
        entry = document["processes"].get(str(pid))
        if entry is None:
            return
        if started_at is not None and abs(float(entry.get("started_at") or 0.0) - float(started_at)) > 1e-6:
            return
        document["processes"].pop(str(pid), None)

    _update(root, tree_fp, mutate)


def _start_reaper(process, root, tree_fp, pid, started_at):
    """Wait for one child in a daemon thread and drop its registry entry."""
    key = (str(root), _safe_key(tree_fp), int(pid))
    with _LIVE_LOCK:
        _LIVE[key] = process

    def reap():
        try:
            process.wait()
        except Exception:
            pass
        finally:
            with _LIVE_LOCK:
                _LIVE.pop(key, None)
            try:
                unregister_process(root, tree_fp, pid, started_at)
            except Exception:
                pass

    threading.Thread(target=reap, name="operonsi-process-reaper", daemon=True).start()


def _same_group(pid, pgid):
    if os.name == "nt":
        return int(pgid) == int(pid)
    try:
        return os.getpgid(int(pid)) == int(pgid)
    except OSError:
        return False


def _windows_stop(pid, force):
    try:
        process = psutil.Process(int(pid))
        children = process.children(recursive=True)
        for child in reversed(children):
            try:
                child.kill() if force else child.terminate()
            except psutil.Error:
                pass
        process.kill() if force else process.terminate()
    except psutil.Error:
        return False
    return True


def _signal_entry(entry, force):
    """Signal one managed process group; returns sigterm/ctrl_break/sigkill/..."""
    pid = int(entry.get("pid") or 0)
    pgid = int(entry.get("pgid") or pid)
    if pid <= 0:
        return "gone"
    if os.name == "nt":
        if not force:
            try:
                os.kill(pid, signal.CTRL_BREAK_EVENT)
                return "ctrl_break"
            except (AttributeError, OSError, ValueError):
                pass
        return "kill" if _windows_stop(pid, force) else "gone"
    wanted = "sigkill" if force else "sigterm"
    number = signal.SIGKILL if force else signal.SIGTERM
    if pgid > 1 and _same_group(pid, pgid):
        try:
            os.killpg(pgid, number)
            return wanted
        except ProcessLookupError:
            return "gone"
        except PermissionError:
            pass
    try:
        os.kill(pid, number)
        return wanted
    except ProcessLookupError:
        return "gone"
    except PermissionError:
        return "denied"


def _stop_entries(entries, timeout):
    """TERM every managed entry, wait, then KILL survivors; report each one."""
    timeout = max(0.0, float(timeout))
    signals = {}
    for entry in entries:
        signals[int(entry["pid"])] = _signal_entry(entry, force=False)

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(probe_process(entry["pid"]).get("alive") for entry in entries):
            break
        time.sleep(0.05)

    for entry in entries:
        if probe_process(entry["pid"]).get("alive"):
            outcome = _signal_entry(entry, force=True)
            if outcome != "gone":
                signals[int(entry["pid"])] = outcome

    deadline = time.monotonic() + max(timeout, 1.0)
    while time.monotonic() < deadline:
        if not any(probe_process(entry["pid"]).get("alive") for entry in entries):
            break
        time.sleep(0.05)

    results, remaining = [], []
    for entry in entries:
        pid = int(entry["pid"])
        alive = bool(probe_process(pid).get("alive"))
        item = {"pid": pid, "pgid": int(entry.get("pgid") or pid),
                "kind": entry.get("kind"), "label": entry.get("label"),
                "signal": signals.get(pid), "alive": alive}
        results.append(item)
        if alive:
            remaining.append(item)
    return results, remaining


def spawn_managed(argv, *, kind="job", tree_fp=None, root=None, code_root=None,
                  cwd=None, env=None, label=None, register=None, **options):
    """Spawn one child owned by its tree and register it before returning.

    POSIX children get their own session (process group); Windows children get
    CREATE_NEW_PROCESS_GROUP and start without a console.  Registration is
    best effort: a registry failure never turns a successful spawn into an
    exception, and the child still belongs to the tree session.
    """
    argv = [str(item) for item in argv]
    if not argv:
        raise ValueError("spawn_managed requires argv")
    resolved_root, resolved_tree = _identity(tree_fp, root, code_root)
    options = dict(options)
    if os.name == "nt":
        options["creationflags"] = int(options.get("creationflags") or 0) | \
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | \
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
        options.setdefault("stdin", subprocess.DEVNULL)
    else:
        options["start_new_session"] = True
    process = subprocess.Popen(argv, cwd=None if cwd is None else str(cwd),
                               env=None if env is None else dict(env), **options)
    should_register = (resolved_root is not None) if register is None else bool(register)
    entry = None
    started_at = time.time()
    if should_register:
        try:
            entry = register_process(resolved_root, resolved_tree, process.pid, kind=kind,
                                     label=label or os.path.basename(argv[0]), cmd=argv,
                                     owner_pid=os.getpid(), pgid=process.pid,
                                     started_at=started_at)
            started_at = entry.get("started_at") or started_at
        except Exception:
            entry = None
    _start_reaper(process, resolved_root, resolved_tree, process.pid, started_at)
    return process


def terminate_tree(tree_fp=None, root=None, *, timeout=5.0, kinds=None,
                   code_root=None, reason="tree_close"):
    """Terminate every managed process of one tree and prune its registry.

    Processes are only signalled when their start token and command line still
    match the registry entry.  A live PID whose argv cannot be verified is
    reported under ``unverified`` and left running; it is pruned from the
    registry so a later PID that reuses the number is never killed.
    Entries are claimed by jobs first, then helpers, gateway and service so a
    closing tree stops accepting work before its gateway disappears.
    """
    resolved_root, resolved_tree = _identity(tree_fp, root, code_root)
    result = {"tree_fp": resolved_tree or None,
              "root": str(resolved_root) if resolved_root is not None else None,
              "reason": reason, "terminated": [], "unverified": [],
              "pruned": [], "skipped": [], "remaining": []}
    if resolved_root is None:
        result["skipped"].append({"pid": None, "reason": "no_tree_identity"})
        return result

    document = _read_document(resolved_root, resolved_tree)
    wanted = None if kinds is None else {str(kind) for kind in kinds}
    targets, remove = [], []
    for key, entry in list(document["processes"].items()):
        if wanted is not None and str(entry.get("kind")) not in wanted:
            continue
        pid = int(entry.get("pid") or key)
        if pid == os.getpid():
            result["skipped"].append({"pid": pid, "kind": entry.get("kind"),
                                      "reason": "current_process"})
            continue
        verdict = _classify(entry, probe_process(pid))
        if verdict == "dead":
            result["pruned"].append({"pid": pid, "kind": entry.get("kind")})
            remove.append((pid, entry))
        elif verdict == "managed":
            targets.append(entry)
        else:
            result["unverified"].append({"pid": pid, "kind": entry.get("kind"),
                                         "label": entry.get("label"), "verdict": verdict})
            remove.append((pid, entry))

    order = {"job": 0, "mcp": 1, "gateway": 2, "serve": 3, "service": 3}
    targets.sort(key=lambda entry: (order.get(str(entry.get("kind")), 2),
                                    -float(entry.get("started_at") or 0.0)))
    if targets:
        stopped, remaining = _stop_entries(targets, timeout)
        result["terminated"] = [item for item in stopped if not item["alive"]]
        result["remaining"] = remaining
        remove.extend((int(entry["pid"]), entry) for entry in targets)

    def mutate(document):
        for pid, entry in remove:
            current = document["processes"].get(str(pid))
            if current is not None and float(current.get("started_at") or 0.0) == \
                    float(entry.get("started_at") or 0.0):
                document["processes"].pop(str(pid), None)

    try:
        _update(resolved_root, resolved_tree, mutate)
    except Exception as error:
        result["registry_error"] = "%s: %s" % (type(error).__name__, error)
    return result


def list_processes(tree_fp=None, root=None, *, code_root=None):
    """Registry entries of one tree with their live/unverified verdict."""
    resolved_root, resolved_tree = _identity(tree_fp, root, code_root)
    if resolved_root is None:
        return {"tree_fp": resolved_tree or None, "root": None, "registry": None,
                "alive": 0, "processes": []}
    document = _read_document(resolved_root, resolved_tree)
    processes = []
    for key, entry in sorted(document["processes"].items(),
                             key=lambda item: int(item[1].get("pid") or 0)):
        pid = int(entry.get("pid") or key)
        probe = probe_process(pid)
        started_at = float(entry.get("started_at") or time.time())
        processes.append({
            "pid": pid,
            "pgid": int(entry.get("pgid") or pid),
            "kind": entry.get("kind"),
            "label": entry.get("label"),
            "cmd": list(entry.get("cmd") or []),
            "owner_pid": entry.get("owner_pid"),
            "started_at": entry.get("started_at"),
            "uptime": max(0.0, time.time() - started_at),
            "alive": bool(probe.get("alive")),
            "verdict": _classify(entry, probe),
        })
    return {"tree_fp": resolved_tree or None, "root": str(resolved_root),
            "registry": str(registry_path(resolved_root, resolved_tree)),
            "alive": sum(1 for item in processes if item["alive"]),
            "processes": processes}


def count_processes(tree_fp=None, root=None, **options):
    return list_processes(tree_fp, root, **options)["alive"]


def sweep(tree_fp=None, root=None, *, timeout=5.0, code_root=None):
    """Clean up children left behind by a parent that already exited.

    A child is an orphan when its registry entry says the owner PID is gone;
    live children of a live owner (a concurrent run, or this process) are
    retained.  Dead entries and untrusted entries are pruned without signals.
    """
    resolved_root, resolved_tree = _identity(tree_fp, root, code_root)
    result = {"tree_fp": resolved_tree or None,
              "root": str(resolved_root) if resolved_root is not None else None,
              "killed": [], "orphans": [], "unverified": [], "retained": [],
              "remaining": []}
    if resolved_root is None:
        return result
    document = _read_document(resolved_root, resolved_tree)
    entries, remove = [], []
    for key, entry in list(document["processes"].items()):
        pid = int(entry.get("pid") or key)
        probe = probe_process(pid)
        if not probe.get("alive"):
            result["orphans"].append({"pid": pid, "kind": entry.get("kind")})
            remove.append(entry)
            continue
        owner = entry.get("owner_pid")
        owner_alive = False
        if owner is not None:
            owner_alive = int(owner) == os.getpid() or bool(probe_process(owner).get("alive"))
        if owner_alive:
            result["retained"].append({"pid": pid, "kind": entry.get("kind"),
                                       "owner_pid": owner})
            continue
        verdict = _classify(entry, probe)
        if verdict == "managed":
            entries.append(entry)
        else:
            result["unverified"].append({"pid": pid, "kind": entry.get("kind"),
                                         "verdict": verdict})
            remove.append(entry)
    if entries:
        stopped, remaining = _stop_entries(entries, timeout)
        result["killed"] = [item for item in stopped if not item["alive"]]
        result["remaining"] = remaining
        remove.extend(entries)

    def mutate(document):
        for entry in remove:
            pid = str(int(entry["pid"]))
            current = document["processes"].get(pid)
            if current is not None and float(current.get("started_at") or 0.0) == \
                    float(entry.get("started_at") or 0.0):
                document["processes"].pop(pid, None)

    try:
        _update(resolved_root, resolved_tree, mutate)
    except Exception as error:
        result["registry_error"] = "%s: %s" % (type(error).__name__, error)
    return result

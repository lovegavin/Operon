"""Track the managed-pool gateway process, its identity and idle watchdog.

The process record is separate from Studio and MCP host service settings.
See docs/protocol/README.md for the fixed protocol set.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import processes
from .engine.fs import FileLock, atomic_json

DEFAULT_IDLE_SECONDS = 120.0
STATE_NAME = "gateway.json"
LOCK_NAME = "gateway.lock"
_STATE_FIELDS = frozenset({
    "pid", "pgid", "command", "start_token", "started_at", "last_used_at", "idle_seconds",
    "tree_root", "tree_fp", "owner_pid", "state", "root_fp", "watchdog_pid", "watchdog_token",
    "bind_host", "port", "base_url", "instance_id",
})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_WATCHDOG_LOCK = threading.Lock()
_WATCHDOGS: dict[str, threading.Event] = {}
_BUSY: dict[str, object] = {}


class GatewayError(RuntimeError):
    """A typed failure a caller can report without aborting its main flow."""

    def __init__(self, message, *, code="gateway_error", details=None):
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})

    def as_dict(self):
        return {"code": self.code, "message": str(self), **self.details}


def _profile(settings):
    if settings is None:
        return {}
    profile = getattr(settings, "profile", None)
    if profile is None and isinstance(settings, dict):
        nested = settings.get("profile")
        return nested if isinstance(nested, dict) else settings
    return profile or {}


def _pool_section(settings):
    section = _profile(settings).get("pool") if _profile(settings) else None
    return section if isinstance(section, dict) else {}


def _parse_command(value):
    """A command string may be a JSON list (paths with spaces) or a shell line."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            parsed = None
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
        return shlex.split(value, posix=os.name != "nt")
    return [str(item) for item in value]


def default_gateway_command():
    """Return the historical managed-pool command, separate from host serve."""

    return [sys.executable, "-m", "operonsi", "gateway", "serve"]


def _checked_command(argv, source):
    """Configuration replaces the argv but cannot remove the gateway role."""
    if not argv:
        raise GatewayError(
            "The gateway command is empty; every root has a gateway role",
            code="gateway_config_invalid", details={"source": source})
    return argv


def gateway_command(settings=None, command=None):
    """The argv of this root's gateway; this is never ``None``.

    Precedence: explicit ``command``, ``OPERONSI_GATEWAY_COMMAND``, the profile's
    ``pool.gateway_command``, then :func:`default_gateway_command`.  Configuration
    can replace the argv but cannot remove the gateway role.
    """

    if command is not None:
        return _checked_command(_parse_command(command), "argument")
    from_env = os.environ.get("OPERONSI_GATEWAY_COMMAND", "").strip()
    if from_env:
        return _checked_command(_parse_command(from_env), "environment")
    configured = _pool_section(settings).get("gateway_command")
    if configured:
        return _checked_command(_parse_command(configured), "profile")
    return default_gateway_command()


def _seconds(value, name):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise GatewayError(f"{name} must be a number of seconds", code="gateway_config_invalid",
                           details={"value": value}) from exc
    return max(0.0, number)


def configured(*, settings=None, command=None):
    """Check for a configured command without probing or starting the service."""
    return bool(gateway_command(settings, command))


def gateway_idle_seconds(settings=None, idle_seconds=None):
    """Configured idle window: argument, then environment, then profile."""
    if idle_seconds is not None:
        return _seconds(idle_seconds, "gateway_idle_seconds")
    from_env = os.environ.get("OPERONSI_GATEWAY_IDLE_SECONDS", "").strip()
    if from_env:
        return _seconds(from_env, "OPERONSI_GATEWAY_IDLE_SECONDS")
    configured = _pool_section(settings).get("gateway_idle_seconds")
    if configured is not None:
        return _seconds(configured, "pool.gateway_idle_seconds")
    return DEFAULT_IDLE_SECONDS


def pool_root(root=None, settings=None):
    """The directory that owns gateway.json (the managed-pool directory)."""
    if root is not None:
        return Path(root).expanduser()
    from .managed_pool import locations
    return locations(settings)[1]


def state_path(root=None, settings=None):
    return pool_root(root, settings) / STATE_NAME


def _read_state(directory):
    path = Path(directory) / STATE_NAME
    if path.is_symlink():
        return {}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(document, dict):
        return {}
    # Only process and address fields may survive a refresh or re-registration.
    return {key: value for key, value in document.items() if key in _STATE_FIELDS}


def _write_state(directory, document):
    atomic_json(Path(directory) / STATE_NAME, document)


def _clear_state(directory):
    try:
        (Path(directory) / STATE_NAME).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _cmdline_matches(command, cmdline):
    if not command or not cmdline:
        return False
    norm = (lambda item: str(item).replace("\\", "/").lower()) if os.name == "nt" else str
    recorded = [norm(item) for item in command]
    observed = [norm(item) for item in cmdline]
    return observed == recorded


def verify_record(record):
    """Decide whether a registered PID is still the process we started."""
    pid = record.get("pid")
    result = {"pid": pid, "alive": None, "verified": False, "reason": "no_pid",
              "cmdline": None, "start_token": ""}
    if type(pid) is not int or not 0 < pid <= 2**31 - 1:
        return result
    probe = processes.probe_process(pid)
    result.update(probe)
    if probe.get("alive") is not True:
        result["reason"] = "dead" if probe.get("alive") is False else "unverified"
        return result
    recorded = record.get("start_token")
    if not recorded or recorded != probe.get("start_token"):
        result["reason"] = "pid_reused" if recorded and probe.get("start_token") else "unverified"
        return result
    command = record.get("command")
    if not isinstance(command, list) or not _cmdline_matches(command, probe.get("cmdline")):
        result["reason"] = "command_mismatch"
        return result
    result.update(verified=True, reason="start_token")
    return result


def _check_registration(directory, record):
    check = verify_record(record)
    if (record.get("root_fp") != root_fingerprint(directory)
            or record.get("pgid") != record.get("pid")):
        return {**check, "verified": False, "reason": "registration_mismatch"}
    return check


def _iso(timestamp):
    try:
        return datetime.fromtimestamp(float(timestamp), timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def _served_trees(directory, record):
    """Every installed tree this one gateway serves; a tree is not an endpoint."""
    candidates = []
    if record.get("tree_root"):
        candidates.append(Path(record["tree_root"]))
    candidates.append(Path(directory))
    for candidate in candidates:
        try:
            from .tree_registry import TreeRegistry
            return [item["tree_fp"] for item in TreeRegistry(candidate).trees()]
        except Exception:  # pragma: no cover - no registry next to a bare pool dir
            continue
    return []


def _status_fields(directory, record, *, idle_seconds):
    now = time.time()
    last_used = record.get("last_used_at")
    started = record.get("started_at")
    check = _check_registration(directory, record) if record else {"alive": False, "verified": False, "reason": "dead"}
    running = bool(record) and bool(check["alive"]) and bool(check["verified"])
    ready = (running and record.get("state") == "ready" and bool(record.get("instance_id"))
             and bool(record.get("bind_host")) and bool(record.get("port")))
    remaining = None
    if last_used is not None:
        remaining = max(0.0, float(idle_seconds) - (now - float(last_used)))
    document = {
        "configured": True,
        "ready": ready,
        "root_fp": root_fingerprint(directory),
        "state": ("ready" if ready else "starting") if running else "stopped",
        "instance_id": record.get("instance_id") or None,
        "bind_host": record.get("bind_host") or None,
        "port": record.get("port") if running else None,
        "base_url": (f"http://{record.get('bind_host')}:{record.get('port')}"
                     if running and record.get("bind_host") and record.get("port") else None),
        "running": running,
        "stopped": not running,
        "pid": record.get("pid") if running else None,
        "pgid": record.get("pgid") if running else None,
        "uptime": round(now - float(started), 3) if running and started else None,
        "started_at": _iso(started),
        "last_used_at": _iso(last_used),
        "last_used_epoch": float(last_used) if last_used is not None else None,
        "idle_seconds": float(idle_seconds),
        "idle_remaining": round(remaining, 3) if remaining is not None else None,
        "command": list(record.get("command") or []),
        "tree_fp": record.get("tree_fp") or "",
        "started_by_tree": record.get("tree_fp") or "",
        "trees": _served_trees(directory, record),
        "state_file": str(Path(directory) / STATE_NAME),
        "validated_by": check.get("reason") if running else None,
    }
    if record and check["alive"] is not False and not check["verified"]:
        document.update({"state": "unverified", "stopped": False, "unverified": True, "alive_pid": record.get("pid"),
                         "reason": check.get("reason"),
                         "message": "The registered PID is alive but cannot be proven to be this gateway"})
    elif record and check["alive"] is False:
        document["stale"] = True
    return document


def status(root=None, settings=None, *, command=None, idle_seconds=None):
    """Read the gateway state without spawning or signalling anything."""
    directory = pool_root(root, settings)
    idle = gateway_idle_seconds(settings, idle_seconds)
    record = _read_state(directory)
    if record:
        check = verify_record(record)
        if check["alive"] is False:
            with FileLock(directory / LOCK_NAME, timeout=2):
                current = _read_state(directory)
                if current == record and verify_record(current)["alive"] is False:
                    _clear_state(directory)
                record = _read_state(directory)
    if record and idle_seconds is None:
        try:
            idle = float(record.get("idle_seconds") or idle)
        except (TypeError, ValueError):
            pass
    document = _status_fields(directory, record, idle_seconds=idle)
    if not record and (state_path(directory).exists() or state_path(directory).is_symlink()):
        document.update(state="unverified", stopped=False, unverified=True, reason="unreadable")
    document["configured"] = True
    return document


def _terminate_record(directory, record, timeout):
    """Signal one confirmed gateway and recheck identity before escalating."""
    import psutil

    pid = record["pid"]
    if pid == os.getpid():
        return False
    try:
        process = psutil.Process(pid)
        for send in (process.terminate, process.kill):
            with FileLock(directory / LOCK_NAME, timeout=10):
                if _read_state(directory) != record or not _check_registration(directory, record)["verified"]:
                    return False
                send()
            # The gateway can take its own lock to unregister on a normal exit.
            try:
                process.wait(timeout=timeout)
                return True
            except psutil.TimeoutExpired:
                pass
    except psutil.NoSuchProcess:
        return True
    except (psutil.Error, OSError, ValueError):
        return False
    return False


def _supervisor_alive(record):
    pid = int(record.get("watchdog_pid") or 0)
    if pid <= 0:
        return False
    probe = processes.probe_process(pid)
    if not probe.get("alive"):
        return False
    recorded = record.get("watchdog_token") or ""
    token = probe.get("start_token") or ""
    return not recorded or not token or str(recorded) == str(token)


def _ensure_supervisor(directory, record):
    """Keep the idle clock alive after a short-lived CLI process exits."""
    if _supervisor_alive(record):
        return None
    env = dict(os.environ)
    env["OPERONSI_GATEWAY_IDLE_SECONDS"] = str(record.get("idle_seconds") or DEFAULT_IDLE_SECONDS)
    env["OPERONSI_GATEWAY_ROOT"] = str(directory)
    tree_root, tree_fp = processes.resolve_tree_identity()
    code = ("import sys; from operonsi.gateway import watch_main; "
            "raise SystemExit(watch_main(sys.argv[1:]))")
    # ``-c`` puts the working directory on sys.path; the watchdog imports
    # OperonSI, so it runs from the code root rather than the state directory.
    code_root = Path(__file__).resolve().parents[1]
    try:
        process = processes.spawn_managed(
            [sys.executable, "-c", code, "--watch", str(directory)],
            kind="gateway", label="operonsi gateway watchdog", cwd=str(code_root),
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            root=tree_root, tree_fp=tree_fp)
    except OSError:
        return None
    token = ""
    for _ in range(20):
        probe = processes.probe_process(process.pid)
        if probe.get("alive"):
            token = probe.get("start_token") or ""
            break
        if process.poll() is not None:
            break
        time.sleep(0.025)
    record["watchdog_pid"] = process.pid
    record["watchdog_token"] = token
    _write_state(directory, record)
    return process.pid


def ensure_gateway(*, root=None, settings=None, command=None, idle_seconds=None,
                   busy_check=None, supervise=False):
    """Start the gateway if it is not running; safe to call on every request.

    The file lock serializes concurrent callers, so two requests cannot start
    two gateways.  Returns the status document plus ``started``.  A failure is
    a :class:`GatewayError` with a stable ``code``; callers keep serving.
    """
    directory = Path(pool_root(root, settings))
    argv = gateway_command(settings, command)
    idle = gateway_idle_seconds(settings, idle_seconds)
    if busy_check is not None:
        _BUSY[str(directory)] = busy_check
    directory.mkdir(parents=True, exist_ok=True)
    with FileLock(directory / LOCK_NAME, timeout=10):
        record = _read_state(directory)
        if not record and (state_path(directory).exists() or state_path(directory).is_symlink()):
            raise GatewayError("The gateway record cannot be read", code="gateway_unverified")
        if record:
            check = _check_registration(directory, record)
            if check["alive"] and check["verified"]:
                record["last_used_at"] = time.time()
                record["idle_seconds"] = idle
                _write_state(directory, record)
                _arm_watchdog(directory)
                if supervise:
                    _ensure_supervisor(directory, record)
                document = _status_fields(directory, record, idle_seconds=idle)
                document["configured"] = True
                document["started"] = False
                return document
            if check["alive"] is not False and not check["verified"]:
                raise GatewayError(
                    "A live process is registered as this gateway but its identity cannot be verified",
                    code="gateway_unverified",
                    details={"pid": record.get("pid"), "reason": check.get("reason")})
            _clear_state(directory)
        env = dict(os.environ)
        env.setdefault("OPERONSI_GATEWAY_ROOT", str(directory))
        code_root = Path(__file__).resolve().parents[1]
        env["PYTHONPATH"] = os.pathsep.join(
            [str(code_root)] + [item for item in env.get("PYTHONPATH", "").split(os.pathsep) if item])
        tree_root, tree_fp = processes.resolve_tree_identity()
        try:
            process = processes.spawn_managed(
                argv, kind="gateway", label="operonsi gateway", cwd=str(directory),
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                root=tree_root, tree_fp=tree_fp)
        except OSError as exc:
            raise GatewayError(f"The gateway could not be started: {exc}",
                               code="gateway_spawn_failed",
                               details={"command": argv}) from exc
        started_at = time.time()
        token = ""
        for _ in range(40):
            probe = processes.probe_process(process.pid)
            if probe.get("alive"):
                token = probe.get("start_token") or ""
                break
            if process.poll() is not None:
                break
            time.sleep(0.025)
        if process.poll() is not None and not token:
            _clear_state(directory)
            raise GatewayError(
                "The gateway exited immediately after it was started",
                code="gateway_exited",
                details={"returncode": process.returncode, "command": argv})
        record = {
            "pid": process.pid,
            "pgid": process.pid,
            "command": argv,
            "start_token": token,
            "started_at": started_at,
            "last_used_at": started_at,
            "idle_seconds": idle,
            "tree_root": str(tree_root) if tree_root is not None else "",
            "tree_fp": tree_fp or "",
            "owner_pid": os.getpid(),
            "state": "starting",
            "root_fp": root_fingerprint(directory),
        }
        _write_state(directory, record)
        _arm_watchdog(directory)
        if supervise:
            _ensure_supervisor(directory, record)
        document = _status_fields(directory, record, idle_seconds=idle)
        document["configured"] = True
        document["started"] = True
        return document


def root_fingerprint(directory):
    """The persistent identity of a gateway root: derived, never stored elsewhere."""

    resolved = str(Path(directory).expanduser().resolve())
    return "gw-" + hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:32]


def validate_bind_host(host):
    """A gateway binds loopback only; anything else is a configuration error."""

    value = str(host or "").strip()
    if value not in LOOPBACK_HOSTS:
        raise GatewayError(
            f"The gateway only binds loopback addresses; {value or '<empty>'} is not one",
            code="gateway_config_invalid",
            details={"host": value, "allowed": sorted(LOOPBACK_HOSTS)})
    return value


def serve_address(root=None, settings=None, *, host=None, port=None):
    """Resolve the address source: explicit argument, ``gateway.json``, defaults."""

    directory = pool_root(root, settings)
    record = _read_state(directory)
    chosen_host = host if host is not None else (record.get("bind_host") or "127.0.0.1")
    chosen_port = port if port is not None else (record.get("port") or 0)
    chosen_host = validate_bind_host(chosen_host)
    try:
        number = int(chosen_port)
    except (TypeError, ValueError) as exc:
        raise GatewayError("The gateway port must be an integer between 0 and 65535",
                           code="gateway_config_invalid",
                           details={"port": chosen_port}) from exc
    if not 0 <= number <= 65535:
        raise GatewayError("The gateway port must be an integer between 0 and 65535",
                           code="gateway_config_invalid", details={"port": chosen_port})
    return chosen_host, number


def handshake(root=None, settings=None):
    """The identity document ``GET /api/gateway/handshake`` returns.

    The root fingerprint is persistent and the role exists even while the
    process is stopped; ``instance_id`` and ``started_at`` describe one run.
    """

    directory = Path(pool_root(root, settings))
    record = _read_state(directory)
    running = bool(record) and _check_registration(directory, record)["verified"]
    return {
        "root_fp": root_fingerprint(directory),
        "instance_id": (record.get("instance_id") or None) if running else None,
        "started_at": _iso(record.get("started_at")) if running else None,
    }


def mark_serving(directory, *, pid, host, port, command=None):
    """Record this process as the root's one gateway; safe to call once per start."""

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    host = validate_bind_host(host)
    with FileLock(directory / LOCK_NAME, timeout=10):
        record = _read_state(directory)
        if record:
            if (record.get("pid") != pid or not verify_record(record)["verified"]
                    or record.get("root_fp", root_fingerprint(directory)) != root_fingerprint(directory)):
                return None
        elif state_path(directory).exists() or state_path(directory).is_symlink():
            return None
        now = time.time()
        if not record:
            record = {"pid": int(pid), "pgid": int(pid),
                      "started_at": now, "last_used_at": now,
                      "command": list(command or gateway_command())}
            if pid == os.getpid():
                record["start_token"] = processes.probe_process(pid).get("start_token") or ""
        record.update({
            "pid": int(pid),
            "pgid": int(record.get("pgid") or pid),
            "bind_host": host,
            "port": int(port),
            "base_url": f"http://{host}:{int(port)}",
            "instance_id": uuid.uuid4().hex,
            "started_at": record.get("started_at") or now,
            "last_used_at": now,
            "state": "ready",
            "root_fp": root_fingerprint(directory),
        })
        _write_state(directory, record)
        return record


def clear_serving(directory, *, pid, instance_id):
    """Drop only this listener's registration on a clean exit."""

    directory = Path(directory)
    with FileLock(directory / LOCK_NAME, timeout=10):
        record = _read_state(directory)
        if (instance_id and record.get("pid") == pid and record.get("instance_id") == instance_id
                and record.get("root_fp") == root_fingerprint(directory)):
            _clear_state(directory)
            return not state_path(directory).exists()
    return False


def touch(root=None, settings=None):
    """Record activity for an already running gateway; never starts one."""
    directory = Path(pool_root(root, settings))
    record = _read_state(directory)
    if not record:
        return None
    if not _check_registration(directory, record)["verified"]:
        return None
    now = time.time()
    previous = float(record.get("last_used_at") or 0)
    if now - previous < 0.2:
        return record
    with FileLock(directory / LOCK_NAME, timeout=2):
        current = _read_state(directory)
        if current == record:
            current["last_used_at"] = now
            _write_state(directory, current)
    return record


def stop_gateway(root=None, settings=None, *, timeout=5.0, reason="manual", quiet=False, _expected=None):
    """Stop only the registered gateway for this directory."""
    directory = Path(pool_root(root, settings))
    path = state_path(directory)
    with FileLock(directory / LOCK_NAME, timeout=10):
        record = _read_state(directory)
        pid = record.get("pid")
        if not record and not path.exists() and not path.is_symlink():
            return {"running": False, "stopped": True, "pid": None, "reason": reason}
        unavailable = {"running": None, "stopped": False, "pid": pid, "unverified": True}
        if not record or path.is_symlink() or (_expected is not None and record != _expected):
            return {**unavailable, "verify_reason": "invalid_or_changed"}
        check = _check_registration(directory, record)
        stale = check["alive"] is False
        if not stale and not check["verified"]:
            return {**unavailable, "running": check["alive"], "verify_reason": check["reason"]}
    if not stale and not _terminate_record(directory, record, timeout):
        return {**unavailable, "running": verify_record(record)["alive"], "verify_reason": "exit_unconfirmed"}
    with FileLock(directory / LOCK_NAME, timeout=10):
        current = _read_state(directory)
        if (current and current != record) or verify_record(record)["alive"] is not False:
            return {**unavailable, "verify_reason": "invalid_or_changed"}
        if current:
            _clear_state(directory)
        if path.exists() or path.is_symlink():
            return {**unavailable, "verify_reason": "cleanup_unconfirmed"}
        with _WATCHDOG_LOCK:
            event = _WATCHDOGS.pop(str(directory), None)
        if event is not None:
            event.set()
    return {"running": False, "stopped": True, "pid": pid, "terminated": not stale,
            "stale": stale, "reason": reason}


def bind_busy_check(callback, root=None, settings=None):
    """Register an in-flight predicate that postpones idle retirement."""
    directory = str(Path(pool_root(root, settings)))
    if callback is None:
        _BUSY.pop(directory, None)
    else:
        _BUSY[directory] = callback


def _watch_interval(directory):
    override = os.environ.get("OPERONSI_GATEWAY_WATCH_INTERVAL", "").strip()
    if override:
        try:
            return max(0.05, float(override))
        except ValueError:
            pass
    record = _read_state(directory)
    idle = record.get("idle_seconds")
    try:
        idle = float(idle if idle is not None else DEFAULT_IDLE_SECONDS)
    except (TypeError, ValueError):
        idle = DEFAULT_IDLE_SECONDS
    return min(max(idle / 4.0, 0.05), 5.0)


def _idle_tick(directory):
    """Return True when the watchdog should stop watching."""
    record = _read_state(directory)
    if not record:
        return True
    check = _check_registration(directory, record)
    if check["alive"] is False:
        with FileLock(directory / LOCK_NAME, timeout=2):
            if _read_state(directory) != record:
                return False
            _clear_state(directory)
        return True
    if not check["verified"]:
        return True
    try:
        idle = float(record.get("idle_seconds") or DEFAULT_IDLE_SECONDS)
    except (TypeError, ValueError):
        idle = DEFAULT_IDLE_SECONDS
    if time.time() - float(record.get("last_used_at") or 0) <= idle:
        return False
    busy = _BUSY.get(str(directory))
    if busy is not None:
        try:
            if busy():
                touch(root=directory)
                return False
        except Exception:
            pass
    result = stop_gateway(root=directory, timeout=2.0, reason="idle", quiet=True, _expected=record)
    return result["stopped"]


def _watchdog_loop(directory, stop_event):
    try:
        while not stop_event.wait(_watch_interval(directory)):
            try:
                if _idle_tick(directory):
                    break
            except Exception:
                continue
    finally:
        with _WATCHDOG_LOCK:
            if _WATCHDOGS.get(str(directory)) is stop_event:
                _WATCHDOGS.pop(str(directory), None)


def _arm_watchdog(directory):
    key = str(directory)
    with _WATCHDOG_LOCK:
        if key in _WATCHDOGS:
            return
        stop_event = threading.Event()
        _WATCHDOGS[key] = stop_event
    threading.Thread(target=_watchdog_loop, args=(directory, stop_event),
                     name="operonsi-gateway-watchdog", daemon=True).start()


def watch_main(argv=None):
    """Supervisor entry point used when the starter is a short-lived CLI."""
    import argparse
    parser = argparse.ArgumentParser(prog="operonsi-gateway-watch")
    parser.add_argument("--watch", required=True)
    args = parser.parse_args(argv)
    directory = Path(args.watch).expanduser()
    stop_event = threading.Event()
    while not stop_event.wait(_watch_interval(directory)):
        try:
            if _idle_tick(directory):
                return 0
        except Exception:
            continue
    return 0


if __name__ == "__main__":
    raise SystemExit(watch_main(sys.argv[1:]))
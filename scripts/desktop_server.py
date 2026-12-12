"""Private desktop backend. The host owns stdin and the complete process tree."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time

CODE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_ROOT))
from operon.installation import isolated_root as _isolated_root

# The profile belongs to the installation (6.0 locator at the application root),
# while this backend keeps running from a version tree.
INSTALLATION_ROOT = _isolated_root(CODE_ROOT) or CODE_ROOT


def host_commands():
    """Read host lines without leaving a blocking Windows pipe read pending.

    A native extension's first import can inspect stdin while initializing.
    A pending synchronous read on that handle can then stall DLL loading. Peek
    before reading, so NumPy and other libraries can remain lazily imported.
    The handshake and shutdown share this iterator to preserve buffered lines.
    """
    if os.name != "nt":
        yield from sys.stdin
        return
    import ctypes
    from ctypes import wintypes
    import msvcrt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = msvcrt.get_osfhandle(sys.stdin.fileno())
    kind = kernel.GetFileType
    kind.argtypes, kind.restype = [wintypes.HANDLE], wintypes.DWORD
    if kind(handle) != 3:  # FILE_TYPE_PIPE; retain console/file behavior.
        yield from sys.stdin
        return
    peek = kernel.PeekNamedPipe
    peek.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                     wintypes.LPVOID, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    peek.restype = wintypes.BOOL
    available = wintypes.DWORD()
    pending = b""
    while True:
        if not peek(handle, None, 0, None, ctypes.byref(available), None):
            if ctypes.get_last_error() == 109:  # ERROR_BROKEN_PIPE: host exited.
                break
            raise ctypes.WinError(ctypes.get_last_error())
        if not available.value:
            time.sleep(.05)
            continue
        chunk = os.read(sys.stdin.fileno(), min(available.value, 4096))
        if not chunk:
            break
        pending += chunk
        while b"\n" in pending:
            line, _, pending = pending.partition(b"\n")
            yield line.decode("utf-8", errors="replace")
    if pending:
        yield pending.decode("utf-8", errors="replace")



def status(message, **extra):
    """Report one startup phase; the desktop host forwards these lines to the log."""
    print('OPERON_STATUS ' + json.dumps({'message': message, **extra}, ensure_ascii=False), flush=True)


def startup_error(message, code, **extra):
    """Report a fatal startup condition on stderr so it is never silent."""
    print('OPERON_STARTUP_ERROR ' + json.dumps({'message': message, 'code': code, **extra},
                                               ensure_ascii=False), file=sys.stderr, flush=True)



def service_catalog(app):
    """Return the mounted catalogue, for the startup line only."""
    try:
        service = app.state.service
        return getattr(service, 'catalog', {}) or {}
    except AttributeError:
        return {}


def bind_loopback(preferred_port: int = 0) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # Retain ownership from allocation through uvicorn startup (no port race).
    if os.name == "nt":
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        listener.bind(("127.0.0.1", preferred_port))
    except OSError:
        if not preferred_port:
            listener.close()
            raise
        listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    listener.setblocking(False)
    return listener


def report_stalled_shutdown(finished, delay=3):
    """Leave actionable thread evidence before the host's fallback deadline."""
    if not finished.wait(delay):
        import faulthandler
        print('[Operon shutdown] Backend still closing; active Python threads:',
              file=sys.stderr, flush=True)
        faulthandler.dump_traceback(file=sys.stderr, all_threads=True)



_JOB_HANDLE = None


def _keep_children_in_job():
    """Windows: terminate child processes when this server exits.

    A worker, tool subprocess or environment task would otherwise outlive a
    crashed or force-killed backend and linger as an orphan.  Best effort: a
    nested job (container/service wrapper) can refuse the assignment, in which
    case the previous stdin-EOF shutdown still applies.
    """
    global _JOB_HANDLE
    if os.name != "nt" or _JOB_HANDLE is not None:
        return
    try:
        import ctypes
        from ctypes import wintypes

        class BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimit),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return
        info = ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(
                job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return
        if kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
            _JOB_HANDLE = job
    except Exception:
        return

def main():
    from operon.installation_maintenance import prune_versions, require_idle
    from operon.run_lease import TreeInstanceRunning, acquire as acquire_tree_lease
    _keep_children_in_job()
    require_idle()
    try:
        try:
            from operon.run_history import resolve_own_tree
            resolved = resolve_own_tree(str(CODE_ROOT))
        except Exception:
            resolved = ''
        tree_fp = os.environ.get('OPERON_TREE_FP') or resolved or os.path.basename(str(CODE_ROOT)) or 'current'
        tree_lease = acquire_tree_lease(INSTALLATION_ROOT, tree_fp=tree_fp)
    except TreeInstanceRunning:
        startup_error('这棵版本树已在运行；同一棵树不能重复启动。', 'tree_instance_running')
        raise SystemExit(3)

    try:
        removed = prune_versions()
    except Exception as error:  # cleanup must never block the backend
        removed = []
        print('[Operon startup] version cleanup skipped: ' + str(error), file=sys.stderr, flush=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, help="Explicit isolated workspace")
    parser.add_argument("--profile-dir", type=Path, help="Shared Studio profile")
    parser.add_argument("--resolve-profile", action="store_true")
    parser.add_argument("--frontend", type=Path, default=None)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--wait-for-host", action="store_true")
    args = parser.parse_args()
    from src.web.profile import make_settings, resolve_frontend, resolve_profile
    options = dict(profile_dir=args.profile_dir, workspace=args.workspace)
    try:
        profile = resolve_profile(INSTALLATION_ROOT, **options)
    except ValueError as error:
        parser.error(str(error))
    if args.resolve_profile:
        print(json.dumps(profile.as_dict(), ensure_ascii=False))
        return
    status('后端进程已启动，正在读取用户档案', pid=os.getpid())
    # The host first attaches us to its Windows Job Object, then releases startup.
    commands = host_commands()
    host = {'shutdown': False, 'closed': False, 'ready': False}
    if args.wait_for_host and next(commands, "").strip() != "start":
        startup_error('宿主管道在后端启动前关闭，后端未启动。', 'host_pipe_closed')
        raise SystemExit(2)
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["OPERON_REGISTRY_MAINTENANCE"] = "1"
    if os.environ.get("OPERON_REGISTRY_AUTOBUILD") == "1":
        from operon.registry import maintain
        build_report = maintain("build")
        if build_report.get("errors"):
            print("registry autobuild reported errors: " + "; ".join(build_report["errors"]), file=sys.stderr)
    if os.environ.get("OPERON_REGISTRY_STRICT") == "1":
        from operon.registry import stale_indexes
        stale = stale_indexes()
        if stale:
            startup_error("算子库索引与源码不一致：" + "、".join(stale)
                          + "；运行 `python -m operon.registry build` 后重试。", "registry_stale")
            raise SystemExit(3)
    from operon.desktop_upgrade import upgrade_profile
    try:
        upgrade = upgrade_profile(profile)
        if upgrade:
            print('OPERON_STATUS ' + json.dumps({'message': '旧档案已备份并升级。',
                  'backup': upgrade['backup']}, ensure_ascii=False), flush=True)
    except Exception as error:
        startup_error('用户档案升级未完成，原始文件已保留。\n' + str(error), 'profile_upgrade_failed')
        raise
    if removed:
        status('已清理升级遗留的旧版本目录', removed=removed)
    status('用户档案已就绪，正在载入算子库与执行引擎（首次启动可能需要几分钟）')
    from src.web.api import create_app
    import uvicorn

    frontend = resolve_frontend(CODE_ROOT, args.frontend)
    if not (frontend / "index.html").is_file():
        parser.error("Frontend index.html is missing")
    settings = make_settings(CODE_ROOT, frontend, desktop=True, **options)
    app = create_app(settings)
    ui_token = ""
    if app.state.ui_auth is not None:
        from operon.accounts import AccountsError
        from src.web.ui_auth import ensure_desktop_account
        try:
            account = ensure_desktop_account(app.state.accounts)
            if account.password:
                # The generated password is shown once and is not written to a
                # world-readable file.  The user can rotate it from the account
                # page or by running ``operon root account password``.
                print('[Operon Studio] 已创建本地管理员账号 ' + account.username
                      + '，一次性密码：' + account.password, file=sys.stderr, flush=True)
            session = app.state.accounts.issue_local_session(
                account.username, source='desktop', channel='ui')
        except AccountsError as error:
            startup_error('无法创建本地 UI 会话：' + error.message, error.code)
            raise SystemExit(4)
        ui_token = session['token']
        app.state.ui_token = ui_token
    status('执行引擎已就绪', operators=len(service_catalog(app)))
    finished = threading.Event()
    watchdog_seconds = float(os.environ.get("OPERON_STARTUP_WATCHDOG_SECONDS") or 120)

    def watch_startup():
        """Dump thread stacks when startup stalls, so a hang leaves evidence.

        The desktop shim gives the backend a bounded window; without this dump
        a stalled first start is a silent fifteen minute black box.
        """
        deadline = time.monotonic() + watchdog_seconds
        while time.monotonic() < deadline and not finished.is_set():
            if host.get("ready"):
                return
            if finished.wait(0.5):
                return
        if finished.is_set() or host.get("ready"):
            return
        import faulthandler
        print("OPERON_STALL " + json.dumps({"seconds": watchdog_seconds,
                                            "pid": os.getpid()}), flush=True)
        faulthandler.dump_traceback(file=sys.stderr, all_threads=True)

    threading.Thread(target=watch_startup, daemon=True, name="operon-startup-watchdog").start()
    with bind_loopback(args.port) as listener:
        port = listener.getsockname()[1]
        app.state.instance_url = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                             access_log=False, timeout_graceful_shutdown=3))

        status('正在监听本地端口', url=f'http://127.0.0.1:{port}')

        def announce():
            while not server.started and not finished.wait(.05):
                pass
            if server.started and not finished.is_set():
                try:
                    from operon.tree_registry import TreeRegistry
                    TreeRegistry(Path(str(CODE_ROOT)).parent).publish(
                        tree_fp, port, {"owner": True, "execute": True}, [], pid=os.getpid())
                except Exception as error:
                    print('[Operon startup] endpoint publish skipped: ' + str(error), file=sys.stderr, flush=True)
                print("OPERON_READY " + json.dumps({"url": f"http://127.0.0.1:{port}",
                                                     "pid": os.getpid(),
                                                     "uiToken": ui_token}), flush=True)
                host['ready'] = True

        def watch_host():
            # EOF also shuts down if the parent exits before sending shutdown, but the
            # host must learn why instead of seeing the backend vanish.
            try:
                for line in commands:
                    if line.strip() == "shutdown":
                        host['shutdown'] = True
                        break
            finally:
                host['closed'] = True
                server.should_exit = True
                report_stalled_shutdown(finished)

        threading.Thread(target=announce, daemon=True).start()
        threading.Thread(target=watch_host, daemon=True).start()
        try:
            server.run(sockets=[listener])
        finally:
            finished.set()

    if host['closed'] and not host['shutdown'] and not host['ready']:
        startup_error('宿主管道在后端就绪前关闭，后端已退出。', 'host_pipe_closed_before_ready')
        raise SystemExit(3)


if __name__ == "__main__":
    main()

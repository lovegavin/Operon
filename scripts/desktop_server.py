"""Retired desktop launch entry. See docs/protocol/remote-connection.md."""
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
from operonsi.installation import isolated_root as _isolated_root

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
    print('OPERONSI_STATUS ' + json.dumps({'message': message, **extra}, ensure_ascii=False), flush=True)


def startup_error(message, code, **extra):
    """Report a fatal startup condition on stderr so it is never silent."""
    print('OPERONSI_STARTUP_ERROR ' + json.dumps({'message': message, 'code': code, **extra},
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
        print('[OperonSI shutdown] Backend still closing; active Python threads:',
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, help="Explicit isolated workspace")
    parser.add_argument("--profile-dir", type=Path, help="Shared Studio profile")
    parser.add_argument("--resolve-profile", action="store_true")
    parser.add_argument("--frontend", type=Path, default=None)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--wait-for-host", action="store_true")
    args = parser.parse_args()
    if not args.resolve_profile:
        startup_error("Use the service URL or start the root locally with host serve.", "entry_retired")
        raise SystemExit(2)
    from src.web.profile import resolve_profile
    options = dict(profile_dir=args.profile_dir, workspace=args.workspace)
    try:
        profile = resolve_profile(INSTALLATION_ROOT, **options)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(profile.as_dict(), ensure_ascii=False))


if __name__ == "__main__":
    main()

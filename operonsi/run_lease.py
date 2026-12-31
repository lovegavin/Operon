"""Per-tree run lease: one process per installed tree, trees run concurrently.

The lock lives at ``<fixed root>/run/trees/<tree_fp>.lock``. Different trees
may serve at the same time; only the same tree twice is refused. Install and
upgrade add trees without touching running ones, so no host-wide lock exists.
"""

import errno
import json
import os
import time


class TreeInstanceRunning(Exception):
    code = "tree_instance_running"


def _run_dir(root):
    path = os.path.join(os.path.abspath(str(root)), "run", "trees")
    os.makedirs(path, exist_ok=True)
    return path


def lease_path(root, tree_fp):
    safe = "".join(ch for ch in str(tree_fp) if ch.isalnum() or ch in "-_.")
    if not safe:
        raise ValueError("tree_fp is required")
    return os.path.join(_run_dir(root), safe + ".lock")


def read_lease(root, tree_fp):
    try:
        with open(lease_path(root, tree_fp), encoding="utf-8") as handle:
            try:
                return json.load(handle)
            except PermissionError:
                if os.name != "nt":
                    raise
                # A live Windows lease reserves byte zero for a mandatory lock.
                handle.seek(1)
                return json.load(handle)
    except (OSError, ValueError):
        return None


def _windows_open(path, flags):
    import _winapi
    import msvcrt

    # Keep TreeRegistry's explicit forced removal possible while a lease is held.
    share_read_write_delete = 1 | 2 | 4
    open_always = 4
    handle = _winapi.CreateFile(path, _winapi.GENERIC_READ | _winapi.GENERIC_WRITE,
                                share_read_write_delete, 0, open_always, 0, 0)
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY | os.O_APPEND)
    except OSError:
        _winapi.CloseHandle(handle)
        raise


def _windows_lock(handle, *, release=False):
    import ctypes
    from ctypes import wintypes
    import msvcrt

    # TreeRegistry probes byte zero. The CRT maps both contention and
    # permission errors to EACCES, so retain the native error code here.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = kernel.UnlockFile if release else kernel.LockFile
    operation.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD)
    operation.restype = wintypes.BOOL
    if not operation(msvcrt.get_osfhandle(handle.fileno()), 0, 0, 1, 0):
        raise ctypes.WinError(ctypes.get_last_error())


class TreeLease:
    def __init__(self, root, tree_fp):
        self.root = os.path.abspath(str(root))
        self.tree_fp = str(tree_fp)
        self._file = None
        self._pid = os.getpid()

    def acquire(self):
        handle = open(lease_path(self.root, self.tree_fp), "a+", encoding="utf-8",
                      opener=_windows_open if os.name == "nt" else None)
        try:
            try:
                if os.name == "nt":
                    _windows_lock(handle)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                if os.name == "nt":
                    busy = getattr(error, "winerror", None) == 33  # ERROR_LOCK_VIOLATION
                else:
                    busy = error.errno in (errno.EACCES, errno.EAGAIN)
                if busy:
                    raise TreeInstanceRunning(
                        f"tree {self.tree_fp} already runs on this host") from error
                raise
            handle.seek(0)
            handle.truncate()
            if os.name == "nt":
                handle.write(" ")  # Keep JSON outside the mandatory byte-range lock.
            json.dump({"schema": "operonsi-tree-lease/1", "pid": self._pid,
                       "tree_fp": self.tree_fp, "acquired_at": time.time()},
                      handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        except Exception:
            handle.close()
            raise
        self._file = handle
        return self

    def release(self):
        if self._file is None:
            return
        try:
            if os.name == "nt":
                _windows_lock(self._file, release=True)
            else:
                import fcntl

                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        finally:
            self._file.close()
            self._file = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc_info):
        self.release()


def acquire(root, tree_fp):
    return TreeLease(root, tree_fp).acquire()

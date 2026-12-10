"""Host run lease: at most one application instance per fixed root.

The lease is an OS advisory lock on ``<fixed root>/run/host.lease``. It is held
for the lifetime of the serving process, so a crashed instance releases it
automatically. Multiple trees may be installed and retained; only one of them
may hold the lease at a time.
"""

import errno
import json
import os
import time

LEASE_FILE = "host.lease"


class HostInstanceRunning(Exception):
    code = "host_instance_running"


def _root(root):
    return os.path.abspath(str(root))


def _run_dir(root):
    path = os.path.join(_root(root), "run")
    os.makedirs(path, exist_ok=True)
    return path


def lease_path(root):
    return os.path.join(_run_dir(root), LEASE_FILE)


def read_lease(root):
    path = lease_path(root)
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


class HostLease:
    """Advisory exclusive lock; re-entrant release is safe."""

    def __init__(self, root, tree_fp=None):
        self.root = _root(root)
        self.tree_fp = tree_fp
        self._file = None
        self._pid = os.getpid()

    def acquire(self):
        path = lease_path(self.root)
        handle = open(path, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as error:
                    if error.errno in (errno.EACCES, errno.EAGAIN):
                        raise HostInstanceRunning(
                            "another Operon application instance already runs on this host"
                        ) from error
                    raise
        except Exception:
            handle.close()
            raise
        handle.seek(0)
        handle.truncate()
        json.dump(
            {"schema": "operon-host-lease/1", "pid": self._pid,
             "tree_fp": self.tree_fp, "acquired_at": time.time()},
            handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
        self._file = handle
        return self

    def release(self):
        if self._file is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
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


def acquire(root, tree_fp=None):
    return HostLease(root, tree_fp).acquire()

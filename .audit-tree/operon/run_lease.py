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
            return json.load(handle)
    except (OSError, ValueError):
        return None


class TreeLease:
    def __init__(self, root, tree_fp):
        self.root = os.path.abspath(str(root))
        self.tree_fp = str(tree_fp)
        self._file = None
        self._pid = os.getpid()

    def acquire(self):
        handle = open(lease_path(self.root, self.tree_fp), "a+", encoding="utf-8")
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
                        raise TreeInstanceRunning(
                            f"tree {self.tree_fp} already runs on this host") from error
                    raise
        except Exception:
            handle.close()
            raise
        handle.seek(0)
        handle.truncate()
        json.dump({"schema": "operon-tree-lease/1", "pid": self._pid,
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


def acquire(root, tree_fp):
    return TreeLease(root, tree_fp).acquire()

"""Pin directories and read regular files within an existing root history."""

import os
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .analysis_files import _lstat, _open, _plain, _regular
from .bytecode import io_path
from .graphs.bindings import _filename


MAX_BYTES = 16 * 1024 * 1024


@contextmanager
def directory(data, *names):
    """Pin every component from data down, including Windows reparse boundaries."""
    with ExitStack() as stack:
        folder, parent = Path(data), None
        pinned = []
        for name in (None, *names):
            if name is not None:
                _filename(name, "history")
                folder /= name
            info = _lstat(folder, parent)
            if not _plain(info) or not stat.S_ISDIR(info.st_mode):
                raise ValueError
            parent = _open(folder, parent, folder=True)
            stack.callback(os.close, parent)
            opened = os.fstat(parent)
            if not _plain(opened) or not os.path.samestat(info, opened):
                raise ValueError
            pinned.append((folder, opened))
        yield folder, parent
        for path, opened in pinned:
            current = io_path(path).lstat()
            if not _plain(current) or not os.path.samestat(current, opened):
                raise ValueError


def names(folder, fd):
    return sorted(os.listdir(io_path(folder) if os.name == "nt" else fd))


def _same(before, after):
    return (os.path.samestat(before, after) and before.st_size == after.st_size
            and before.st_mtime_ns == after.st_mtime_ns)


def read_text(folder, parent, name, *, limit=MAX_BYTES):
    return read_bytes(folder, parent, name, limit=limit).decode("utf-8")


def read_bytes(folder, parent, name, *, limit=MAX_BYTES):
    _filename(name, "history")
    path = folder / name
    before = _lstat(path, parent)
    if not _regular(before) or before.st_size > limit:
        raise ValueError
    with os.fdopen(_open(path, parent, folder=False), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not _regular(opened) or not _same(before, opened):
            raise ValueError
        raw = stream.read(before.st_size + 1)
        after = os.fstat(stream.fileno())
        current = _lstat(path, parent)
        # Windows lstat and fstat can report different meanings for ctime.
        if (not _regular(after) or not _regular(current) or len(raw) != opened.st_size
                or opened.st_ctime_ns != after.st_ctime_ns or before.st_ctime_ns != current.st_ctime_ns
                or not _same(opened, after) or not _same(after, current)):
            raise ValueError
        return raw

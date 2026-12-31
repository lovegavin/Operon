"""URL CLI block transfer client for docs/protocol/security.md."""

from __future__ import annotations

import base64
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import stat
import threading

import httpx


def _valid_digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def _blocks(count, function):
    """Keep only the active blocks in memory and stop scheduling on the first error."""
    concurrent = min(count, 4)
    indices = iter(range(concurrent, count))
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="operonsi-file") as pool:
        pending = {pool.submit(function, i) for i in range(concurrent)}
        while pending:
            completed, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                future.result()
            for _ in completed:
                index = next(indices, None)
                if index is not None:
                    pending.add(pool.submit(function, index))


class _Transfer:
    def __init__(self, call, direction, path, **fields):
        self.call = call
        row = call("start", direction=direction, path=path, **fields)
        self.transfer_id = row["transfer_id"]
        self.size = row["bytes"]
        self.block_size = row["block_size"]
        self.digest = row["sha256"]
        self.verified = row["verified"]
        self.count = row["blocks"]
        if (row["direction"] != direction or row["path"] != path
                or not _valid_digest(self.transfer_id) or not _valid_digest(self.digest)
                or type(self.size) is not int or not 0 <= self.size < 2**53
                or type(self.block_size) is not int or not 0 < self.block_size <= 2 * 1024 ** 2
                or type(self.count) is not int or self.count != (self.size + self.block_size - 1) // self.block_size
                or not isinstance(self.verified, dict) or any(row[k] != v for k, v in fields.items())):
            raise ValueError("Unexpected transfer metadata")

    def part(self, index):
        offset = index * self.block_size
        return offset, min(self.block_size, self.size - offset)

    def check(self, item, index, data):
        digest = hashlib.sha256(data).hexdigest()
        if (len(data) != self.part(index)[1] or item["index"] != index
                or item["bytes"] != len(data) or item["sha256"] != digest):
            raise ValueError("Block length, offset or checksum mismatch")

    def request(self, action, **fields):
        return self.call(action, transfer_id=self.transfer_id, **fields)

    def finish(self):
        result = self.request("finish")
        if result["bytes"] != self.size or result["sha256"] != self.digest:
            raise ValueError("File verification failed")
        return result

    @contextmanager
    def running(self):
        try:
            yield
        except httpx.TransportError:
            # Restarting the same command revalidates the server and any verified blocks.
            raise
        except BaseException:
            try:
                self.request("cancel")
            except Exception:
                pass
            raise


def _identity(info):
    # Windows path and handle queries can report different meanings for ctime.
    stamp = getattr(info, "st_birthtime_ns", None) if os.name == "nt" else info.st_ctime_ns
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, stamp


def upload(call, source, directory):
    path = Path(source)
    if not path.is_file() or path.is_symlink():
        raise ValueError("Select a regular local file")
    with path.open("rb") as stream:
        initial = os.fstat(stream.fileno())

        def check():
            current, named = os.fstat(stream.fileno()), path.lstat()
            if (not stat.S_ISREG(initial.st_mode) or not stat.S_ISREG(named.st_mode)
                    or getattr(named, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or current.st_ctime_ns != initial.st_ctime_ns
                    or _identity(initial) != _identity(current) or _identity(initial) != _identity(named)):
                raise ValueError("The upload source changed")

        check()
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        check()
        destination = directory.rstrip("/") + "/" + path.name
        session = _Transfer(call, "upload", destination, bytes=initial.st_size, sha256=digest)
        access = threading.Lock()

        def send(index):
            offset, size = session.part(index)
            with access:
                check()
                stream.seek(offset)
                block = stream.read(size)
                check()
            sha = hashlib.sha256(block).hexdigest()
            if len(block) != size:
                raise ValueError("The upload source changed")
            if sha != session.verified.get(str(index)):
                encoded = base64.b64encode(block).decode("ascii")
                session.check(session.request("put", index=index, data=encoded, sha256=sha), index, block)

        with session.running():
            _blocks(session.count, send)
            check()
            return session.finish()


def _open_partial(path):
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (
                hasattr(os, "getuid") and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
            raise ValueError("Cannot safely resume the download")
        fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or not os.path.samestat(info, path.lstat())):
            raise ValueError("Cannot safely resume the download")
        return os.fdopen(fd, "r+b"), info
    except BaseException:
        os.close(fd)
        raise


def download(call, source, destination):
    target = Path(destination)
    if target.exists() or target.is_symlink() or not target.parent.is_dir():
        raise ValueError("Select an unused local destination")
    session = _Transfer(call, "download", source)
    tag = hashlib.sha256(os.fsencode(target.name) + session.transfer_id.encode()).hexdigest()
    partial = target.with_name(".operonsi-" + tag + ".part")
    access = threading.Lock()

    def fetch(index):
        offset, size = session.part(index)
        digest = session.verified.get(str(index))
        if digest:
            with access:
                stream.seek(offset)
                data = stream.read(size)
            if len(data) == size and hashlib.sha256(data).hexdigest() == digest:
                return
        item = session.request("get", index=index)
        data = base64.b64decode(item["data"], validate=True)
        session.check(item, index, data)
        with access:
            stream.seek(offset)
            stream.write(data)

    with session.running():
        stream, info = _open_partial(partial)
        preserve = False
        try:
            with stream:
                _blocks(session.count, fetch)
                stream.flush()
                os.fsync(stream.fileno())
                stream.seek(0)
                if (os.fstat(stream.fileno()).st_size != session.size
                        or hashlib.file_digest(stream, "sha256").hexdigest() != session.digest):
                    raise ValueError("Download integrity check failed")
                checked = _identity(os.fstat(stream.fileno()))
                result = session.finish()
            if _identity(partial.lstat()) != checked or partial.lstat().st_nlink != 1:
                raise ValueError("Local staging file changed")
            os.link(partial, target)
            return result
        except httpx.TransportError:
            preserve = True
            raise
        finally:
            if not preserve and partial.exists() and os.path.samestat(info, partial.lstat()):
                partial.unlink()

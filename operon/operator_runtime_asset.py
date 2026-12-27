"""Pins for the separately distributed operator asset in docs/protocol/asset-library.md."""

import hashlib
import os
from pathlib import Path


FILENAME = "cpython-3.12.16-linux-windows-x86_64.zip"
SHA256 = "75dd84344c8c09a2be1c82f9998c08bc46fbef1cf1222122d539b354e648a2cc"
SIZE = 39613389


def download(directory: Path) -> bytes | None:
    """Serve only verified bytes from the configured public release directory."""
    from . import analysis_files as files

    path = directory / FILENAME
    try:
        before = files._lstat(path, None)
        if not files._regular(before) or before.st_size != SIZE:
            return None
        with os.fdopen(files._open(path, None, folder=False), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not files._regular(opened) or not os.path.samestat(before, opened):
                return None
            payload = stream.read(SIZE + 1)
            if len(payload) != SIZE or hashlib.sha256(payload).hexdigest() != SHA256:
                return None
            after = os.fstat(stream.fileno())
            if (not files._regular(after) or not os.path.samestat(after, files._lstat(path, None))
                    or opened.st_mtime_ns != after.st_mtime_ns or opened.st_size != after.st_size):
                return None
            return payload
    except OSError:
        return None

"""Portable installation inventory used by the local tools in docs/protocol/identity.md."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import stat

from .bytecode import io_path

REMOTE_LAUNCHER = (
    '#!/bin/sh\nset -eu\n'
    'here="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"\n'
    'exec "$here/operonsi" "$@"\n'
).encode("ascii")
STAMP = "python/operonsi-payload.sha256"
FILES = ("LICENSE", "NOTICE", "studio.cmd", "operonsi.cmd", "service.cmd", "uninstall.cmd") if os.name == "nt" else (
    "LICENSE", "NOTICE", "studio", "operonsi", "service.sh", "uninstall.sh")
TREES = ("python", "THIRD_PARTY_NOTICES")


def checked(path, *, directory=False):
    info = io_path(path).lstat()
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise ValueError(f"Unexpected installation entry: {path.name}")
    return info


def read_small(path, limit=1024):
    before = checked(path)
    if before.st_size > limit:
        raise ValueError("Oversize installation record")
    with io_path(path).open("rb") as handle:
        if not os.path.samestat(os.fstat(handle.fileno()), before):
            raise ValueError("Installation record changed")
        value = handle.read(limit + 1)
    if len(value) != before.st_size:
        raise ValueError("Installation record changed")
    return value


def _digest(folder: Path, *, building=False):
    digest = hashlib.sha256()
    def visit(path):
        name = path.relative_to(folder).as_posix()
        if name == STAMP:
            return
        info = io_path(path).lstat()
        if stat.S_ISDIR(info.st_mode):
            checked(path, directory=True)
            if building and path.name == "__pycache__":
                return
            for child in sorted(os.listdir(io_path(path))):
                visit(path / child)
            return
        if os.name != "nt" and stat.S_ISLNK(info.st_mode) and name.startswith("python/"):
            target = os.readlink(path)
            if (os.path.isabs(target) or not path.resolve(strict=True).is_relative_to(folder / "python")
                    or not path.is_file()):
                raise ValueError("Unexpected runtime link")
            record = b"L" + os.fsencode(target)
        else:
            checked(path)
            with io_path(path).open("rb") as handle:
                if not os.path.samestat(os.fstat(handle.fileno()), info):
                    raise ValueError("Installation changed")
                record = b"F" + hashlib.file_digest(handle, "sha256").digest()
        digest.update(name.encode("utf-8") + b"\0" + record + b"\0")

    for name in FILES + TREES:
        checked(folder / name, directory=name in TREES)
        visit(folder / name)
    return digest.hexdigest()


def stamp(folder):
    fingerprint = _digest(folder, building=True)
    with (folder / STAMP).open("x", encoding="ascii") as output:
        output.write(fingerprint + "\n")


def verify(folder):
    recorded = read_small(folder / STAMP).decode("ascii").strip()
    if recorded != _digest(folder):
        raise ValueError("Installation files changed. No removal authorized.")
    return recorded

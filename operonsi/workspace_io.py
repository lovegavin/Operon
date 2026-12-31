"""Checked workspace publications and clipboard operations. See docs/protocol/security.md."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import stat
import tempfile

from .analysis import AnalysisError
from .analysis_files import _lstat, _regular, _plain, _publish_csv, _check_published
from .bytecode import io_path
from .engine.fs import FileLock
from .file_browse import (Visibility, _pinned_folder, client_path, ordinary, workspace_path, public_path,
                          open_visible_file, managed)
from .graphs.bindings import _filename


def location(ws, address, *, personal=False):
    if not isinstance(address, str) or not address.startswith(("~/", "@root/")):
        raise AnalysisError("permission_denied", "Expected a workspace address")
    path = workspace_path(ws, client_path(address))
    return ordinary(Visibility(ws), path, personal=personal)


def guard(ws, shared, size=0):
    return (FileLock(ws.data / "accounts" / "storage" / "root.lock", timeout=30)
            if shared else ws.storage.admit(extra=size))


def check_exchange(path, stream):
    """Keep deployable plans out of ordinary file exchange."""
    from .capsules.exchange import check_shareable
    from .assets.plan import SCHEMA_ID
    import json

    try:
        if path.suffix.casefold() == ".opcapsule":
            check_shareable(stream.read())
            return
        prefix = stream.read(128)
        # A plan may be formatted, renamed, or saved with a byte-order mark.
        wide = prefix.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff", b"\x00{", b"\x00\x00\x00{"))
        prefix = prefix.removeprefix(b"\xef\xbb\xbf").lstrip()
        while not prefix:
            block = stream.read(65536)
            if not block:
                return
            prefix = block.lstrip()
        if wide or prefix.startswith(b"{"):
            stream.seek(0)
            try:
                value = json.load(stream)
            except (ValueError, RecursionError):
                return
            files = value.get("files") if isinstance(value, dict) else None
            if isinstance(value, dict) and (
                    value.get("schema") in (SCHEMA_ID, "asset-plan/1")
                    or str(value.get("plan_id", "")).startswith("asp1_")
                    or isinstance(files, dict) and "asset-plan.json" in files):
                raise ValueError
    except (TypeError, KeyError, ValueError):
        raise AnalysisError("permission_denied", "Cannot exchange deployment plans or unverified capsules") from None
    finally:
        stream.seek(0)


def publish(ws, path, data, authorize, *, internal=False):
    access = Visibility(ws)
    _filename(path.name, "file")
    if not internal:
        ordinary(access, path)
    shared = access.boundary(path) == access.shared
    with guard(ws, shared, len(data)), _pinned_folder(access, path.parent, listing=True) as (folder, fd, verify):
        authorize()
        verify()
        _publish_csv(folder, fd, verify, path.name, data)
    return {"path": public_path(ws, path), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def publish_staged(ws, path, temporary, authorize):
    access = Visibility(ws)
    ordinary(access, path)
    _filename(path.name, "file")
    with temporary.open("rb") as stream:
        source = os.fstat(stream.fileno())
        if not _regular(source):
            raise ValueError
        check_exchange(path, stream)
    shared = access.boundary(path) == access.shared
    with guard(ws, shared, source.st_size), _pinned_folder(access, path.parent, listing=True) as (folder, fd, verify):
        authorize()
        verify()
        now = temporary.lstat()
        if not _regular(now) or not os.path.samestat(now, source) or now.st_size != source.st_size:
            raise AnalysisError("file_changed", "Staging changed")
        if os.name == "nt":
            os.rename(temporary, io_path(path))
        else:
            os.link(temporary, path.name, dst_dir_fd=fd, follow_symlinks=False)
            temporary.unlink()
        _check_published(folder, fd, source, path.name)


def _unused(path, fd):
    try:
        _lstat(path, fd)
    except FileNotFoundError:
        return
    raise FileExistsError


def _snapshot(ws, access, source, dest):
    """Copy regular files via pinned handles. Reject a changed or linked subtree."""
    with _pinned_folder(access, source.parent) as (_, fd, check):
        info = _lstat(source, fd)
        if _regular(info):
            with open_visible_file(ws, str(source)) as (_, stream, size, _):
                check_exchange(source, stream)
                if dest is not None:
                    with dest.open("xb") as out:
                        shutil.copyfileobj(stream, out, 256 * 1024)
                        if out.tell() != size:
                            raise AnalysisError("file_changed", "Source changed")
                return size
        if not _plain(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError
        if dest is not None:
            dest.mkdir(mode=0o700)
        with _pinned_folder(access, source, listing=True) as (_, child_fd, _):
            names = os.listdir(io_path(source) if os.name == "nt" else child_fd)
            total = 0
            for name in names:
                _filename(name, "entry")
                total += _snapshot(ws, access, source / name, dest / name if dest is not None else None)
            check()
            if _lstat(source, fd).st_mtime_ns != info.st_mtime_ns:
                raise AnalysisError("file_changed", "Source changed")
            return total


def paste(ws, sources, destination, move, authorize):
    if (not isinstance(sources, list) or not sources or len(sources) > 500
            or type(move) is not bool or not isinstance(destination, str)
            or not destination.startswith(("~/", "@root/"))):
        raise ValueError
    access = Visibility(ws)
    folder = workspace_path(ws, client_path(destination))
    if access.boundary(folder) != access.personal or managed(access, folder):
        raise AnalysisError("permission_denied", "Paste into your personal workspace only")
    pairs = []
    for address in sources:
        source = location(ws, address, personal=True)
        target = ordinary(access, folder / source.name)
        if folder.is_relative_to(source):
            raise AnalysisError("permission_denied", "Cannot paste a folder inside itself")
        if any(source.name.casefold() == old.name.casefold() or source.is_relative_to(old)
               or old.is_relative_to(source) for old, _ in pairs):
            raise ValueError
        pairs.append((source, target))
    ws.storage.state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with guard(ws, False), _pinned_folder(access, folder, listing=True) as (_, fd, verify):
        for _, target in pairs:
            _unused(target, fd)
        with tempfile.TemporaryDirectory(dir=ws.storage.state) as temp:
            size = 0
            for source, target in pairs:
                with _pinned_folder(access, source.parent) as (_, parent, _):
                    info = _lstat(source, parent)
                    if not (_regular(info) or _plain(info) and stat.S_ISDIR(info.st_mode)):
                        raise ValueError
                if move:
                    _snapshot(ws, access, source, None)
                else:
                    size += _snapshot(ws, access, source, Path(temp) / target.name)
            with guard(ws, False, size):
                committed = []
                try:
                    for source, target in pairs:
                        authorize()
                        verify()
                        _unused(target, fd)
                        if move:
                            with _pinned_folder(access, source.parent) as (_, parent, check):
                                info = _lstat(source, parent)
                                if not (_regular(info) or _plain(info) and stat.S_ISDIR(info.st_mode)):
                                    raise ValueError
                                check()
                                previous = info
                                if os.name == "nt":
                                    os.rename(io_path(source), io_path(target))
                                else:
                                    os.rename(source.name, target.name, src_dir_fd=parent, dst_dir_fd=fd)
                        elif os.name == "nt":
                            previous = (Path(temp) / target.name).lstat()
                            os.rename(Path(temp) / target.name, io_path(target))
                        else:
                            previous = (Path(temp) / target.name).lstat()
                            os.rename(Path(temp) / target.name, target.name, dst_dir_fd=fd)
                        committed.append((source, target, previous))
                    authorize()
                    verify()
                except BaseException:
                    # Undo only entries from this batch. Never replace a newly created source.
                    for source, target, previous in reversed(committed):
                        verify()
                        if not os.path.samestat(_lstat(target, fd), previous):
                            raise AnalysisError("file_changed", "Destination changed during paste")
                        if move:
                            with _pinned_folder(access, source.parent) as (_, parent, check):
                                check()
                                _unused(source, parent)
                                if os.name == "nt":
                                    os.rename(io_path(target), io_path(source))
                                else:
                                    os.rename(target.name, source.name, src_dir_fd=fd, dst_dir_fd=parent)
                        elif os.name == "nt":
                            os.rename(io_path(target), Path(temp) / target.name)
                        else:
                            os.rename(target.name, Path(temp) / target.name, src_dir_fd=fd)
                    raise
    return {"paths": [public_path(ws, target) for _, target in pairs], "moved": move}

"""Authenticated, streaming uploads to the serving root. See docs/protocol/identity.md."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hashlib
import os

from operonsi.accounts import AccountsError
from operonsi.transfer_dispatch import check_connection
from operonsi.analysis import AnalysisError, Workspace
from operonsi.analysis_files import (_check_published, _lstat, _pinned_directory, _regular, _stage)
from operonsi.bytecode import io_path
from operonsi.file_browse import Visibility, ordinary, provision, _pinned_folder, public_path
from operonsi.graphs.bindings import _filename
from operonsi.engine.fs import FileLock
from .errors import ApiError


def _check(verify, ws):
    check_connection()
    principal = verify()
    if (principal.username != ws.username or principal.account["created_at"] != ws.created_at
            or principal.is_operator != ws.admin):
        raise ApiError("permission_denied", "Account changed", status=403)


@asynccontextmanager
async def metered(ws, stream, verify, *, length=None, personal=True, shared=False, maximum=None):
    storage = ws.storage
    try:
        storage.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        from operonsi.transfer_usage import charge_async, preflight
        _check(verify, ws)
        available = None
        if personal and storage.account().get("storage_bytes"):
            available = (await asyncio.to_thread(storage.summary))["remaining_bytes"]
        if available is not None and length is not None and length > available:
            raise ApiError("storage_quota_exceeded", "Not enough workspace space", status=413)
        if length is not None:
            preflight(ws, "upload", length, shared)
        async def chunks():
            total = 0
            async for data in stream:
                for offset in range(0, len(data), 256 * 1024):
                    block = data[offset:offset + 256 * 1024]
                    total += len(block)
                    if available is not None and total > available:
                        raise ApiError("storage_quota_exceeded", "Not enough workspace space", status=413)
                    if maximum is not None and total > maximum:
                        raise ApiError("request_too_large", "File too large", status=413)
                    if length is not None and total > length:
                        raise ApiError("invalid_request", "Unexpected upload length")
                    await charge_async(ws, "upload", len(block), shared, lambda: _check(verify, ws))
                    yield block
            if length is not None and total != length:
                raise ApiError("invalid_request", "Incomplete upload")
            _check(verify, ws)
        yield chunks()
    except AnalysisError as exc:
        raise ApiError(exc.code, str(exc), status=413 if exc.code in ("storage_quota_exceeded", "transfer_quota_exceeded") else 403) from None
    except (AccountsError, OSError, RuntimeError):
        raise ApiError("upload_failed", "Cannot complete this upload", status=409) from None


def _unused(path, parent):
    try:
        _lstat(path, parent)
    except FileNotFoundError:
        return
    raise ApiError("already_exists", "A file with that name already exists", status=409)


def write_guard(ws, shared, sizes=None, *, extra=0):
    if shared:
        return FileLock(ws.data / "accounts" / "storage" / "root.lock", timeout=30)
    return ws.storage.admit(sizes, extra=extra)


async def upload(request, ws: Workspace, verify, name, *, directory=None, maximum=None):
    try:
        _filename(name, "upload")
        length = request.headers.get("content-length")
        if length is not None:
            if not length.isascii() or not length.isdecimal() or len(length) > 18:
                raise ValueError
            length = int(length)
    except ValueError:
        raise ApiError("invalid_argument", "Expected one filename and a valid length") from None
    access = Visibility(ws)
    folder = access.inputs if directory is None else directory
    shared = access.boundary(folder) == access.shared
    provision(ws, shared=shared)
    ordinary(access, folder / name)
    async with metered(ws, request.stream(), verify, length=length, personal=not shared, shared=shared, maximum=maximum) as chunks:
        path = folder / name
        staging = ws.storage.state.absolute()
        if staging.resolve() != staging:
            raise ApiError("permission_denied", "Invalid staging directory")
        with _pinned_folder(access, folder, create=folder in (access.personal, access.inputs, access.shared), listing=True) as (_, parent, check), \
                _pinned_directory(access.data, staging.relative_to(access.data).parts) as (_, temp_fd, checked):
            _unused(path, parent)
            digest = hashlib.sha256()
            size = 0
            # The partial file is outside both visible trees, even for the uploader.
            import uuid
            fd, temp = _stage(staging, temp_fd, uuid.uuid4().hex + ".part")
            try:
                with os.fdopen(fd, "wb") as out:
                    async for block in chunks:
                        if await asyncio.to_thread(out.write, block) != len(block):
                            raise OSError
                        digest.update(block)
                        size += len(block)
                    await asyncio.to_thread(out.flush)
                    await asyncio.to_thread(os.fsync, fd)
                    staged = os.fstat(fd)
                if (maximum and not size) or not _regular(staged) or staged.st_size != size:
                    raise ApiError("invalid_argument", "Expected a complete, non-empty file")

                from operonsi.workspace_io import check_exchange
                def publish():
                    with (staging / temp).open("rb") as staged_file:
                        check_exchange(path, staged_file)
                    with write_guard(ws, shared, extra=size):
                        _check(verify, ws)
                        check()
                        checked()
                        _unused(path, parent)
                        if not os.path.samestat(staged, _lstat(staging / temp, temp_fd)):
                            raise OSError
                        if os.name == "nt":
                            os.rename(temp, io_path(path))
                        else:
                            os.link(temp, name, src_dir_fd=temp_fd, dst_dir_fd=parent, follow_symlinks=False)
                            os.unlink(temp, dir_fd=temp_fd)
                        _check_published(folder, parent, staged, name)

                from starlette.concurrency import run_in_threadpool
                await run_in_threadpool(publish)
            finally:
                try:
                    os.unlink(temp, dir_fd=None if os.name == "nt" else temp_fd)
                except FileNotFoundError:
                    pass
    return {"name": name, "path": public_path(ws, path), "bytes": size, "sha256": digest.hexdigest()}

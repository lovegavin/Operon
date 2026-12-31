"""Workspace file actions for both Studio views. See docs/protocol/identity.md."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import hashlib
import io
import os
from pathlib import Path
import stat
import tempfile
from urllib.parse import quote

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from operonsi.accounts import AccountsError
from operonsi.transfer_usage import charge, charge_async
from operonsi import transfer_dispatch
from operonsi.analysis import AnalysisError, Workspace
from operonsi.analysis_files import _lstat, _plain, _regular, _publish_csv
from operonsi.bytecode import io_path
from operonsi.file_browse import Visibility, ordinary, _pinned_folder, client_path, open_visible_file, public_path, workspace_path
from operonsi.graphs.bindings import _filename
from operonsi.workspace_io import check_exchange
from . import workspace_upload
from .errors import ApiError

TEXT_LIMIT = 2 * 1024**2


@contextmanager
def _errors():
    try:
        yield
    except FileNotFoundError:
        raise ApiError("path_not_found", "File or directory not found", status=404) from None
    except FileExistsError:
        raise ApiError("already_exists", "Name already in use", status=409) from None
    except AnalysisError as exc:
        raise ApiError(exc.code, str(exc), status=413 if exc.code in ("storage_quota_exceeded", "transfer_quota_exceeded") else 403) from None
    except (AccountsError, PermissionError):
        raise ApiError("permission_denied", "Workspace access denied", status=403) from None
    except (OSError, RuntimeError):
        raise ApiError("workspace_busy", "File in use or folder not empty", status=409) from None
    except (ValueError, TypeError):
        raise ApiError("invalid_argument", "Invalid file name or path") from None


def _item(ws, value):
    path = workspace_path(ws, client_path(value))
    access = Visibility(ws)
    ordinary(access, path)
    if path == access.boundary(path):
        raise ApiError("permission_denied", "Workspace roots cannot be changed")
    _filename(path.name, "file")
    return access, path


def _text(ws, value, mode, lines, verify=None):
    path = workspace_path(ws, client_path(value))
    ordinary(Visibility(ws), path)
    if type(lines) is not int or not 1 <= lines <= 10000 or mode not in ("head", "tail", "read"):
        raise ApiError("invalid_argument", "Invalid line range")
    with open_visible_file(ws, str(path)) as (_, stream, size, _):
        if mode == "read" and size > TEXT_LIMIT:
            raise ApiError("text_too_large", "Use head or tail for large files", status=413)
        check_exchange(path, stream)
        if mode == "tail" and size > TEXT_LIMIT:
            stream.seek(size - TEXT_LIMIT)
        data = stream.read(TEXT_LIMIT)
    if mode == "head":
        data = b"".join(data.splitlines(keepends=True)[:lines])
    if mode == "tail":
        data = b"".join(data.splitlines(keepends=True)[-lines:])
    try:
        if b"\0" in data:
            raise ValueError
        text = data.decode("utf-8")
    except ValueError:
        raise ApiError("not_text", "Expected UTF-8 text") from None
    charge(ws, "download", len(data), public_path(ws, path).startswith("@root/"), verify)
    result = {"text": text, "bytes": size}
    if mode == "read":
        result["sha256"] = hashlib.sha256(data).hexdigest()
    return result


def _action(ws, action, value, name, verify):
    with _errors():
        access, path = _item(ws, value)
        shared = access.boundary(path) == access.shared
        if shared and action in ("mkdir", "touch"):
            raise ApiError("permission_denied", "Create files and folders in your personal workspace", status=403)
    with _errors(), workspace_upload.write_guard(ws, shared):
        workspace_upload._check(verify, ws)
        with _pinned_folder(access, path.parent, listing=True) as (folder, fd, check):
            win = os.name == "nt"
            source = io_path(path) if win else path.name
            parent = None if win else fd
            if action in ("mkdir", "touch"):
                with workspace_upload.write_guard(ws, shared, extra=1):
                    if action == "mkdir":
                        os.mkdir(source, 0o700, dir_fd=parent)
                    else:
                        _publish_csv(folder, fd, check, path.name, b"")
                return {"path": public_path(ws, path)}
            if action not in ("rename", "delete") or path == access.inputs:
                raise ApiError("invalid_argument", "Choose a file or a non-reserved folder")
            info = _lstat(path, fd)
            directory = _plain(info) and stat.S_ISDIR(info.st_mode)
            if not directory and not _regular(info):
                raise ApiError("permission_denied", "This item cannot be changed")
            check()
            if action == "rename":
                _filename(name, "name")
                target = folder / name
                ordinary(access, target)
                workspace_upload._unused(target, fd)
                if not directory:
                    with open_visible_file(ws, str(path)) as (_, stream, _, _):
                        check_exchange(path, stream)
                        if target.suffix.casefold() == ".opcapsule" and path.suffix.casefold() != ".opcapsule":
                            check_exchange(target, stream)
                workspace_upload._check(verify, ws)
                check()
                if win:
                    os.rename(source, io_path(target))
                else:
                    os.rename(source, name, src_dir_fd=fd, dst_dir_fd=fd)
                return {"path": public_path(ws, target)}
            (os.rmdir if directory else os.unlink)(source, dir_fd=parent)
            return {"removed": path.name}


def _save(ws, value, digest, content, verify):
    with _errors():
        access, path = _item(ws, value)
        shared = access.boundary(path) == access.shared
    with _errors(), workspace_upload.write_guard(ws, shared):
        workspace_upload._check(verify, ws)
        if b"\0" in content:
            raise ValueError
        content.decode("utf-8")
        check_exchange(path, io.BytesIO(content))
        with _pinned_folder(access, path.parent, listing=True) as (folder, fd, check):
            with open_visible_file(ws, str(path)) as (_, stream, size, _):
                original = os.fstat(stream.fileno())
                check_exchange(path, stream)
                if size > TEXT_LIMIT or hashlib.sha256(stream.read()).hexdigest() != digest:
                    raise ApiError("file_changed", "Reopen this file before editing", status=409)
            with workspace_upload.write_guard(ws, shared, {path: len(content)}):
                ws.storage.state.mkdir(parents=True, exist_ok=True, mode=0o700)
                with tempfile.NamedTemporaryFile(dir=ws.storage.state, delete=False) as out:
                    temporary = Path(out.name)
                    try:
                        out.write(content)
                        out.flush()
                        os.fsync(out.fileno())
                    except BaseException:
                        out.close()
                        temporary.unlink(missing_ok=True)
                        raise
                try:
                    check()
                    workspace_upload._check(verify, ws)
                    current = _lstat(path, fd)
                    if (not _regular(current) or not os.path.samestat(original, current)
                            or current.st_size != size or current.st_mtime_ns != original.st_mtime_ns):
                        raise ApiError("file_changed", "File changed", status=409)
                    if os.name == "nt":
                        os.replace(temporary, io_path(path))
                    else:
                        os.replace(temporary, path.name, dst_dir_fd=fd)
                finally:
                    temporary.unlink(missing_ok=True)
        return {"path": public_path(ws, path), "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}


class _Download(StreamingResponse):
    """Release the pinned file even when the connection fails before the first read."""

    def __init__(self, resources, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.resources = resources

    async def __call__(self, scope, receive, send):
        with self.resources:
            return await super().__call__(scope, receive, send)


def mount(app, root, accounts, principal):
    def current(request):
        return Workspace(accounts.data_root, principal(request).account, root=root)

    @app.post("/api/workspace/upload", status_code=201)
    async def upload(request: Request, name: str = "", directory: str = ""):
        ws = current(request)
        with _errors():
            if set(request.query_params) - {"name", "directory"}:
                raise ValueError
            folder = workspace_path(ws, client_path(directory)) if directory else None
            return await workspace_upload.upload(request, ws, lambda: principal(request), name, directory=folder)

    @app.post("/api/workspace/files")
    def files(request: Request, action: str, path: str, name: str = ""):
        return _action(current(request), action, path, name, lambda: principal(request))

    @app.get("/api/workspace/text")
    async def read(request: Request, path: str, mode: str = "read", lines: int = 10):
        ws = current(request)
        with _errors():
            return await transfer_dispatch.run(_text, ws, path, mode, lines,
                                               lambda: workspace_upload._check(lambda: principal(request), ws))

    @app.put("/api/workspace/text")
    async def save(request: Request, path: str, sha256: str):
        ws = current(request)
        verify = lambda: principal(request)
        with _errors():
            access, selected = _item(ws, path)
            shared = access.boundary(selected) == access.shared
        content = bytearray()
        async with workspace_upload.metered(ws, request.stream(), verify, personal=False, shared=shared, maximum=TEXT_LIMIT) as chunks:
            async for block in chunks:
                content.extend(block)
            return await run_in_threadpool(_save, ws, path, sha256, bytes(content), verify)

    @app.get("/api/workspace/download")
    async def download(request: Request, path: str):
        ws = current(request)
        stack = ExitStack()
        with _errors():
            selected = workspace_path(ws, client_path(path))
            ordinary(Visibility(ws), selected)
            shared = public_path(ws, selected).startswith("@root/")
            try:
                _, stream, size, check = stack.enter_context(open_visible_file(ws, str(selected)))
                await run_in_threadpool(check_exchange, selected, stream)
                from operonsi.transfer_usage import reserve_download
                ticket = stack.enter_context(reserve_download(ws, size, shared))
                if not size:
                    stack.close()
            except BaseException:
                stack.close()
                raise

        def verify_source():
            workspace_upload._check(lambda: principal(request), ws)
            check()

        async def chunks():
            remaining = size
            while remaining:
                block = await run_in_threadpool(stream.read, min(remaining, 256 * 1024))
                if not block:
                    raise OSError("The download source changed")
                await charge_async(ws, "download", len(block), shared, verify_source, ticket=ticket)
                remaining -= len(block)
                if not remaining:
                    # Content-Length lets a client edit immediately after the last
                    # byte. Finish verification and release Windows handles first.
                    stack.close()
                yield block

        return _Download(stack, chunks(), media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(selected.name, safe=""),
            "Content-Length": str(size), "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

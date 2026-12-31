"""Resumable file transfers under docs/protocol/security.md."""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import shutil
import tempfile
import time

from .analysis import AnalysisError, _create, _digest, _id, _local_paths, _read, _REVISION
from .engine.fs import FileLock
from .file_browse import Visibility, _pinned_folder, open_visible_file, public_path
from .graphs.bindings import _fields
from .transfer_usage import preflight, record_payload, wait_for_rate
from .workspace_io import check_exchange, location, publish_staged

MAX_BLOCK = 2 * 1024**2
IDLE = 24 * 3600
COMMANDS = {
    "transfer.start": ("Start or resume by workspace path, direction, upload length and SHA-256", "invoke", "user"),
    "transfer.put": ("Transfer a numbered base64 upload block and SHA-256", "invoke", "user"),
    "transfer.get": ("Read one verified download block by index", "query", "user"),
    "transfer.finish": ("Verify all blocks and commit this transfer", "invoke", "user"),
    "transfer.cancel": ("Discard temporary transfer data", "invoke", "user"),
}
_ARGS = {
    "start": (("direction", "path"), ("bytes", "sha256")),
    "get": (("transfer_id", "index"), ()),
    "put": (("transfer_id", "index", "data", "sha256"), ()),
    "finish": (("transfer_id",), ()),
    "cancel": (("transfer_id",), ()),
}
SCHEMAS = {
    "transfer." + action: {"type": "object", "required": list(req), "additionalProperties": False,
                           "properties": {k: {"type": "integer" if k in ("index", "bytes") else "string"}
                                          for k in req + optional}}
    for action, (req, optional) in _ARGS.items()
}


def _identity(stream):
    info = os.fstat(stream.fileno())
    return [info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size]


def _open_download(ws, row, index=None):
    with open_visible_file(ws, row["path"]) as (path, stream, size, check):
        if index is None:
            check_exchange(path, stream)
            row["bytes"] = size
            row["identity"] = _identity(stream)
            row["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
            return
        if _identity(stream) != row["identity"]:
            raise AnalysisError("file_changed", "The source changed. Start a new transfer.")
        stream.seek(index * row["block_size"])
        data = stream.read(row["block_size"])
        check()
        return data


def _parts(row):
    return (row["bytes"] + row["block_size"] - 1) // row["block_size"]


def _check_index(row, index):
    if type(index) is not int or not 0 <= index < _parts(row):
        raise ValueError


def _summary(row):
    return {k: row[k] for k in ("transfer_id", "direction", "path", "bytes", "sha256", "block_size")} | {
        "blocks": _parts(row), "verified": row["verified"]}


def _expire(directory):
    now = time.time()
    for folder in directory.iterdir():
        if not _REVISION.fullmatch(folder.name) or not folder.is_dir() or folder.is_symlink():
            continue
        try:
            if now - folder.stat().st_mtime < IDLE:
                continue
            with FileLock(directory / (folder.name + ".lock"), timeout=0):
                if now - folder.stat().st_mtime >= IDLE:
                    shutil.rmtree(folder)
        except (TimeoutError, FileNotFoundError):
            continue


def sweep(data_root, stopping):
    """Expire abandoned transfers even when no client reconnects."""
    storage = data_root / "accounts" / "storage"
    while not stopping.is_set():
        if storage.is_dir() and not storage.is_symlink():
            for directory in storage.glob("*/transfers"):
                if stopping.is_set():
                    return
                try:
                    if directory.resolve() == directory.absolute() and directory.is_dir():
                        _expire(directory)
                except OSError:
                    continue
        stopping.wait(60)


def _start(ws, args, directory, authorize):
    path = location(ws, args["path"])
    shared = args["path"].startswith("@root/")
    row = {"path": public_path(ws, path), "direction": args["direction"]}
    if row["direction"] == "upload":
        size = args.get("bytes")
        if type(size) is not int or not 0 <= size <= 2**53 - 1:
            raise ValueError
        row.update(bytes=size, sha256=_id(_REVISION, args.get("sha256")))
        from src.web.v0.workspace_upload import _unused
        with _pinned_folder(Visibility(ws), path.parent) as (_, fd, _):
            _unused(path, fd)
        if not shared:
            with ws.storage.admit(extra=size):
                pass
    elif row["direction"] == "download" and set(args) == {"direction", "path"}:
        _open_download(ws, row)
    else:
        raise ValueError
    fingerprint = _digest([ws.base.name, row])
    active = [d for d in directory.iterdir() if _REVISION.fullmatch(d.name)
              and d.is_dir() and not d.is_symlink()]
    transfer = None
    for candidate in active:
        meta = candidate / "info.json"
        with FileLock(directory / (candidate.name + ".lock")):
            if meta.exists() and _read(meta).get("fingerprint") == fingerprint:
                transfer = candidate.name
                break
    resuming = transfer is not None
    transfer = transfer or secrets.token_hex(32)
    row["fingerprint"] = fingerprint
    row.update(transfer_id=transfer, verified={}, block_size=min(MAX_BLOCK, max(64 * 1024, row["bytes"] // 32)))
    folder = directory / transfer
    with FileLock(directory / (transfer + ".lock")):
        authorize()
        active = [d for d in directory.iterdir() if d.is_dir() and _REVISION.fullmatch(d.name)]
        if not folder.exists() and len(active) >= 16:
            raise AnalysisError("transfer_busy", "Finish or cancel an existing transfer")
        state = folder / "info.json"
        remaining = row["bytes"]
        if resuming and not state.exists():
            raise AnalysisError("not_found", "Transfer ended while resuming")
        if state.exists():
            saved = _read(state)
            if {**saved, "verified": {}} != row:
                raise AnalysisError("file_changed", "Transfer was replaced")
            for i, digest in saved["verified"].items():
                if row["direction"] == "upload":
                    block = folder / str(int(i))
                    if not block.is_file() or block.is_symlink():
                        continue
                    data = block.read_bytes()
                    if hashlib.sha256(data).hexdigest() != digest:
                        continue
                    remaining -= len(data)
                row["verified"][i] = digest
        preflight(ws, row["direction"], remaining if row["direction"] == "upload" else 0, shared)
        authorize()
        new = not folder.exists()
        folder.mkdir(exist_ok=True, mode=0o700)
        try:
            _create(state, row, replace=True)
        except BaseException:
            if new:
                shutil.rmtree(folder)
            raise
        return _summary(row)


def _finish(ws, folder, row, authorize):
    if len(row["verified"]) != _parts(row):
        raise AnalysisError("transfer_incomplete", "Resume missing blocks first")
    path = location(ws, row["path"])
    if row["direction"] == "download":
        with open_visible_file(ws, row["path"]) as (_, stream, _, _):
            if row["identity"] != _identity(stream):
                raise AnalysisError("file_changed", "Source changed")
    else:
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as output:
            digest = hashlib.sha256()
            try:
                for index in range(_parts(row)):
                    data = (folder / str(index)).read_bytes()
                    if hashlib.sha256(data).hexdigest() != row["verified"][str(index)]:
                        raise AnalysisError("file_changed", "Resume changed blocks first")
                    output.write(data)
                    digest.update(data)
                if output.tell() != row["bytes"] or digest.hexdigest() != row["sha256"]:
                    raise AnalysisError("integrity_error", "Incomplete or incorrect upload")
                output.flush()
                os.fsync(output.fileno())
                output.close()
                from pathlib import Path
                publish_staged(ws, path, Path(output.name), authorize)
            finally:
                output.close()
                if os.path.exists(output.name):
                    os.unlink(output.name)
    shutil.rmtree(folder)
    return {"path": row["path"], "bytes": row["bytes"], "sha256": row["sha256"]}


def execute(ws, action, args, authorize):
    req, optional = _ARGS[action]
    _fields(args, action, set(req), set(optional))
    directory = ws.storage.state / "transfers"
    _local_paths(ws.storage.state, directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if action == "start":
        with FileLock(directory / "admission.lock", timeout=30):
            _expire(directory)
            return _start(ws, args, directory, authorize)
    transfer = _id(_REVISION, args["transfer_id"])
    folder = directory / transfer
    state = folder / "info.json"
    _local_paths(folder, state)
    if not state.exists():
        raise AnalysisError("not_found", "Unknown transfer")
    lock = FileLock(directory / (transfer + ".lock"))
    with lock:
        authorize()
        row = _read(state)
        if action in ("finish", "cancel"):
            actor = authorize()
            if actor.get("credential_kind"):
                from .mcp_server import _scope_allows
                if not _scope_allows(actor["scope"], "workspace." + row["direction"]):
                    raise AnalysisError("permission_denied", "Missing transfer scope")
        if time.time() - folder.stat().st_mtime >= IDLE or action == "cancel":
            shutil.rmtree(folder)
            if action == "cancel":
                return {"cancelled": True}
            raise AnalysisError("not_found", "Transfer expired")
        location(ws, row["path"])
        if action == "finish":
            try:
                return _finish(ws, folder, row, authorize)
            except AnalysisError as error:
                if error.code != "transfer_incomplete":
                    shutil.rmtree(folder, ignore_errors=True)
                raise
            except (ValueError, OSError):
                shutil.rmtree(folder, ignore_errors=True)
                raise
        index = args["index"]
        _check_index(row, index)
        if action != ("get" if row["direction"] == "download" else "put"):
            raise ValueError
    shared = row["path"].startswith("@root/")
    length = min(row["block_size"], row["bytes"] - index * row["block_size"])
    if action == "put":
        if not isinstance(args["data"], str) or len(args["data"]) > (MAX_BLOCK + 2) // 3 * 4:
            raise ValueError
        data = base64.b64decode(args["data"], validate=True)
        if len(data) != length:
            raise ValueError

    def still_active():
        authorize()
        if not state.is_file():
            raise AnalysisError("not_found", "Transfer is no longer active")

    # Cancellation stays responsive while waiting. Order the debit and block
    # commit together with respect to cancellation, expiry and completion.
    wait_for_rate(ws, row["direction"], length, shared, verify=still_active)
    with lock:
        live = _read(state)
        if transfer != live["transfer_id"] or live["fingerprint"] != row["fingerprint"]:
            raise AnalysisError("file_changed", "Transfer changed")
        if time.time() - folder.stat().st_mtime >= IDLE:
            shutil.rmtree(folder)
            raise AnalysisError("not_found", "Transfer expired")
        authorize()
        if action == "get":
            # Do not cache or debit bytes read before a potentially long wait.
            try:
                data = _open_download(ws, live, index)
                if len(data) != length:
                    raise AnalysisError("file_changed", "The download source changed")
            except (AnalysisError, OSError):
                shutil.rmtree(folder, ignore_errors=True)
                raise
        digest = hashlib.sha256(data).hexdigest()
        authorize()
        record_payload(ws, row["direction"], len(data), shared)
        result = {"index": index, "bytes": len(data), "sha256": digest}
        if action == "put":
            if digest != args["sha256"] or live["verified"].get(str(index), digest) != digest:
                raise AnalysisError("integrity_error", "Block digest mismatch")
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as staged:
                staged.write(data)
                staged.flush()
                os.fsync(staged.fileno())
            os.replace(staged.name, folder / str(index))
        else:
            result["data"] = base64.b64encode(data).decode("ascii")
        live["verified"][str(index)] = digest
        _create(state, live, replace=True)
        return result

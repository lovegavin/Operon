"""Private run tickets under docs/protocol/capsule-run.md."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import json
import os
import uuid

_SIZE = 1024  # Reserve space for the final state at admission, even under a later quota reduction.


def _receipt(capsule, run, revision, state, *, digest=None, error=None, total=None, completed=0, operator=None):
    document = {"run_id": run, "revision": revision, "capsule_id": capsule, "state": state,
                "result_sha256": digest, "error": error, "completed": completed, "total": total, "operator": operator}
    raw = json.dumps(document, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    if len(raw) >= _SIZE:
        raise ValueError("Invalid receipt metadata")
    return raw.ljust(_SIZE - 1) + b"\n"


@contextmanager
def _destination(ws, run, *, terminal=False):
    from ..analysis import _RUN, _id
    from ..analysis_files import _pinned_directory
    from ..file_browse import workspace_root

    if terminal and ws.storage.account()["status"] != "active":
        # Only a previously reserved ticket for this same creation identity may
        # be finalized after disablement. Never resolve a successor's directory.
        from ..accounts import Accounts
        from ..analysis import AnalysisError
        document = Accounts._read_accounts(ws.storage.accounts)
        if document["accounts"].get(ws.username, {}).get("created_at") != ws.created_at:
            raise AnalysisError("permission_denied", "Workspace account changed")
        directory = Accounts._workspace_directory(ws.data, document, ws.username, None) / "receipts"
    else:
        directory = workspace_root(ws) / "receipts"
    root = ws.data.resolve()
    with _pinned_directory(root, directory.relative_to(root).parts, create=not terminal) as (folder, fd, verify):
        yield folder / (_id(_RUN, run) + ".json"), fd, verify


def _store(path, fd, verify, raw, *, replace=False):
    from ..analysis import AnalysisError
    from ..analysis_files import _lstat, _regular, _stage, _write_staged, _move_staged
    from ..bytecode import io_path

    descriptor, temporary = _stage(path.parent, fd, ".receipt-" + uuid.uuid4().hex)
    temporary = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            info = os.fstat(stream.fileno())
            _write_staged(stream, temporary, raw)
        verify()
        if not replace:
            _move_staged(path.parent, fd, verify, temporary.name, info, path.name)
        else:
            if not _regular(_lstat(path, fd)):
                raise AnalysisError("permission_denied", "Invalid run receipt")
            if os.name == "nt":
                os.replace(io_path(temporary), io_path(path))
            else:
                os.replace(temporary.name, path.name, src_dir_fd=fd, dst_dir_fd=fd)
        verify()
    finally:
        try:
            if os.name == "nt":
                os.unlink(io_path(temporary))
            else:
                os.unlink(temporary.name, dir_fd=fd)
        except FileNotFoundError:
            pass


@contextmanager
def accepting(ws, capsule, run, revision, state, total):
    if not ws.storage.accounts.exists():
        yield
        return
    with _destination(ws, run) as (path, fd, verify):
        with ws.storage.admit({path: _SIZE}, extra=1024):
            _store(path, fd, verify, _receipt(capsule, run, revision, state, total=total))
            try:
                yield
            except BaseException:
                verify()
                if os.name == "nt":
                    path.unlink(missing_ok=True)
                else:
                    os.unlink(path.name, dir_fd=fd)
                raise


def finish(ws, record):
    state = "cancelled" if record.get("error", {}).get("code") == "cancelled" else record["status"]
    update(ws, record, state=state)


def update(ws, record, *, state, operator=None):
    if not hasattr(ws, "username") or not ws.storage.accounts.exists():
        return
    from ..analysis import AnalysisError

    try:
        if ws.storage.account()["status"] != "active" and state != "cancelled":
            return
    except AnalysisError as error:
        if error.code == "permission_denied":
            return
        raise
    run = record["run_id"]
    with ws.storage.lock, _destination(ws, run, terminal=state == "cancelled") as (path, fd, verify):
        try:
            current = _checked(path, fd)
        except FileNotFoundError:
            return  # pre-existing run without a personal ticket
        except (ValueError, TypeError, KeyError, AnalysisError) as error:
            raise AnalysisError("integrity_error", "Invalid run receipt") from error
        if any(current.get(k) != record[k] for k in ("run_id", "capsule_id", "revision")):
            raise AnalysisError("integrity_error", "Receipt identity changed")
        code = record.get("error", {}).get("code")
        raw = _receipt(record["capsule_id"], run, record["revision"],
                       state, total=current["total"], operator=operator,
                       completed=sum(step["status"] == "succeeded" for step in record["steps"]),
                       digest=record.get("result_sha256"), error=None if state == "started" else code)
        ws.storage.account()
        _store(path, fd, verify, raw, replace=True)


def _checked(path, parent):
    from ..analysis import _CAPSULE, _REVISION, _RUN, _id
    from ..analysis_files import _lstat, _regular
    from ..assets.inspection import _read

    info = _lstat(path, parent)
    if not _regular(info) or info.st_size != _SIZE:
        raise ValueError
    raw = _read(path, parent)
    item = json.loads(raw)
    capsule = _id(_CAPSULE, item["capsule_id"])
    run = _id(_RUN, item["run_id"])
    revision = _id(_REVISION, item["revision"])
    status, total, completed = item["state"], item["total"], item["completed"]
    digest, operator, error = item["result_sha256"], item["operator"], item["error"]
    if (path.name != run + ".json" or status not in ("queued", "started", "succeeded", "failed", "cancelled")
            or type(total) is not int or type(completed) is not int or not 0 <= completed <= total or total <= 0
            or (status == "succeeded") != (digest is not None)
            or (digest is not None and (completed != total or not isinstance(digest, str) or not _REVISION.fullmatch(digest)))
            or (error is not None and not isinstance(error, str))
            or (operator is not None and (status != "started" or not isinstance(operator, dict)
                or operator.keys() != {"operator_id", "library_id", "library_version"}
                or not all(isinstance(v, str) and v for v in operator.values())))
            or raw != _receipt(capsule, run, revision, status, total=total, completed=completed,
                              digest=digest, operator=operator, error=error)):
        raise ValueError
    return item


def read(ws, run):
    from ..analysis import AnalysisError

    with ws.storage.lock, _destination(ws, run) as (path, fd, verify):
        try:
            item = _checked(path, fd)
        except (ValueError, TypeError, KeyError, AnalysisError) as error:
            raise AnalysisError("integrity_error", "Invalid run receipt") from error
        verify()
        if ws.storage.account()["status"] != "active":
            raise AnalysisError("permission_denied", "Workspace account unavailable")
        return item


def listing(ws, offset=0):
    from ..analysis import AnalysisError, _RUN
    from ..analysis_files import _lstat, _regular
    from ..bytecode import io_path
    from ..file_browse import Visibility, _pinned_folder

    if type(offset) is not int or offset < 0:
        raise AnalysisError("invalid_argument", "Invalid page offset")
    access = Visibility(ws)
    candidates, items, unavailable = [], [], 0
    with ws.storage.lock, _pinned_folder(access, access.personal / "receipts", create=True, listing=True) as (folder, fd, verify):
        for name in os.listdir(io_path(folder) if os.name == "nt" else fd):
            if not name.endswith(".json") or not _RUN.fullmatch(name[:-5]):
                continue
            try:
                info = _lstat(folder / name, fd)
                if not _regular(info) or info.st_size != _SIZE:
                    raise ValueError
                candidates.append((info.st_mtime_ns, name))
            except (OSError, ValueError):
                unavailable += 1
        candidates.sort(reverse=True)
        for _, name in candidates[offset:offset + 25]:
            try:
                items.append(_checked(folder / name, fd))
            except (OSError, KeyError, TypeError, ValueError, AnalysisError):
                unavailable += 1
        verify()
        if ws.storage.account()["status"] != "active":
            raise AnalysisError("permission_denied", "Workspace account unavailable")
    return {"items": items, "offset": offset, "total": len(candidates),
            **({"unavailable_count": unavailable} if unavailable else {})}

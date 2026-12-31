"""Read-only receipt projections for the v0 HTTP API."""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any

from operonsi import history_files, url_operations
from operonsi.accounts import DEPLOY_ASSETS
from operonsi.receipts import ReceiptError, ReceiptStore, owner_account

from src.web.v0.errors import ApiError

DEFAULT_LIMIT = 50
MAX_LIMIT = 500


def _normalize_limit(limit: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError) as error:
        raise ApiError("invalid_argument", "limit must be an integer") from error
    if value < 1:
        raise ApiError("invalid_argument", "limit must be positive")
    return min(value, MAX_LIMIT)


def _document_error(document: dict[str, Any]) -> dict[str, Any] | None:
    """Return the public error, including module-interpreter receipts."""
    error = document.get("error")
    if isinstance(error, dict) and (error.get("message") or error.get("code")):
        return error
    detail = document.get("detail")
    if (
        isinstance(detail, dict)
        and document.get("state") not in (None, "succeeded", "queued", "running")
        and (detail.get("message") or detail.get("code"))
    ):
        return {
            "code": str(detail.get("code") or "command_failed"),
            "message": str(detail.get("message") or ""),
        }
    return None


def summary(document: dict[str, Any]) -> dict[str, Any]:
    """The list row the UI needs; never the full console body."""
    started = document.get("started_at") or document.get("created_at")
    created = document.get("created_at") or started
    executor = document.get("executor")
    actor = document.get("actor")
    account = executor.get("account") if isinstance(executor, dict) else None
    if not account and isinstance(actor, dict):
        account = actor.get("account")
    error = _document_error(document)
    return {
        "receipt_id": document.get("receipt_id"),
        "command": document.get("command"),
        "state": document.get("state"),
        "started_at": started,
        "finished_at": document.get("finished_at") or created,
        "seq": document.get("seq"),
        "plan_id": document.get("plan_id"),
        "target": document.get("target"),
        "duration_ms": document.get("duration_ms"),
        "account": account,
        "owner": owner_account(document),
        "task_id": document.get("task_id"),
        **({"error": error} if error else {}),
    }


def list_documents(store: ReceiptStore, limit: int = DEFAULT_LIMIT, family: str | None = None,
                   account: str | None = None, *, visible=None, pending=None) -> list[dict[str, Any]]:
    size = _normalize_limit(limit)
    try:
        documents = store.list(family=family) if family else store.list()
    except Exception as error:  # pragma: no cover - defensive
        raise ApiError("internal_error", "receipts could not be read") from error
    items = []
    deployment_index = None
    for item in documents:
        if visible is not None and not visible(item):
            continue
        if _deployment(item):
            if deployment_index is None:
                try:
                    deployment_index = store._read_index()
                except (OSError, ReceiptError):
                    deployment_index = []
            if not _confirmed_receipt(store, item, index=deployment_index):
                if pending and _pending_receipt(pending, item):
                    continue
                items.append({"receipt_id": item.get("receipt_id"), "command": DEPLOY_ASSETS,
                              "state": "unknown", "started_at": item.get("started_at"),
                              "error": {"code": "receipt_unconfirmed", "message": "Cannot confirm this deployment"}})
                continue
        items.append(store.view(item))
    if account is not None:
        items = [item for item in items if owner_account(item) == account]
    items.sort(
        # Delegated/native receipts may only carry the execution timestamp
        # (`started_at`); sorting solely by `created_at` would push them behind
        # the bounded page and hide them from their own logical owner.
        key=lambda item: (
            str(item.get("started_at") or item.get("created_at") or ""),
            int(item.get("seq") or 0),
        ),
        reverse=True,
    )
    return [summary(item) for item in items[:size]]


def live_document(task: dict[str, Any]) -> dict[str, Any]:
    """Project a durable command task as a receipt *while it is executing*.

    Remote work may take minutes. The submitter already owns the task record,
    so this read-only projection exists before any SSH answer arrives. Once the
    sealed receipt exists, callers replace the projection with that receipt;
    the immutable receipt ledger is never rewritten.
    """

    task_id = str(task.get("task_id") or "")
    state = str(task.get("state") or "queued")
    created = task.get("created_at")
    started = task.get("started_at") or created
    finished = task.get("finished_at")
    document = {
        "schema": "receipt/1",
        "receipt_id": live_receipt_id(task_id),
        "command": task.get("command"),
        "state": state,
        "created_at": created,
        "started_at": started,
        "finished_at": finished,
        "plan_id": None,
        "target": task.get("target") or "local",
        "duration_ms": task.get("duration_ms"),
        "executor": {
            "account": task.get("account"),
            "root_id": None,
            "build": None,
        },
        "error": task.get("error"),
        "task_id": task_id,
        "live": True,
        "steps": copy.deepcopy(task.get("steps") or []),
        "progress": copy.deepcopy(task.get("progress")) if task.get("progress") else None,
        # This is the submitter's task projection, never part of the sealed
        # receipt ledger.  It gives the live receipt its final result too.
        "result": copy.deepcopy(task.get("result")) if task.get("result") is not None else None,
    }
    operation_log = task_operation_log(task)
    if operation_log is not None:
        document["operation_log"] = operation_log
    return document


def task_operation_log(task: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return the initiator's cross-root operation log, when the task has one.

    A run-only remote command keeps its cross-root operation log as plain data
    on the local command task: the successful CLI envelope carries it in
    ``result`` and a failed preflight carries it in ``error.detail``. It is a
    read-only projection into the existing receipt/1 view, not a new sealed
    ledger entry and not remote inventory. The ordinary receipt ledger stays
    immutable and unchanged.
    """

    if not isinstance(task, dict):
        return None
    candidates: list[Any] = [task.get("operation_log")]
    result = task.get("result")
    if isinstance(result, dict):
        candidates.append(result.get("operation_log"))
    error = task.get("error")
    if isinstance(error, dict):
        candidates.append(error.get("operation_log"))
        detail = error.get("detail")
        if isinstance(detail, dict):
            candidates.append(detail.get("operation_log"))
    for candidate in candidates:
        if isinstance(candidate, dict):
            return copy.deepcopy(candidate)
    return None


def live_receipt_id(task_id: str) -> str:
    return "live:" + str(task_id)


def task_id_from_live_receipt(receipt_id: str) -> str | None:
    if not isinstance(receipt_id, str) or not receipt_id.startswith("live:"):
        return None
    task_id = receipt_id[5:]
    if not task_id.startswith("task1_") or not task_id[6:].isalnum() or len(task_id) != 22:
        return None
    if any(char not in "0123456789abcdef" for char in task_id[6:]):
        return None
    return task_id


def attach_task(document: dict[str, Any], task: dict[str, Any] | None) -> dict[str, Any]:
    """Join an immutable receipt to the submitter's live command task.

    The receipt chain stays sealed; the link is a read projection keyed by the
    task's durable ``receipt_id`` field. Steps are copied so callers cannot
    mutate a cached task document by accident. The remote root's reported
    ``progress`` (including its own step list) and ``progress_error`` are
    copied too, so a sealed transport receipt can show the remote overlay
    without rewriting the ledger or inventing steps.
    """

    if task and task.get("request_sha256") and (
            document.get("task_id") != task.get("task_id") or not _deployment(document)):
        raise ApiError("receipt_unconfirmed", "Receipt does not match the deployment", status=409)
    view = copy.deepcopy(document)
    error = _document_error(document)
    if error and not view.get("error"):
        view["error"] = copy.deepcopy(error)
    if task is not None:
        view["task_id"] = task.get("task_id")
        if not view.get("error") and task.get("error"):
            view["error"] = copy.deepcopy(task["error"])
        view["task"] = {
            "task_id": task.get("task_id"),
            "state": task.get("state"),
            "command": task.get("command"),
            "kind": task.get("kind"),
            "target": task.get("target"),
            "created_at": task.get("created_at"),
            "started_at": task.get("started_at"),
            "finished_at": task.get("finished_at"),
            "exit_code": task.get("exit_code"),
            "result": copy.deepcopy(task.get("result")) if task.get("result") is not None else None,
            "steps": copy.deepcopy(task.get("steps") or []),
            # Live projection only: these are the remote root's own reported
            # progress and failures.  ``progress["steps"]`` is the remote
            # step list, distinct from the local scheduler steps above.
            "progress": copy.deepcopy(task.get("progress")) if task.get("progress") else None,
            "progress_error": copy.deepcopy(task.get("progress_error")) if task.get("progress_error") else None,
        }
        operation_log = task_operation_log(task)
        if operation_log is not None:
            view["operation_log"] = operation_log
    return url_operations.public_metadata("receipt.show", view)


def _deployment(document):
    return (document.get("command") == DEPLOY_ASSETS
            and ("request_id" in document or ("task_id" in document and document.get("plan_sha256"))))


def _pending_receipt(pending, document):
    from operonsi import deployment_recovery

    try:
        task = pending.get(document.get("task_id"))
        return task is not None and deployment_recovery.matches(task, document)
    except (KeyError, TypeError, ValueError):
        return False


def _confirmed_receipt(store, document, *, index=None):
    from operonsi import command_tasks, deployment_recovery

    task = command_tasks.read(store.data_root, document.get("task_id"))
    return deployment_recovery.confirmed(store, document, task, index=index)


def get_document(store: ReceiptStore, receipt_id: str, *, visible=None) -> dict[str, Any]:
    try:
        document = store.get(receipt_id)
    except Exception as error:
        code = str(getattr(error, "code", "")) or "receipt_unknown"
        raise ApiError(code if code != "internal" else "receipt_unknown", str(error), status=404) from error
    if document is None or (visible is not None and not visible(document)):
        raise ApiError("receipt_unknown", "receipt not found", status=404)
    if _deployment(document):
        if document.get("receipt_id") != receipt_id or not _confirmed_receipt(store, document):
            raise ApiError("receipt_unconfirmed", "Cannot confirm this deployment receipt", status=409)
    return store.view(document)


def console_document(store: ReceiptStore, document: dict[str, Any], root: Path) -> dict[str, Any]:
    """Return the stored console tail for one receipt, or 404 when absent."""
    console = document.get("console") or {}
    path = console.get("path") if isinstance(console, dict) else None
    if not path:
        detail = document.get("detail")
        path = detail.get("console_path") if isinstance(detail, dict) else None
    if not path:
        raise ApiError("receipt_unknown", "receipt has no console output", status=404)
    target = Path(str(path))
    if not target.is_absolute():
        target = root / target
    try:
        relative = target.relative_to(store.data_root)
        with history_files.directory(store.data_root, *relative.parts[:-1]) as (folder, fd):
            raw = history_files.read_bytes(folder, fd, relative.name)
        expected = document.get("console_sha256")
        if expected and hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError
    except (OSError, ValueError) as error:
        raise ApiError("receipt_unknown", "console output is not available", status=404) from error
    truncated = bool(console.get("truncated"))
    body = raw
    if truncated:
        tail = int(console.get("bytes") or 0) or 1
        body = raw[-tail:]
    text = body.decode("utf-8", "replace")
    return {
        "schema": "console/1",
        "text": text,
        "truncated": truncated,
        "bytes": len(raw),
    }

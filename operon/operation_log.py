"""Append-only operation logs for cross-root capsule runs.

An operation log starts at the initiating root during preflight, before any
remote RPC is attempted.  The same document travels with the request and the
target may only append to it under the same receipt and delegation identity.
It is intentionally separate from ``receipt/1`` (the local sealed receipt
ledger): a log is a transportable, append-only narrative of checks and
execution, not a plan or an inventory snapshot.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

SCHEMA = "operation-log/1"
VERSION = 1
DIRECTORY = "operation-logs"
RECEIPT_ID_PREFIX = "rcp1_"
RECEIPT_ID_HEX = 32
ZERO_SHA256 = "0" * 64

_RECEIPT_ID = re.compile(r"^rcp1_[0-9a-f]{32}$")
_HEADER_FIELDS = (
    "schema",
    "version",
    "receipt_id",
    "delegation_id",
    "command",
    "capsule_id",
    "origin_root_id",
    "origin_account",
    "created_at",
)
_EVENT_FIELDS = (
    "seq",
    "at",
    "root_id",
    "account",
    "kind",
    "detail",
    "prev_sha256",
    "sha256",
)
_LOCK = threading.RLock()


class OperationLogError(ValueError):
    """A malformed, tampered, or non-extending operation log."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _invalid(message: str) -> OperationLogError:
    return OperationLogError("operation_log_invalid", message)


def _utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _canonical_bytes(payload: Any) -> bytes:
    try:
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, OverflowError) as error:
        raise _invalid("operation log must be canonical JSON-safe data") from error


def new_receipt_id() -> str:
    """Return a fresh operation-log identifier in the receipt/1 id form."""

    return RECEIPT_ID_PREFIX + uuid.uuid4().hex


def _header(document: Mapping[str, Any]) -> dict[str, Any]:
    return {key: document[key] for key in _HEADER_FIELDS}


def _event_digest(document: Mapping[str, Any], event: Mapping[str, Any]) -> str:
    unsigned = {key: event[key] for key in _EVENT_FIELDS if key != "sha256"}
    return hashlib.sha256(
        _canonical_bytes({"header": _header(document), "event": unsigned})
    ).hexdigest()


def new_log(
    *,
    delegation_id: str,
    command: str = "run.start",
    capsule_id: str = "",
    origin_root_id: str = "",
    origin_account: str = "",
    receipt_id: str | None = None,
    at: str | None = None,
) -> dict[str, Any]:
    """Create a validated, empty operation log (nothing is persisted yet)."""

    document = {
        "schema": SCHEMA,
        "version": VERSION,
        "receipt_id": receipt_id or new_receipt_id(),
        "delegation_id": delegation_id,
        "command": command,
        "capsule_id": capsule_id,
        "origin_root_id": origin_root_id,
        "origin_account": origin_account,
        "created_at": at or _utc_now(),
        "events": [],
    }
    validate(document)
    return document


def validate(document: Any) -> dict[str, Any]:
    """Validate the complete hash chain and return *document* unchanged."""

    if not isinstance(document, dict):
        raise _invalid("operation log must be a JSON object")
    if set(document) != set(_HEADER_FIELDS) | {"events"}:
        raise _invalid("operation log has missing or unexpected top-level keys")
    if document.get("schema") != SCHEMA:
        raise _invalid("unsupported operation log schema")
    if type(document.get("version")) is not int or document["version"] != VERSION:
        raise _invalid("unsupported operation log version")
    if not isinstance(document.get("receipt_id"), str) or not _RECEIPT_ID.fullmatch(
        document["receipt_id"]
    ):
        raise _invalid("operation log has an invalid receipt_id")
    for field in (
        "delegation_id",
        "command",
        "capsule_id",
        "origin_root_id",
        "origin_account",
        "created_at",
    ):
        if not isinstance(document.get(field), str):
            raise _invalid(f"operation log {field} must be a string")
    if not document["delegation_id"] or not document["command"] or not document["created_at"]:
        raise _invalid("operation log requires a delegation, command and created_at")
    events = document.get("events")
    if not isinstance(events, list):
        raise _invalid("operation log events must be a list")

    previous = ZERO_SHA256
    for index, event in enumerate(events):
        if not isinstance(event, dict) or set(event) != set(_EVENT_FIELDS):
            raise _invalid(f"operation log event {index + 1} has missing or unexpected keys")
        if type(event.get("seq")) is not int or event["seq"] != index + 1:
            raise _invalid(f"operation log event {index + 1} has a non-sequential seq")
        for field in ("at", "root_id", "account", "kind", "prev_sha256", "sha256"):
            if not isinstance(event.get(field), str):
                raise _invalid(f"operation log event {index + 1} has a non-string {field}")
        if not event["at"] or not event["kind"]:
            raise _invalid(f"operation log event {index + 1} requires at and kind")
        if not isinstance(event.get("detail"), dict):
            raise _invalid(f"operation log event {index + 1} detail must be an object")
        if event["prev_sha256"] != previous:
            raise _invalid(f"operation log event {index + 1} breaks the hash chain")
        digest = _event_digest(document, event)
        if event["sha256"] != digest:
            raise _invalid(f"operation log event {index + 1} has an invalid sha256")
        previous = digest
    return document


def append(
    document: Mapping[str, Any],
    *,
    root_id: str,
    account: str,
    kind: str,
    detail: Mapping[str, Any] | None = None,
    at: str | None = None,
) -> dict[str, Any]:
    """Return a new log with one hash-chained event appended (pure)."""

    validate(document)
    if not all(isinstance(value, str) for value in (root_id, account, kind)):
        raise _invalid("operation log event root_id, account and kind must be strings")
    if not kind:
        raise _invalid("operation log event requires a kind")
    event_detail = dict(detail or {})
    if not isinstance(event_detail, dict):
        raise _invalid("operation log event detail must be an object")
    events = document["events"]
    event = {
        "seq": len(events) + 1,
        "at": at or _utc_now(),
        "root_id": root_id,
        "account": account,
        "kind": kind,
        "detail": event_detail,
        "prev_sha256": events[-1]["sha256"] if events else ZERO_SHA256,
    }
    event["sha256"] = _event_digest(document, event)
    updated = copy.deepcopy(dict(document))
    updated["events"].append(event)
    validate(updated)
    return updated


def require_extension(
    previous: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    strict: bool = True,
) -> dict[str, Any]:
    """Assert *candidate* keeps the same identity and only extends *previous*.

    ``strict`` requires at least one new event.  Comparison is by exact value
    (including the full prior hash chain), so reordering, rewriting, truncating
    or replacing an earlier event is rejected.
    """

    validate(previous)
    validate(candidate)
    if previous["receipt_id"] != candidate["receipt_id"]:
        raise OperationLogError(
            "operation_log_identity_mismatch", "operation log receipt_id changed"
        )
    if previous["delegation_id"] != candidate["delegation_id"]:
        raise OperationLogError(
            "operation_log_identity_mismatch", "operation log delegation_id changed"
        )
    for field in _HEADER_FIELDS:
        if previous[field] != candidate[field]:
            raise OperationLogError(
                "operation_log_metadata_mismatch", f"operation log header changed: {field}"
            )
    old_events = previous["events"]
    new_events = candidate["events"]
    if len(new_events) < len(old_events) or (strict and len(new_events) == len(old_events)):
        raise OperationLogError(
            "operation_log_not_extension", "operation log must strictly extend its predecessor"
        )
    for index, old_event in enumerate(old_events):
        if new_events[index] != old_event:
            raise OperationLogError(
                "operation_log_not_extension",
                f"operation log rewrote prior event {index + 1}",
            )
    return candidate


def merge(previous: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    """Strictly verify an extended log and return it."""

    return require_extension(previous, candidate, strict=True)


def path(data: str | Path, receipt_id: str) -> Path:
    """Return the storage path for *receipt_id* (validates the identifier)."""

    if not isinstance(receipt_id, str) or not _RECEIPT_ID.fullmatch(receipt_id):
        raise OperationLogError("operation_log_invalid", "invalid operation log receipt_id")
    return Path(data) / DIRECTORY / f"{receipt_id}.json"


def _read_file(target: Path) -> dict[str, Any]:
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _invalid(f"cannot read operation log {target.name}: {error}") from error
    return validate(document)


def _atomic_write(target: Path, document: Mapping[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    handle, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def load(data: str | Path, receipt_id: str) -> dict[str, Any] | None:
    """Load and validate one operation log, or return None when absent."""

    target = path(data, receipt_id)
    if not target.is_file():
        return None
    return _read_file(target)


def save_new(data: str | Path, document: Mapping[str, Any]) -> dict[str, Any]:
    """Persist a brand-new log; never replace an existing identity."""

    validate(document)
    target = path(data, document["receipt_id"])
    with _LOCK:
        if target.exists():
            raise OperationLogError(
                "operation_log_exists", f"operation log already exists: {document['receipt_id']}"
            )
        _atomic_write(target, document)
    return copy.deepcopy(dict(document))


def create_log(data: str | Path, **fields: Any) -> dict[str, Any]:
    """Create and persist a new operation log."""

    return save_new(data, new_log(**fields))


def append_event(
    data: str | Path,
    receipt_id: str,
    *,
    root_id: str,
    account: str,
    kind: str,
    detail: Mapping[str, Any] | None = None,
    at: str | None = None,
) -> dict[str, Any]:
    """Atomically append an event to a persisted log and return the new log."""

    with _LOCK:
        current = load(data, receipt_id)
        if current is None:
            raise OperationLogError(
                "operation_log_not_found", f"operation log not found: {receipt_id}"
            )
        updated = append(
            current,
            root_id=root_id,
            account=account,
            kind=kind,
            detail=detail,
            at=at,
        )
        _atomic_write(path(data, receipt_id), updated)
        return updated


def accept_extension(
    data: str | Path,
    candidate: Mapping[str, Any],
    *,
    receipt_id: str | None = None,
    delegation_id: str | None = None,
    strict: bool = True,
) -> dict[str, Any]:
    """Validate and store a received log.

    A first sighting is stored as-is; otherwise it must be a strict extension
    of the log already on disk for that same receipt_id/delegation_id.
    """

    validate(candidate)
    if receipt_id is not None and candidate["receipt_id"] != receipt_id:
        raise OperationLogError(
            "operation_log_identity_mismatch", "operation log receipt_id does not match the request"
        )
    if delegation_id is not None and candidate["delegation_id"] != delegation_id:
        raise OperationLogError(
            "operation_log_identity_mismatch",
            "operation log delegation_id does not match the request",
        )
    with _LOCK:
        previous = load(data, candidate["receipt_id"])
        if previous is None:
            return save_new(data, candidate)
        require_extension(previous, candidate, strict=strict)
        _atomic_write(path(data, candidate["receipt_id"]), candidate)
        return copy.deepcopy(dict(candidate))


# Readable alias for callers that describe the operation as accepting a log.
accept_log = accept_extension

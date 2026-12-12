"""Read-only receipt projections for the v0 HTTP API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from operon.receipts import ReceiptStore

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


def summary(document: dict[str, Any]) -> dict[str, Any]:
    """The list row the UI needs; never the full console body."""
    created = document.get("created_at")
    return {
        "receipt_id": document.get("receipt_id"),
        "command": document.get("command"),
        "state": document.get("state"),
        "started_at": created,
        "finished_at": document.get("finished_at") or created,
        "seq": document.get("seq"),
        "plan_id": document.get("plan_id"),
        "target": document.get("target"),
        "duration_ms": document.get("duration_ms"),
        **({"error": document["error"]} if document.get("error") else {}),
    }


def list_documents(store: ReceiptStore, limit: int = DEFAULT_LIMIT, family: str | None = None) -> list[dict[str, Any]]:
    size = _normalize_limit(limit)
    try:
        documents = store.list(family=family) if family else store.list()
    except Exception as error:  # pragma: no cover - defensive
        raise ApiError("internal_error", "receipts could not be read") from error
    items = [store.view(item) for item in documents]
    items.sort(
        key=lambda item: (str(item.get("created_at") or ""), int(item.get("seq") or 0)),
        reverse=True,
    )
    return [summary(item) for item in items[:size]]


def get_document(store: ReceiptStore, receipt_id: str) -> dict[str, Any]:
    try:
        document = store.get(receipt_id)
    except Exception as error:
        code = str(getattr(error, "code", "")) or "receipt_unknown"
        raise ApiError(code if code != "internal" else "receipt_unknown", str(error), status=404) from error
    return store.view(document)


def console_document(store: ReceiptStore, document: dict[str, Any], root: Path) -> dict[str, Any]:
    """Return the stored console tail for one receipt, or 404 when absent."""
    console = document.get("console") or {}
    path = console.get("path") if isinstance(console, dict) else None
    if not path:
        raise ApiError("receipt_unknown", "receipt has no console output", status=404)
    target = Path(str(path))
    if not target.is_absolute():
        target = (root / target).resolve()
    try:
        raw = target.read_bytes()
    except OSError as error:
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

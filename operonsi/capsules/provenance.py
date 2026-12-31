"""Neutral delegated-execution linkage for native records on each root.

Every root keeps its own first-class capsule/run/receipt/result record.  A
delegation sidecar links those records by a shared correlation id and records
the logical owner (initiator) and the executor root/account, without changing
an immutable capsule document or its content address.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = "delegation/1"
_ITEM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,190}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_kind(kind: str) -> str:
    if kind not in {"capsule", "run", "receipt", "result"}:
        raise ValueError("unsupported delegation kind: %r" % (kind,))
    return kind


def delegation_dir(data: str | Path, kind: str = "capsule") -> Path:
    return Path(data) / "delegations" / _clean_kind(kind)


def delegation_path(data: str | Path, kind: str, item_id: str) -> Path:
    item_id = str(item_id or "")
    if not _ITEM.match(item_id):
        raise ValueError("invalid delegation item id")
    return delegation_dir(data, kind) / (item_id + ".json")


def record_delegation(
    data: str | Path,
    kind: str,
    item_id: str,
    *,
    delegation_id: str,
    initiator: str,
    initiator_root_id: str | None,
    executor: str,
    executor_root_id: str | None,
    revision: Any = None,
    receipt: str | None = None,
    source_id: str | None = None,
) -> dict[str, Any]:
    """Link a native local record to a delegated execution."""
    if not isinstance(delegation_id, str) or not delegation_id.strip():
        raise ValueError("a delegation id is required")
    if not isinstance(initiator, str) or not initiator.strip():
        raise ValueError("an initiating account is required")
    if not isinstance(executor, str) or not executor.strip():
        raise ValueError("an executor account is required")
    item_id = str(item_id or "")
    path = delegation_path(data, kind, item_id)
    relation = {
        "delegation_id": delegation_id,
        "correlation_id": delegation_id,
        "source_root_id": initiator_root_id,
        "source_owner": initiator,
        "source_id": source_id or item_id,
        "revision": revision,
        "receipt": receipt,
        "recorded_at": _now(),
        "delegated_from": {"root_id": initiator_root_id, "account": initiator},
        "initiator": {"root_id": initiator_root_id, "account": initiator},
        "executor": {"root_id": executor_root_id, "account": executor},
    }
    document = {
        "schema": SCHEMA,
        "kind": kind,
        "item_id": item_id,
        "delegation": relation,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.write("\n")
        os.replace(temp, path)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass
    return relation


def load_delegation(data: str | Path, kind: str, item_id: str) -> dict[str, Any]:
    try:
        path = delegation_path(data, kind, item_id)
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(document, dict) or document.get("schema") != SCHEMA:
        return {}
    relation = document.get("delegation")
    return dict(relation) if isinstance(relation, dict) else {}

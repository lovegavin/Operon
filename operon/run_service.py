"""Read historical root records only. Current runs follow docs/protocol/capsule-run.md."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping

from . import history_files
from .accounts import USERNAME_PATTERN
from .analysis import AnalysisError, _parse


RUN_SCHEMA = "run/1"
JOURNAL_SCHEMA = "journal/1"
RUN_ID_PREFIX = "run1_"
RUN_ID_PATTERN = re.compile(r"run1_[0-9a-f]{32}")
_JOURNAL_STATES = {"start": "running", "finish": "succeeded", "fail": "failed", "cancel": "cancelled"}


class RunError(Exception):
    """A history read failed."""

    def __init__(self, code: str, message: str, *, detail: Mapping[str, Any] | None = None, exit_code: int = 4):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = dict(detail or {})
        self.exit_code = exit_code

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.detail:
            result["detail"] = dict(self.detail)
        return result


def _missing() -> RunError:
    # No disclosure of paths, parser context, or the presence of another account's records.
    return RunError("run_not_found", "No such run history")


def validate_run_id(value: Any) -> str:
    if not isinstance(value, str) or not RUN_ID_PATTERN.fullmatch(value):
        raise _missing()
    return value


def run_dir(data: str | Path, run_id: str) -> Path:
    return Path(data) / "runs" / validate_run_id(run_id)


def _text(data, *parts):
    try:
        with history_files.directory(data, *parts[:-1]) as (folder, parent):
            return history_files.read_text(folder, parent, parts[-1])
    except (OSError, ValueError, OverflowError):
        raise _missing() from None


def _object(text):
    try:
        return _parse(text, history_files.MAX_BYTES, "invalid_history")
    except AnalysisError:
        raise _missing() from None


def status(data: str | Path, run_id: str) -> dict[str, Any]:
    """Read one record. External surfaces must use read_history for account visibility."""
    record = _object(_text(data, "runs", validate_run_id(run_id), "run.json"))
    steps = record.get("steps", [])
    if (record.get("run_id") != run_id or record.get("schema", RUN_SCHEMA) != RUN_SCHEMA
            or record.get("status") not in _JOURNAL_STATES.values() or not isinstance(steps, list)
            or any(not isinstance(step, dict) for step in steps)
            or ("console" in record and record["console"] != f"runs/{run_id}/console.log")):
        raise _missing()
    # Interrupted old writes could include a complete capsule or executor internals.
    fields = {
        "schema", "run_id", "status", "capsule_id", "asset_plan", "target", "steps", "console",
        "error", "created_at", "updated_at", "started_at", "finished_at", "compute_node",
        "compute_node_selection", "compute_node_score", "receipt_id", "delegation", "delegation_id",
        "correlation_id", "executor", "actor", "owner", "requester", "initiator", "root_id",
        "source_owner", "delegated_from", "source_root_id", "initiator_root_id", "requester_root_id",
        "actor_root_id", "owner_root_id",
    }
    return {k: v for k, v in record.items() if k in fields}


def _known(account, role):
    return (isinstance(account, str) and USERNAME_PATTERN.fullmatch(account)
            and account.lower() != "unknown" and role in ("agent", "user", "admin", "owner"))


def _owned(record, account, root_id):
    # Older local records contain only an actor. Delegated records identify
    # the requester, never the executor, as the owner. All assertions must agree.
    relation = record.get("delegation", {})
    if not isinstance(relation, dict):
        return False
    names, roots = [], []
    for source in (record, relation):
        for key in ("actor", "owner", "requester", "initiator", "delegated_from", "source_owner"):
            if key not in source:
                continue
            ref = source[key]
            if isinstance(ref, dict):
                if "root_id" not in ref or ("account" not in ref and "username" not in ref):
                    return False
                names.extend(ref[k] for k in ("account", "username") if k in ref)
                roots.append(ref["root_id"])
            else:
                names.append(ref)
        for key in ("root_id", "source_root_id", "initiator_root_id", "requester_root_id", "actor_root_id", "owner_root_id"):
            if key in source:
                roots.append(source[key])
    if not names or any(name != account for name in names):
        return False
    if roots:
        return (isinstance(root_id, str) and bool(root_id.strip()) and root_id.lower() != "unknown"
                and all(root == root_id for root in roots))
    return not any(key in record for key in (
        "delegation", "delegation_id", "requester", "initiator", "executor", "delegated_from", "source_owner",
    ))


def read_history(data: str | Path, run_id: str, *, account: str, role: str, root_id: str) -> dict[str, Any]:
    """Use the caller's authenticated identity, without resolving or loading a capsule."""
    if not _known(account, role):
        raise _missing()
    record = status(data, run_id)
    if role not in ("owner", "admin") and not _owned(record, account, root_id):
        raise _missing()
    return record


def journal_events(data: str | Path, run_id: str) -> list[dict[str, Any]]:
    """Read an already authorized journal. Reject the whole file on a malformed event."""
    text = _text(data, "journal", validate_run_id(run_id) + ".jsonl")
    events = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        event = _object(line)
        if (event.get("schema", JOURNAL_SCHEMA) != JOURNAL_SCHEMA or event.get("run_id", run_id) != run_id
                or not isinstance(event.get("event"), str) or event["event"] not in _JOURNAL_STATES
                or type(event.get("step")) is not int or event["step"] < -1
                or event.get("state") != _JOURNAL_STATES[event["event"]]
                or not isinstance(event.get("detail", {}), dict)):
            raise _missing()
        events.append({k: v for k, v in event.items() if k in (
            "schema", "run_id", "at", "event", "step", "state", "detail",
        )})
    if not events:
        raise _missing()
    return events


def list_runs(data: str | Path, *, account="", role="", root_id="") -> list[dict[str, Any]]:
    if not _known(account, role):
        return []
    try:
        with history_files.directory(data, "runs") as (folder, fd):
            names = history_files.names(folder, fd)
    except (OSError, ValueError):
        return []
    rows = []
    for name in names:
        try:
            rows.append(read_history(data, name, account=account, role=role, root_id=root_id))
        except RunError:
            continue
    return rows

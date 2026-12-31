"""Durable task records for Studio's background command submissions.

A record is a tiny JSON document in ``<data>/command-tasks``.  The web
application creates one *before* dispatching a long command to a worker
thread, and updates it when the command finishes.  Remote-root handlers keep
the same records on their own root so the submitting root can poll real
progress without parsing transcripts.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = "command-task/1"
DIRECTORY = "command-tasks"
_ID = re.compile(r"^task1_[0-9a-f]{16}$")
_LOCK = threading.RLock()
TERMINAL = frozenset({"succeeded", "failed", "cancelled", "interrupted"})
PUBLIC_FIELDS = (
    "task_id",
    "command",
    "kind",
    "target",
    "account",
    "state",
    "created_at",
    "started_at",
    "finished_at",
    "exit_code",
    "receipt_id",
    "error",
    "steps",
)


_current_task = ContextVar("operonsi_command_task_id", default=None)
_current_deployment = ContextVar("operonsi_deployment", default=None)


@contextmanager
def task_scope(task_id: str, *, deployment=None):
    """Keep the task's console and progress callbacks local to its worker."""
    marker = _current_task.set(task_id)
    approved = _current_deployment.set(deployment)
    try:
        yield
    finally:
        _current_deployment.reset(approved)
        _current_task.reset(marker)


def current_deployment():
    return _current_deployment.get()


def current_task_id() -> str:
    task_id = _current_task.get()
    return os.environ.get("OPERONSI_COMMAND_TASK_ID", "").strip() if task_id is None else task_id


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _now_precise() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _directory(data: str | Path) -> Path:
    return Path(data) / DIRECTORY


def _file(data: str | Path, task_id: str) -> Path:
    if not isinstance(task_id, str) or not _ID.fullmatch(task_id):
        raise ValueError("invalid task id")
    return _directory(data) / (task_id + ".json")


@contextmanager
def _access(path: Path):
    # Windows readers in a different gateway process can block replacement.
    # Identify the parent rather than the record, which changes on each write.
    with _LOCK:
        if os.name != "nt":
            yield
            return
        from .windows_mutex import try_mutex

        parent = path.parent.stat()
        name = f"Global\\OperonSITask-{parent.st_dev:x}-{parent.st_ino:x}-{path.stem}"
        with try_mutex(name, timeout_ms=5000) as acquired:
            if not acquired:
                raise TimeoutError("Task record is busy")
            yield


def _atomic_write(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _access(path):
        _publish(path, document)


def _publish(path: Path, document: dict[str, Any]) -> None:
    if "request_sha256" in document:
        # Persist the claim before dispatch.
        from .engine.fs import atomic_json

        atomic_json(path, document)
        return
    handle, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=False, indent=2, default=str)
            stream.write("\n")
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _new_task(task_id, command, kind, target, account, correlation, account_created_at):
    document = {
        "schema": SCHEMA,
        "task_id": task_id,
        "command": str(command),
        "kind": str(kind),
        "target": str(target or "local"),
        "account": str(account or ""),
        "correlation": str(correlation or ""),
        "state": "queued",
        "created_at": now(),
        "started_at": None,
        "finished_at": None,
        "exit_code": None,
        "receipt_id": None,
        "error": None,
        "result": None,
        "console": None,
        "steps": [],
    }
    if account_created_at:
        document["account_created_at"] = account_created_at
    return document


def create(
    data: str | Path,
    *,
    command: str,
    kind: str,
    target: str = "local",
    account: str = "",
    correlation: str = "",
    account_created_at: str | None = None,
) -> dict[str, Any]:
    """Create a queued record and return it."""

    with _LOCK:
        document = _new_task("task1_" + uuid.uuid4().hex[:16], command, kind, target, account,
                             correlation, account_created_at)
        _atomic_write(_file(data, document["task_id"]), document)
        return document


class DeploymentConflict(Exception):
    """A submitted request cannot be safely matched to one durable task."""


def _fingerprint(*values) -> str:
    encoded = json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _material_hash(material, fetched_dir):
    # Keep the original path digest for deployments without a download directory.
    return _fingerprint(material) if fetched_dir is None else _fingerprint(material, fetched_dir)


def valid_plan_ref(value, *, historical=False) -> bool:
    return (isinstance(value, dict) and set(value) == {"plan_id", "content_sha256"}
            and isinstance(value["plan_id"], str)
            and (re.fullmatch(r"[0-9a-f]{64}", value["plan_id"]) is not None
                 or historical and re.fullmatch(r"asp1_[0-9a-f]{32}", value["plan_id"]) is not None)
            and isinstance(value["content_sha256"], str)
            and re.fullmatch(r"[0-9a-f]{64}", value["content_sha256"]) is not None)


@dataclass(frozen=True)
class DeploymentRequest:
    account: str
    account_created_at: str
    request_id: str

    def __post_init__(self):
        if (not self.account or not self.account_created_at or not isinstance(self.request_id, str)
                or not re.fullmatch(r"[0-9a-f]{32}", self.request_id)):
            raise ValueError("Invalid deployment request")

    @property
    def task_id(self) -> str:
        from .accounts import DEPLOY_ASSETS

        return "task1_" + _fingerprint(DEPLOY_ASSETS, self.account, self.account_created_at, self.request_id)[:16]

    def lookup(self, data) -> dict | None:
        from .accounts import DEPLOY_ASSETS

        # The short task id locates a candidate. Check the entire identity
        # even for an administrator who can also view other accounts' tasks.
        path = _file(data, self.task_id)
        try:
            record = _load(path, deployment=True)
        except FileNotFoundError:
            # A missing task after acceptance cannot release the original id.
            for ext in (".worker", ".claimed"):
                try:
                    path.with_suffix(ext).lstat()
                except FileNotFoundError:
                    continue
                raise DeploymentConflict
            return None
        if (not record or record.get("task_id") != self.task_id or record.get("command") != DEPLOY_ASSETS
                or record.get("kind") != "asset-plan" or record.get("target") != "local"
                or record.get("account") != self.account or record.get("account_created_at") != self.account_created_at
                or record.get("correlation") != self.request_id or not valid_plan_ref(record.get("plan_ref"), historical=True)
                or record.get("state") not in ("queued", "running", *TERMINAL)
                or not isinstance(record.get("material_path_sha256"), str)
                or record.get("request_sha256") != _fingerprint(
                    self.task_id, self.request_id, record["plan_ref"], record["material_path_sha256"])):
            raise DeploymentConflict
        return record

    def signature(self, material: str, plan_ref: dict, *, fetched_dir=None) -> str:
        return _fingerprint(self.task_id, self.request_id, plan_ref, _material_hash(material, fetched_dir))

    def submit(self, data, material: str, plan_ref: dict, worker, *, fetched_dir=None) -> tuple[dict, bool]:
        """Claim a request before dispatch. The same request never starts a second worker."""
        from .accounts import DEPLOY_ASSETS
        from .deployment_recovery import hold_worker
        from .engine.fs import FileLock

        if not valid_plan_ref(plan_ref):
            raise ValueError("Invalid plan reference")
        material_hash = _material_hash(material, fetched_dir)
        signature = self.signature(material, plan_ref, fetched_dir=fetched_dir)
        with FileLock(_directory(data) / ".submit.lock", timeout=5), _LOCK:
            previous = self.lookup(data)
            if previous is not None:
                if previous["request_sha256"] != signature:
                    raise DeploymentConflict
                return previous, False
            document = _new_task(self.task_id, DEPLOY_ASSETS, "asset-plan", "local", self.account,
                                 self.request_id, self.account_created_at)
            identity = worker.enter_context(hold_worker(data, self.task_id, create=True))
            if not identity:
                raise DeploymentConflict
            document.update(plan_ref=dict(plan_ref), material_path_sha256=material_hash,
                            request_sha256=signature, worker_file=identity)
            _atomic_write(_file(data, self.task_id), document)
            return document, True


def _load(path: Path, *, deployment=False) -> dict[str, Any] | None:
    try:
        with _access(path):
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or (deployment and info.st_nlink != 1)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return None
            content = path.read_text(encoding="utf-8")
        document = json.loads(content)
    except (ValueError, RecursionError):
        return None
    if (not isinstance(document, dict) or document.get("schema") != SCHEMA
            or document.get("task_id") != path.stem):
        return None
    return document


def read(data: str | Path, task_id: str, *, strict_io=False) -> dict[str, Any] | None:
    try:
        return _load(_file(data, task_id))
    except (FileNotFoundError, ValueError):
        return None
    except OSError:
        if strict_io:
            raise
        return None


def update(data: str | Path, task_id: str, **fields: Any) -> dict[str, Any] | None:
    """Merge fields into one record atomically; return the updated record."""

    with _LOCK:
        document = read(data, task_id)
        if document is None:
            return None
        if "state" in fields and fields["state"] == "running" and not document.get("started_at"):
            document["started_at"] = now()
        document.update(fields)
        if document.get("state") in TERMINAL and not document.get("finished_at"):
            document["finished_at"] = now()
        _atomic_write(_file(data, task_id), document)
        return document


def append_console(
    data: str | Path, task_id: str, channel: str, text: str
) -> dict[str, Any] | None:
    """Append a live stdout/stderr chunk to a running task's durable console.

    The HTTP bridge calls this on every write while a command is executing.
    Receipt details can therefore show the real log *before* the command exits.
    Finalisation replaces it with the authoritative outcome console.
    """

    if channel not in ("stdout", "stderr") or not isinstance(text, str) or not text:
        return None
    with _LOCK:
        document = read(data, task_id)
        if document is None:
            return None
        console = document.get("console")
        if not isinstance(console, dict):
            console = {"stdout": "", "stderr": ""}
        current = str(console.get(channel) or "")
        # Keep the on-disk live tail bounded; the complete outcome is still
        # written by update() after execution and remains available normally.
        console[channel] = (current + text)[-131072:]
        document["console"] = console
        _atomic_write(_file(data, task_id), document)
        return document



def add_step(
    data: str | Path,
    task_id: str,
    *,
    key: str,
    label: str,
    status: str = "running",
    detail: str = "",
) -> dict[str, Any] | None:
    """Append one real execution step to the task's durable timeline.

    Steps are appended by the worker as work happens; they are never seeded as
    a decorative checklist. The stable index is assigned while holding the
    record lock so concurrent pollers never observe duplicate positions.
    """

    if status not in ("running", "succeeded", "failed"):
        raise ValueError("invalid step status")
    with _LOCK:
        document = read(data, task_id)
        if document is None:
            return None
        steps = document.setdefault("steps", [])
        if not isinstance(steps, list):
            steps = []
            document["steps"] = steps
        stamp = _now_precise()
        step: dict[str, Any] = {
            "index": len(steps) + 1,
            "key": str(key),
            "label": str(label),
            "status": status,
            "started_at": stamp,
            "finished_at": None if status == "running" else stamp,
            "duration_ms": None if status == "running" else 0,
            "detail": str(detail or ""),
        }
        steps.append(step)
        _atomic_write(_file(data, task_id), document)
        return step


def finish_step(
    data: str | Path,
    task_id: str,
    index: int,
    *,
    status: str = "succeeded",
    detail: str | None = None,
) -> dict[str, Any] | None:
    """Close a real running step with its actual completion time."""

    if status not in ("succeeded", "failed"):
        raise ValueError("a running step may only finish as succeeded or failed")
    with _LOCK:
        document = read(data, task_id)
        if document is None:
            return None
        steps = document.get("steps")
        if not isinstance(steps, list) or not (1 <= int(index) <= len(steps)):
            return None
        step = steps[int(index) - 1]
        if step.get("status") != "running":
            return step
        stamp = _now_precise()
        step["status"] = status
        step["finished_at"] = stamp
        try:
            started = datetime.fromisoformat(str(step.get("started_at") or ""))
            finished = datetime.fromisoformat(stamp)
            step["duration_ms"] = max(0, int((finished - started).total_seconds() * 1000))
        except ValueError:
            step["duration_ms"] = 0
        if detail is not None:
            step["detail"] = str(detail)
        _atomic_write(_file(data, task_id), document)
        return step


def progress_step(
    data: str | Path,
    task_id: str,
    *,
    key: str,
    label: str,
    status: str = "running",
    detail: str = "",
) -> dict[str, Any] | None:
    """Record one idempotent observation from a real executor."""

    with _LOCK:
        document = read(data, task_id)
        if document is None:
            return None
        existing = next(
            (step for step in reversed(document.get("steps", []))
             if step.get("key") == key and step.get("status") == "running"),
            None,
        )
        if status == "running":
            if existing is not None:
                return existing
            return add_step(data, task_id, key=key, label=label, detail=detail)
        if status not in ("succeeded", "installed", "skipped", "failed", "cancelled", "canceled"):
            raise ValueError("invalid terminal progress status")
        terminal = "failed" if status in ("failed", "cancelled", "canceled") else "succeeded"
        if existing is not None:
            return finish_step(data, task_id, int(existing["index"]),
                               status=terminal, detail=detail)
        return add_step(data, task_id, key=key, label=label, status=terminal, detail=detail)


def progress_event(data: str | Path, task_id: str, event: Any) -> dict[str, Any] | None:
    """Translate an executor observation into a timeline step.

    Only the install, build and run services call this, and only after reaching
    the boundary they report.  Reporting is an observer and never changes the
    outcome of the operation.
    """

    if not isinstance(event, dict) or not task_id:
        return None
    try:
        phase = str(event.get("phase") or "")
        status = str(event.get("status") or ("succeeded" if phase.endswith("done") else "running"))
        detail = str(event.get("detail") or "")
        if phase == "entry_start":
            entry_id = str(event.get("id") or "asset")
            return progress_step(
                data, task_id, key="asset:" + entry_id,
                label="准备资产 " + entry_id,
                detail="第 %s/%s 项 · %s" % (
                    event.get("index") or "?", event.get("total") or "?",
                    event.get("version") or ""),
            )
        if phase == "entry_done":
            entry_id = str(event.get("id") or "asset")
            return progress_step(
                data, task_id, key="asset:" + entry_id,
                label="资产 " + entry_id, status=status,
                detail="%s · %s" % (detail or status, entry_id),
            )
        if phase == "run_step_start":
            index = int(event.get("index") or 0)
            return progress_step(
                data, task_id, key="run:%d" % index,
                label="执行步骤 %d/%d · %s" % (
                    index, int(event.get("total") or 0), event.get("label") or "算子"),
                detail=str(event.get("detail") or ""),
            )
        if phase == "run_step_done":
            index = int(event.get("index") or 0)
            return progress_step(
                data, task_id, key="run:%d" % index,
                label="步骤 %d" % index, status=status, detail=detail,
            )
        if phase == "run_start":
            return progress_step(
                data, task_id, key="run:prepare", label="准备运行",
                detail="共 %s 步 · %s" % (
                    event.get("total") or "?", event.get("run_id") or ""),
            )
        if phase == "run_done":
            return progress_step(
                data, task_id, key="run:prepare", label="准备运行",
                status=status, detail="运行已结束 · %s" % (event.get("run_id") or ""),
            )
        if phase == "build_step":
            index = int(event.get("index") or 0)
            return progress_step(
                data, task_id, key="build:%d" % index,
                label="解析步骤 %d/%d · %s" % (
                    index, int(event.get("total") or 0),
                    event.get("label") or event.get("id") or "算子"),
                status="succeeded", detail=detail,
            )
        if phase == "build_phase":
            key = str(event.get("key") or "build")
            return progress_step(
                data, task_id, key="build:" + key,
                label=str(event.get("label") or "构建胶囊"),
                status=status, detail=detail,
            )
    except Exception:
        return None
    return None


def progress_from_environment(data: str | Path, event: Any) -> dict[str, Any] | None:
    """Report an executor event for the task executing in this bridge."""

    task_id = current_task_id()
    if not task_id or not _ID.fullmatch(task_id):
        return None
    return progress_event(data, task_id, event)


def find_by_receipt(data: str | Path, receipt_id: str) -> dict[str, Any] | None:
    """Return the task that produced ``receipt_id`` using its durable link."""

    if not isinstance(receipt_id, str) or not receipt_id:
        return None
    directory = _directory(data)
    if not directory.is_dir():
        return None
    for path in directory.glob("task1_*.json"):
        document = read(data, path.stem)
        if document is not None and document.get("receipt_id") == receipt_id:
            return document
    return None


def list_tasks(
    data: str | Path,
    *,
    limit: int = 100,
    account: str | None = None,
    kind: str | None = None,
    visible=None,
) -> list[dict[str, Any]]:
    """Newest-first task records, optionally filtered by account and kind."""

    directory = _directory(data)
    if not directory.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in directory.glob("task1_*.json"):
        document = read(data, path.stem)
        if document is None:
            continue
        if account is not None and document.get("account") != account:
            continue
        if visible is not None and not visible(document):
            continue
        if kind is not None and document.get("kind") != kind:
            continue
        items.append(document)
    items.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("task_id") or "")), reverse=True)
    try:
        count = max(0, int(limit))
    except (TypeError, ValueError):
        count = 100
    return items[:count]


def public(document: dict[str, Any]) -> dict[str, Any]:
    """Drop bulky results; useful for remote progress polling."""

    return {key: document.get(key) for key in PUBLIC_FIELDS}


def mirror_remote_steps(
    data: str | Path,
    task_id: str,
    remote_steps: Any,
    *,
    allow_terminal: bool = False,
) -> bool:
    """Copy executor-reported remote steps into the submitting root's task.

    The local worker retains its own execute step. Remote steps are namespaced
    and replaced as a snapshot, so polling is idempotent and never invents
    progress. The final local outcome remains authoritative for the receipt.

    A progress poll can overlap remote completion: the submitting root may
    already have sealed its local receipt while the stored projection still
    says ``running``. With ``allow_terminal=True`` an already-finished task can
    reconcile the remote steps reported by its executor. Local steps keep their
    order and wording; only the remote block is refreshed, with any newly
    reported remote steps inserted where that block lives, never after the
    local completion steps.
    """
    if not isinstance(remote_steps, list):
        return False
    mirrored = []
    for raw in remote_steps:
        if not isinstance(raw, dict):
            continue
        step = dict(raw)
        step["key"] = "remote:" + str(step.get("key") or "step")
        if step.get("status") in ("installed", "skipped", "done", "ok"):
            step["status"] = "succeeded"
        elif step.get("status") in ("cancelled", "canceled", "interrupted"):
            step["status"] = "failed"
        elif step.get("status") not in ("running", "succeeded", "failed"):
            step["status"] = "running"
        mirrored.append(step)
    with _LOCK:
        document = read(data, task_id)
        if document is None:
            return False
        terminal = document.get("state") in TERMINAL
        if terminal and not allow_terminal:
            return False
        steps = document.get("steps")
        if not isinstance(steps, list):
            steps = []
        if not terminal:
            local = [step for step in steps if not str(step.get("key") or "").startswith("remote:")]
            for index, step in enumerate(mirrored, start=len(local) + 1):
                step["index"] = index
            document["steps"] = local + mirrored
        else:
            by_key = {step["key"]: step for step in mirrored}
            existing_keys = {
                str(item.get("key") or "")
                for item in steps
                if str(item.get("key") or "").startswith("remote:")
            }
            merged = []
            for existing in steps:
                key = str(existing.get("key") or "")
                if not key.startswith("remote:"):
                    merged.append(existing)
                    continue
                replacement = by_key.get(key)
                if replacement is None:
                    merged.append(existing)
                    continue
                updated = dict(existing)
                updated.update(replacement)
                updated["key"] = key
                updated["index"] = existing.get("index", len(merged) + 1)
                merged.append(updated)
            extras = [step for step in mirrored if step["key"] not in existing_keys]
            if extras:
                remote_positions = [
                    position
                    for position, item in enumerate(merged)
                    if str(item.get("key") or "").startswith("remote:")
                ]
                if remote_positions:
                    insert_at = remote_positions[-1] + 1
                else:
                    # No earlier remote snapshot existed. Put the remote block
                    # before the local completion markers, not after them.
                    insert_at = next(
                        (
                            position
                            for position, item in enumerate(merged)
                            if str(item.get("key") or "") in ("receipt", "done")
                        ),
                        len(merged),
                    )
                merged[insert_at:insert_at] = extras
            for index, step in enumerate(merged, start=1):
                step["index"] = index
            document["steps"] = merged
        _atomic_write(_file(data, task_id), document)
        return True

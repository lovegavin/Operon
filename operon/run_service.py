"""Local run service (model sections 3.4-3.5 and 8.5-8.6; AC4 / AC11).

A run executes one stored capsule/1 through installed slot interpreters.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping

from . import assets as asset_package
from . import nodes as compute_nodes
from .capsules.build import CapsuleError, load_capsule
from .libraries.installer import LibraryError, list_operators
from .slots.installer import SlotError, resolve_slot

RUN_SCHEMA = "run/1"
JOURNAL_SCHEMA = "journal/1"
RUN_ID_PREFIX = "run1_"
RUN_ID_PATTERN = re.compile(r"^run1_[0-9a-f]{32}$")
DEFAULT_SECONDS = 600
DEFAULT_MEMORY_MB = 2048
CONSOLE_LIMIT = 64 * 1024
ARTIFACT_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
TERMINAL = ("succeeded", "failed", "cancelled")
SLOT_SDK = "operator-sdk/1"


_STAGED_UPLOADS_LOCK = threading.Lock()
_STAGED_UPLOADS: dict[str, dict[str, Any]] = {}


def _staged_file_signature(path: Path) -> tuple[int, int, int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def _retain_staged_capsule(
    data: Path, capsule_id: str, normalized: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Temporarily place one uploaded capsule in the pool for a run.

    The same content-addressed capsule may be uploaded concurrently by more
    than one run.  Retain a per-file reference count under a process-wide lock
    so only the last user removes the temporary file.  If the id already
    exists locally (a native capsule), never claim or delete it.
    """

    from .capsules import build as _capsule_build

    staged = _capsule_build.capsule_path(data, capsule_id)
    key = str(staged.resolve())
    with _STAGED_UPLOADS_LOCK:
        current = _STAGED_UPLOADS.get(key)
        if current is not None:
            current["refs"] += 1
            return current
        if staged.exists():
            return None
        staged.parent.mkdir(parents=True, exist_ok=True)
        try:
            with staged.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(normalized, ensure_ascii=False))
        except FileExistsError:
            return None
        except Exception:
            staged.unlink(missing_ok=True)
            raise
        entry = {
            "path": staged,
            "key": key,
            "refs": 1,
            "signature": _staged_file_signature(staged),
        }
        _STAGED_UPLOADS[key] = entry
        return entry


def _release_staged_capsule(entry: dict[str, Any]) -> None:
    """Release one reference to a staged upload, deleting only our own file."""

    with _STAGED_UPLOADS_LOCK:
        key = str(entry.get("key") or "")
        current = _STAGED_UPLOADS.get(key)
        if current is not entry:
            return
        current["refs"] = int(current.get("refs") or 0) - 1
        if current["refs"] > 0:
            return
        _STAGED_UPLOADS.pop(key, None)
        staged = Path(current["path"])
        # A native writer may have atomically replaced this path while our
        # run was in flight.  In that case it is no longer ours to remove.
        if _staged_file_signature(staged) != current.get("signature"):
            return
        staged.unlink(missing_ok=True)


class RunError(Exception):
    """A run invariant failed; ``code`` is stable across surfaces."""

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


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _fail(code: str, message: str, *, detail: Mapping[str, Any] | None = None, exit_code: int = 4) -> RunError:
    return RunError(code, message, detail=detail, exit_code=exit_code)


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def data_dir(data: str | Path) -> Path:
    return Path(data)


def runs_dir(data: str | Path) -> Path:
    return data_dir(data) / "runs"


def journal_dir(data: str | Path) -> Path:
    return data_dir(data) / "journal"


def run_dir(data: str | Path, run_id: str) -> Path:
    return runs_dir(data) / validate_run_id(run_id)


def validate_run_id(value: Any) -> str:
    if not isinstance(value, str) or not RUN_ID_PATTERN.fullmatch(value):
        raise _fail("run_not_found", "run id must look like run1_<32hex>", detail={"run_id": value})
    return value


def _append_journal(data: Path, run_id: str, event: Mapping[str, Any]) -> None:
    path = journal_dir(data) / (run_id + ".jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"schema": JOURNAL_SCHEMA, **dict(event)}, ensure_ascii=False, sort_keys=True) + "\n"
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def _append_console(path: Path, chunk: str) -> None:
    if not chunk:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = b""
    try:
        existing = path.read_bytes()
    except OSError:
        pass
    remaining = CONSOLE_LIMIT - len(existing)
    if remaining <= 0:
        return
    encoded = chunk.encode("utf-8")[:remaining]
    with open(path, "ab") as handle:
        handle.write(encoded)


def _load_capsule(data: Path, capsule_id: str) -> dict[str, Any]:
    try:
        return load_capsule(data, capsule_id)
    except CapsuleError as error:
        raise _fail(error.code, error.message, detail=error.detail) from error


def _load_plan(data: Path, plan_id: str) -> dict[str, Any]:
    from .assets.resolver import is_resolver_plan, validate as validate_plan, validate_resolved

    path = data / "plans" / (plan_id + ".json")
    if not path.is_file():
        raise _fail("asset_plan_not_found", "no stored asset plan: " + plan_id, detail={"plan_id": plan_id}, exit_code=3)
    try:
        document = _read_json(path)
        if is_resolver_plan(document):
            return validate_resolved(document)
        return validate_plan(document)
    except Exception as error:  # AssetError
        raise _fail(getattr(error, "code", "asset_plan_invalid"), str(error), exit_code=3) from error


def _resolve_plan(data: Path, capsule: Mapping[str, Any], actor: str, *, persist: bool = True) -> dict[str, Any]:
    from .assets.resolver import resolve, save_plan

    document = capsule["document"]
    requirements = document.get("requirements", {}).get("assets", {}) if isinstance(document.get("requirements"), Mapping) else {}
    plan = resolve(
        data,
        requirements,
        actor,
        capsule_id=document["capsule_id"],
    )
    if persist:
        save_plan(data, plan)
    return plan


def _slot_manifest(entry: Mapping[str, Any]) -> dict[str, Any]:
    manifest = entry.get("manifest")
    if isinstance(manifest, Mapping):
        return dict(manifest)
    path = Path(str(entry["path"])) / "slot-manifest.json"
    if not path.is_file():
        raise _fail("slot_package_invalid", "installed slot has no manifest", detail={"path": str(path)})
    return _read_json(path)


def _preflight(data: Path, capsule: Mapping[str, Any]) -> list[dict[str, Any]]:
    document = capsule["document"]
    operators = list_operators(data)
    resolved: list[dict[str, Any]] = []
    for step in document["steps"]:
        reference = step["slot"]
        try:
            entry = resolve_slot(data, reference["name"], protocol=reference["protocol"])
        except SlotError as error:
            raise _fail(error.code, error.message, detail=error.detail) from error
        manifest = _slot_manifest(entry)
        sdk = (manifest.get("sdk") or {}).get("required")
        if sdk != SLOT_SDK:
            raise _fail(
                "slot_sdk_unavailable",
                "slot %s declares sdk %r, expected %r" % (reference["name"], sdk, SLOT_SDK),
                detail={"slot": reference["name"], "sdk": sdk},
            )
        manifest["_path"] = str(entry.get("path") or "")
        manifest["_payload"] = str(Path(str(entry.get("path"))) / "payload")
        capabilities = manifest.get("capabilities") or []
        operator = step["operator"]
        family = operator["name"].rsplit(".", 1)[-1]
        if "*" not in capabilities and operator["name"] not in capabilities and family not in capabilities:
            raise _fail(
                "slot_operator_unavailable",
                "slot %s does not declare operator %s" % (reference["name"], operator["name"]),
                detail={"slot": reference["name"], "operator": operator["name"], "capabilities": capabilities},
            )
        if not any(
            row["library"] == operator["library"]
            and row["version"] == operator["version"]
            and row["id"] == operator["name"]
            for row in operators
        ):
            raise _fail(
                "slot_operator_unavailable",
                "operator %s/%s %s is not installed" % (operator["library"], operator["name"], operator["version"]),
                detail={"operator": dict(operator)},
            )
        resolved.append({"entry": entry, "manifest": manifest})
    return resolved


def _checked_preflight(data: Path, capsule: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Attach the root/target that performed the checks to preflight failures."""

    try:
        return _preflight(data, capsule)
    except RunError as error:
        error.detail = {
            **error.detail,
            "checked_root_id": _root_identity(data),
            "target": "local",
        }
        raise


def _new_record(run_id: str, capsule: Mapping[str, Any], plan_id: str, actor: str, target: str) -> dict[str, Any]:
    document = capsule["document"]
    steps = [
        {
            "index": step["index"],
            "id": step["id"],
            "status": "pending",
            "attempts": 0,
            "outputs": {},
            "artifacts": [],
            "error": None,
            "started_at": None,
            "finished_at": None,
        }
        for step in document["steps"]
    ]
    now = _now()
    return {
        "schema": RUN_SCHEMA,
        "run_id": run_id,
        "capsule_id": document["capsule_id"],
        "asset_plan": plan_id,
        "target": target,
        "actor": actor,
        "status": "running",
        "steps": steps,
        "console": "runs/%s/console.log" % run_id,
        "created_at": now,
        "updated_at": now,
        "started_at": now,
        "finished_at": None,
        "error": None,
    }


def _select_compute_node(data: Path, requested: str | None) -> dict[str, Any]:
    """Resolve an explicit compute node or pick the best-scored batch node.

    The scoring and ordering are owned by :mod:`operon.nodes`; this helper only
    maps the ranked rows to a run record.  A root without Slurm keeps
    ``compute_node`` empty and executes on the root host itself.
    """
    try:
        snap = compute_nodes.snapshot(data)
        rows = list((snap.get("slurm") or {}).get("nodes") or [])
    except Exception:
        snap, rows = {}, []
    wanted = str(requested or "").strip()
    if wanted:
        match = next((row for row in rows if isinstance(row, dict) and row.get("name") == wanted), None)
        if match is None:
            raise _fail(
                "compute_node_unavailable",
                "compute node %s is not available on this root" % wanted,
                detail={"compute_node": wanted, "available": [str(row.get("name") or "") for row in rows if isinstance(row, dict)]},
            )
        if match.get("available") is False:
            raise _fail(
                "compute_node_unavailable",
                "compute node %s is not accepting work" % wanted,
                detail={"compute_node": wanted, "state": match.get("state")},
            )
        return {"node": wanted, "selection": "specified", "score": match.get("score")}
    if rows:
        best = next((row for row in rows if isinstance(row, dict) and row.get("available") is not False), None)
        if best is not None:
            return {"node": str(best.get("name") or ""), "selection": "auto", "score": best.get("score")}
    return {"node": "", "selection": "host", "score": compute_nodes.score(snap) if snap else None}



def _root_identity(data: str | Path) -> str:
    try:
        from .root_state import root_fingerprint
        return str(root_fingerprint(Path(data).parent) or "")
    except Exception:
        return ""


def mint_delegated_receipt(data: str | Path, record: dict[str, Any]) -> str | None:
    """Seal this root's native receipt for a delegated run.

    The receipt is linked to both native records by the shared delegation id;
    its requester/initiator is the delegating account and its executor is the
    account on this root that actually ran the work.
    """
    if not isinstance(record, dict):
        return None
    delegation_id = str(record.get("delegation_id") or "")
    if not delegation_id:
        return None
    existing = str(record.get("receipt_id") or "")
    if existing:
        return existing
    requester = record.get("requester") if isinstance(record.get("requester"), dict) else {}
    requester_account = str(requester.get("account") or record.get("owner") or record.get("actor") or "")
    if not requester_account:
        return None
    executor = record.get("executor") if isinstance(record.get("executor"), dict) else {}
    executor_account = str(executor.get("account") or "")
    executor_root = str(executor.get("root_id") or "")
    if not executor_account:
        executor_account = requester_account
        executor_root = executor_root or _root_identity(data)
    artifacts: list[Any] = []
    for step in record.get("steps") or []:
        if isinstance(step, dict):
            artifacts.extend(step.get("artifacts") or [])
    console: dict[str, Any] = {}
    console_value = record.get("console")
    if isinstance(console_value, str) and console_value:
        console_path = Path(data) / console_value
        try:
            body = console_path.read_bytes()
            console = {"path": str(console_path.resolve()), "bytes": len(body), "truncated": False}
        except OSError:
            pass
    from .receipts import ReceiptStore
    try:
        document = ReceiptStore(data).write(
            command="run.run",
            target="local",
            state=str(record.get("status") or "failed"),
            plan_id=str(record.get("asset_plan") or ""),
            plan_sha256="",
            run_id=str(record.get("run_id") or ""),
            steps=record.get("steps") or [],
            artifacts=artifacts,
            console=console,
            error=record.get("error") if isinstance(record.get("error"), dict) else None,
            executor={"root_id": executor_root, "account": executor_account, "build": str(executor.get("build") or "")},
            started_at=record.get("started_at"),
            finished_at=record.get("finished_at") or record.get("updated_at"),
            extra={
                "owner": requester_account,
                "requester": {"root_id": str(requester.get("root_id") or ""), "account": requester_account},
                "initiator": {"root_id": str(requester.get("root_id") or ""), "account": requester_account},
                "delegation_id": delegation_id,
                "correlation_id": str(record.get("correlation_id") or delegation_id),
            },
        )
    except Exception:
        return None
    receipt_id = str(document.get("receipt_id") or "")
    if receipt_id:
        record["receipt_id"] = receipt_id
        record["correlation_id"] = str(record.get("correlation_id") or delegation_id)
    return receipt_id or None


def start(
    data: str | Path,
    capsule_id: str,
    *,
    asset_plan: str | None = None,
    target: str = "local",
    actor: str = "unknown",
    compute_node: str | None = None,
    on_progress: Callable[[dict[str, Any]], Any] | None = None,
    delegation: Mapping[str, Any] | None = None,
    uploaded_capsule: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Create one run and execute it synchronously.

    ``uploaded_capsule`` is a run-only transport input from another root.  The
    receiving root validates it and stages it transiently for local operators;
    it is not entered into the receiving root's capsule pool.  The initiating
    root remains the capsule owner.
    """
    data = data_dir(data)
    staged = None
    if uploaded_capsule is not None:
        from .capsules import build as _capsule_build

        try:
            normalized = _capsule_build.validate_capsule(uploaded_capsule)
        except Exception as error:
            raise _fail(
                "capsule_invalid",
                str(getattr(error, "message", "") or error),
                detail=getattr(error, "detail", None),
            ) from error
        if normalized.get("capsule_id") != capsule_id:
            raise _fail("capsule_id_mismatch", "uploaded capsule id does not match the requested id")
        staged = _retain_staged_capsule(data, capsule_id, normalized)
    try:
        if target != "local":
            raise _fail("run_target_invalid", "only the local target is implemented", detail={"target": target})
        capsule = _load_capsule(data, capsule_id)
        if uploaded_capsule is not None and asset_plan:
            raise _fail(
                "asset_plan_forbidden",
                "uploaded capsule runs resolve assets from the capsule; an asset plan cannot be supplied",
                detail={"asset_plan": asset_plan},
            )
        if asset_plan:
            plan = _load_plan(data, asset_plan)
        else:
            plan = _resolve_plan(data, capsule, actor, persist=uploaded_capsule is None)
        if plan.get("unresolved"):
            raise _fail(
                "asset_unresolved",
                "asset plan has %d unresolved requirement(s)" % len(plan["unresolved"]),
                detail={
                    "plan_id": plan["plan_id"],
                    "unresolved": plan["unresolved"],
                    "target": "local",
                    "checked_root_id": _root_identity(data),
                },
                exit_code=3,
            )
        resolved = _checked_preflight(data, capsule)
        placement = _select_compute_node(data, compute_node)
        run_id = RUN_ID_PREFIX + uuid.uuid4().hex
        record = _new_record(run_id, capsule, plan["plan_id"], actor, target)
        if isinstance(delegation, Mapping) and str(delegation.get("delegation_id") or ""):
            requester = delegation.get("requester") if isinstance(delegation.get("requester"), dict) else delegation.get("initiator")
            requester = requester if isinstance(requester, dict) else {}
            requester_account = str(requester.get("account") or actor)
            requester_root = str(requester.get("root_id") or delegation.get("initiator_root_id") or _root_identity(data))
            executor = delegation.get("executor") if isinstance(delegation.get("executor"), dict) else {}
            executor_account = str(executor.get("account") or delegation.get("executor_account") or actor)
            executor_root = str(executor.get("root_id") or delegation.get("executor_root_id") or _root_identity(data))
            delegation_id = str(delegation.get("delegation_id") or "")
            record["delegation_id"] = delegation_id
            record["correlation_id"] = delegation_id
            record["owner"] = requester_account
            record["requester"] = {"root_id": requester_root, "account": requester_account}
            record["initiator"] = {"root_id": requester_root, "account": requester_account}
            record["executor"] = {"root_id": executor_root, "account": executor_account}
        record["compute_node"] = placement["node"]
        record["compute_node_selection"] = placement["selection"]
        if placement.get("score") is not None:
            record["compute_node_score"] = placement["score"]
        directory = run_dir(data, run_id)
        directory.mkdir(parents=True, exist_ok=False)
        (directory / "artifacts").mkdir()
        record["capsule_document"] = capsule["document"]
        record["_resolved"] = resolved
        _write_json(directory / "run.json", {k: v for k, v in record.items() if not k.startswith("_")})
        _append_journal(
            data,
            run_id,
            {"at": _now(), "step": -1, "event": "start", "state": "running", "detail": {"capsule_id": capsule["capsule_id"], "plan_id": plan["plan_id"]}},
        )
        _emit_progress(on_progress, {"phase": "run_start", "run_id": run_id,
                                     "total": len(capsule["document"]["steps"]),
                                     "detail": capsule["capsule_id"]})
        return _execute(data, run_id, on_progress, plan=plan if uploaded_capsule is not None else None)
    finally:
        if staged is not None:
            _release_staged_capsule(staged)


def _emit_progress(on_progress: Callable[[dict[str, Any]], Any] | None,
                   event: dict[str, Any]) -> None:
    """Deliver an observation without allowing the observer to alter execution."""

    if on_progress is None:
        return
    try:
        on_progress(event)
    except Exception:
        pass


def _execute(data: Path, run_id: str, on_progress=None, plan: Mapping[str, Any] | None = None) -> dict[str, Any]:
    directory = run_dir(data, run_id)
    record = _read_json(directory / "run.json")
    capsule = _load_capsule(data, record["capsule_id"])
    if plan is None:
        plan = _load_plan(data, record["asset_plan"])
    resolved = _checked_preflight(data, capsule)
    record["capsule_document"] = capsule["document"]
    record["_resolved"] = resolved
    cancel_flag = directory / "cancel"
    console_path = directory / "console.log"

    for index, step in enumerate(capsule["document"]["steps"]):
        state = record["steps"][index]
        if state["status"] == "succeeded":
            continue
        if cancel_flag.is_file():
            state["status"] = "cancelled"
            state["finished_at"] = _now()
            record["status"] = "cancelled"
            _append_journal(data, run_id, {"at": _now(), "step": index, "event": "cancel", "state": "cancelled", "detail": {}})
            break
        entry = resolved[index]["entry"]
        manifest = resolved[index]["manifest"]
        state["status"] = "running"
        state["started_at"] = _now()
        state["attempts"] += 1
        record["status"] = "running"
        _write_json(directory / "run.json", _public_record(record))
        _append_journal(data, run_id, {"at": _now(), "step": index, "event": "start", "state": "running", "detail": {"id": step["id"]}})
        total = len(capsule["document"]["steps"])
        operator = step.get("operator") or {}
        _emit_progress(on_progress, {
            "phase": "run_step_start", "index": index + 1, "total": total,
            "label": str(step.get("id") or "步骤"),
            "detail": " ".join(str(part) for part in (
                operator.get("library"), operator.get("name"), operator.get("version")) if part),
        })
        try:
            outcome = _invoke(data, run_id, directory, step, manifest, plan, record)
        except RunError as error:
            state["status"] = "failed"
            state["error"] = error.to_dict()
            state["finished_at"] = _now()
            record["status"] = "failed"
            record["error"] = error.to_dict()
            _append_journal(data, run_id, {"at": _now(), "step": index, "event": "fail", "state": "failed", "detail": error.to_dict()})
            _finish(data, run_id, record)
            _emit_progress(on_progress, {
                "phase": "run_step_done", "index": index + 1, "status": "failed",
                "detail": str(error),
            })
            _emit_progress(on_progress, {"phase": "run_done", "status": "failed",
                                         "run_id": run_id, "detail": str(error)})
            raise
        if outcome["status"] == "cancelled":
            state["status"] = "cancelled"
            state["finished_at"] = _now()
            record["status"] = "cancelled"
            _append_journal(data, run_id, {"at": _now(), "step": index, "event": "cancel", "state": "cancelled", "detail": {}})
            _emit_progress(on_progress, {"phase": "run_step_done", "index": index + 1,
                                         "status": "failed", "detail": "运行已取消"})
            break
        state["status"] = "succeeded"
        state["outputs"] = outcome["outputs"]
        state["artifacts"] = outcome["artifacts"]
        state["finished_at"] = _now()
        _append_console(console_path, outcome["console"])
        _write_json(directory / "run.json", _public_record(record))
        _append_journal(data, run_id, {"at": _now(), "step": index, "event": "finish", "state": "succeeded", "detail": {"artifacts": len(outcome["artifacts"])}})
        _emit_progress(on_progress, {
            "phase": "run_step_done", "index": index + 1, "status": "succeeded",
            "detail": "产物 %d 项" % len(outcome["artifacts"]),
        })

    if record["status"] == "running":
        record["status"] = "succeeded"
    _finish(data, run_id, record)
    _emit_progress(on_progress, {"phase": "run_done", "status": record["status"],
                                 "run_id": run_id, "detail": "运行已结束"})
    return _public_record(record)


def _public_record(record: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in record.items() if not key.startswith("_") and key != "capsule_document"}


def _finish(data: Path, run_id: str, record: dict[str, Any]) -> None:
    directory = run_dir(data, run_id)
    record["updated_at"] = _now()
    record["finished_at"] = record.get("finished_at") or _now()
    record["status"] = record.get("status") if record.get("status") in TERMINAL else "failed"
    if record.get("delegation_id") and not record.get("receipt_id"):
        mint_delegated_receipt(data, record)
    _write_json(directory / "run.json", _public_record(record))
    slots = []
    for step in record.get("_resolved") or []:
        manifest = step.get("manifest") or {}
        slots.append({"name": manifest.get("name"), "version": manifest.get("version")})
    _write_json(directory / "journal.json", {"run_id": run_id, "capsule_id": record.get("capsule_id"), "status": record["status"], "slots": slots})
    _append_journal(
        data,
        run_id,
        {"at": _now(), "step": -1, "event": "finish" if record["status"] == "succeeded" else ("fail" if record["status"] == "failed" else "cancel"), "state": record["status"], "detail": {}},
    )


def _command(manifest: Mapping[str, Any]) -> list[str]:
    entry = manifest.get("entry") or {}
    command = entry.get("command")
    if not isinstance(command, list) or not command:
        raise _fail("slot_package_invalid", "slot entry.command must be a non-empty array")
    result = [str(part) for part in command]
    if result[0] in ("python", "python3"):
        result[0] = sys.executable
    return result


def _invoke(data: Path, run_id: str, directory: Path, step: Mapping[str, Any], manifest: Mapping[str, Any], plan: Mapping[str, Any], record: Mapping[str, Any]) -> dict[str, Any]:
    slot_path = Path(manifest.get("_path") or "")
    payload = Path(str(manifest["_payload"]))
    tmp = directory / "tmp"
    tmp.mkdir(exist_ok=True)
    assets = [
        {
            "id": entry.get("requirement_id") or entry.get("id"),
            "kind": entry.get("kind"),
            "path": entry.get("path"),
            "sha256": entry.get("sha256"),
            "size": entry.get("size"),
            "mount": entry.get("mount"),
        }
        for entry in plan.get("entries", [])
        if isinstance(entry, Mapping)
    ]
    prior = {
        str(previous["index"]): previous.get("outputs", {})
        for previous in record["steps"][: step["index"]]
        if previous.get("status") == "succeeded"
    }
    limits = step.get("limits") or {}
    seconds = int(limits.get("seconds") or DEFAULT_SECONDS)
    request = {
        "schema": "slot-interpreter/1",
        "request_id": "req1_" + uuid.uuid4().hex[:16],
        "op": "operator",
        "operator": dict(step["operator"]),
        "params": dict(step.get("params") or {}),
        "assets": assets,
        "context": {"prior_outputs": prior},
        "limits": {"seconds": seconds, "memory_mb": int(limits.get("memory_mb") or DEFAULT_MEMORY_MB)},
        "env": {"tmp": str(tmp)},
    }
    environment = os.environ.copy()
    runtime_root = Path(__file__).resolve().parents[1]
    python_paths = [str(runtime_root)]
    if environment.get("PYTHONPATH"):
        python_paths.append(environment["PYTHONPATH"])
    environment.update({
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": os.pathsep.join(python_paths),
        "OPERON_LIBRARIES_ROOT": str(data / "libraries"),
        "OPERON_RUN_ID": run_id,
        "OPERON_TMP": str(tmp),
    })
    command = _command(manifest)
    chosen_node = str(record.get("compute_node") or "")
    if chosen_node:
        try:
            command = compute_nodes.srun_command(command, chosen_node)
        except RuntimeError as error:
            raise _fail("compute_node_unavailable", str(error), detail={"compute_node": chosen_node}) from error
    process = subprocess.Popen(
        command,
        cwd=str(payload),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
    )
    assert process.stdin and process.stdout and process.stderr
    process.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
    process.stdin.flush()
    process.stdin.close()
    lines: list[str] = []
    errors: list[str] = []
    reader = threading.Thread(target=lambda: lines.extend(process.stdout.readlines()), daemon=True)
    stderr_reader = threading.Thread(target=lambda: errors.extend(process.stderr.readlines()), daemon=True)
    reader.start()
    stderr_reader.start()
    deadline = time.monotonic() + seconds
    cancel_flag = directory / "cancel"
    while process.poll() is None:
        if cancel_flag.is_file():
            _stop(process)
            return {"status": "cancelled", "outputs": {}, "artifacts": [], "console": ""}
        if time.monotonic() > deadline:
            _stop(process)
            raise _fail("slot_timeout", "step %s exceeded %d s" % (step["id"], seconds), detail={"step": step["id"], "seconds": seconds})
        time.sleep(0.02)
    reader.join(timeout=1)
    stderr_reader.join(timeout=1)
    console = "".join(lines) + "".join(errors)
    if process.returncode != 0:
        raise _fail(
            "slot_failed",
            "slot interpreter exited with %d" % process.returncode,
            detail={"step": step["id"], "exit_code": process.returncode, "stderr": "".join(errors)[-2000:]},
        )
    response_text = "".join(lines).strip()
    if not response_text:
        raise _fail("slot_protocol_invalid", "slot returned no response", detail={"step": step["id"]})
    try:
        response = json.loads(response_text.splitlines()[-1])
    except json.JSONDecodeError as error:
        raise _fail("slot_protocol_invalid", "slot response is not JSON: %s" % error, detail={"step": step["id"]}) from error
    if response.get("schema") != "slot-interpreter/1":
        raise _fail("slot_protocol_invalid", "slot response schema must be slot-interpreter/1", detail={"step": step["id"]})
    if response.get("status") != "ok":
        error = response.get("error") or {}
        raise _fail(
            error.get("code", "slot_error"),
            error.get("message", "slot reported an error"),
            detail={"step": step["id"], "error": error},
        )
    outputs = response.get("outputs") or {}
    if not isinstance(outputs, Mapping):
        raise _fail("slot_protocol_invalid", "slot outputs must be an object", detail={"step": step["id"]})
    artifacts = _materialize(directory, step, response.get("artifacts") or [], tmp)
    return {"status": "succeeded", "outputs": dict(outputs), "artifacts": artifacts, "console": console}


def _materialize(directory: Path, step: Mapping[str, Any], rows: Any, tmp: Path) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []
    target_dir = directory / "artifacts" / str(step["id"])
    target_dir.mkdir(parents=True, exist_ok=True)
    result: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        raw = row.get("path")
        if not isinstance(raw, str) or not raw:
            continue
        name = Path(raw).name
        if not ARTIFACT_NAME_PATTERN.fullmatch(name):
            raise _fail("slot_protocol_invalid", "artifact name %r is not safe" % name, detail={"step": step["id"]})
        source = Path(raw)
        if not source.is_absolute():
            source = (tmp / raw) if (tmp / raw).is_file() else Path(raw)
        if not source.is_file():
            raise _fail("slot_protocol_invalid", "artifact %r does not exist" % raw, detail={"step": step["id"]})
        destination = target_dir / name
        shutil.copyfile(source, destination)
        size = destination.stat().st_size
        result.append({"path": "runs/%s/artifacts/%s/%s" % (directory.name, step["id"], name), "size": size, "sha256": row.get("sha256")})
    return result


def _stop(process: subprocess.Popen) -> None:
    try:
        process.terminate()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass
        process.wait(timeout=5)


def status(data: str | Path, run_id: str) -> dict[str, Any]:
    try:
        return _read_json(run_dir(data, run_id) / "run.json")
    except FileNotFoundError:
        raise _fail("run_not_found", "no such run: " + str(run_id)) from None


def journal_events(data: str | Path, run_id: str) -> list[dict[str, Any]]:
    validate_run_id(run_id)
    path = journal_dir(data) / (run_id + ".jsonl")
    if not path.is_file():
        raise _fail("run_not_found", "no journal for run: " + run_id)
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))
    return events


def cancel(data: str | Path, run_id: str) -> dict[str, Any]:
    record = status(data, run_id)
    if record.get("status") in TERMINAL:
        raise _fail("run_not_running", "run %s is already %s" % (run_id, record["status"]), detail={"status": record["status"]})
    flag = run_dir(data, run_id) / "cancel"
    flag.write_text("1", encoding="ascii")
    return {"run_id": run_id, "cancelled": True}


def resume(data: str | Path, run_id: str, *, on_progress=None) -> dict[str, Any]:
    record = status(data, run_id)
    if record.get("status") == "succeeded":
        raise _fail("run_not_running", "run %s already succeeded" % run_id)
    directory = run_dir(data, run_id)
    (directory / "cancel").unlink(missing_ok=True)
    for step in record["steps"]:
        if step["status"] != "succeeded":
            step["status"] = "pending"
            step["error"] = None
    previous_status = record.get("status")
    record["status"] = "running"
    if record.get("receipt_id") and previous_status != "succeeded":
        record.pop("receipt_id", None)
    _write_json(directory / "run.json", record)
    _append_journal(data_dir(data), run_id, {"at": _now(), "step": -1, "event": "start", "state": "running", "detail": {"resumed": True}})
    return _execute(data_dir(data), run_id, on_progress)


def list_runs(data: str | Path) -> list[dict[str, Any]]:
    root = runs_dir(data)
    if not root.is_dir():
        return []
    rows = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or not RUN_ID_PATTERN.fullmatch(directory.name):
            continue
        try:
            rows.append(_read_json(directory / "run.json"))
        except (OSError, json.JSONDecodeError):
            continue
    return rows


__all__ = [
    "RUN_SCHEMA",
    "RUN_ID_PREFIX",
    "RunError",
    "cancel",
    "journal_events",
    "list_runs",
    "mint_delegated_receipt",
    "resume",
    "start",
    "status",
]

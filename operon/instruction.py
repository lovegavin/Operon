"""Read-only local asset diagnostics for the historical pool endpoint.

Current builds and execution follow docs/protocol/capsule.md and capsule-run.md.
"""

from __future__ import annotations

from pathlib import Path
import re
import stat
from typing import Any, Mapping

from .assets.errors import AssetError
from .assets.store import AssetStore
from .plan_store import PlanError, PlanStore, parse_plan_id, plan_id_for, plan_sha256 as digest


class InstructionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = {}

    def as_error(self) -> dict:
        return {"code": self.code, "message": self.message, "details": {}}


def _invalid():
    return InstructionError("instruction_invalid", "Expected a local asset query")


def _check_path(root, path):
    for part in reversed(path.relative_to(root).parents):
        try:
            info = (root / part).lstat()
        except FileNotFoundError:
            return
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise _invalid()
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise _invalid()


def _selector(payload):
    if payload is None:
        return None
    if not isinstance(payload, dict) or len(payload) > 1:
        raise _invalid()
    if not payload:
        return None
    field, value = next(iter(payload.items()))
    if field not in ("asset", "asset_id", "id", "sha256") or not isinstance(value, str):
        raise _invalid()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+/-]{0,127}", value):
        raise _invalid()
    if field == "sha256" and not re.fullmatch("[0-9a-f]{64}", value):
        raise _invalid()
    return ("sha256" if field == "sha256" else "id", value)


class InstructionService:
    """Inspect an existing local asset plan without issuing work or replaying a response."""

    def __init__(self, root, gateway=None, *, clock=None):
        self.root = Path(root).expanduser()
        self.plans = PlanStore(self.root, clock=clock)

    def _record(self, plan_id, pin):
        if not isinstance(plan_id, str):
            raise _invalid()
        try:
            tree, scope, prefix = parse_plan_id(plan_id)
            if scope != "asset":
                raise InstructionError("plan_scope_mismatch", "Expected an asset plan")
            path = self.plans.scope_dir(tree, scope) / (prefix + ".json")
            _check_path(self.root, path)
            record = self.plans.get(tree, scope, prefix)
        except PlanError as error:
            code = error.code if error.code in ("plan_stale", "plan_not_found") else "instruction_invalid"
            raise InstructionError(code, "Cannot read the selected asset plan") from None
        payload = record.get("payload")
        if not isinstance(payload, dict):
            raise _invalid()
        actual = digest(payload)
        if (record.get("tree_fp") != tree or record.get("scope") != scope
                or record.get("plan_id") != plan_id or plan_id != plan_id_for(tree, scope, actual)
                or actual != record.get("plan_sha256") or (pin is not None and actual != pin)):
            raise InstructionError("plan_sha_mismatch", "Asset plan identity mismatch")
        return record

    def issue(self, op, plan_id, plan_sha256=None, *, target_gateway=None,
              idempotency_key=None, payload=None, requested_by=None):
        if op != "asset.query" or target_gateway not in (None, "", "current"):
            raise InstructionError("operation_unknown", "Only local asset queries remain available")
        if idempotency_key is not None:
            raise _invalid()
        requested = _selector(payload)
        try:
            record = self._record(plan_id, plan_sha256)
            planned = _selector(record["payload"])
            if planned and requested and planned != requested:
                raise _invalid()
            match = requested or planned
            store = AssetStore(self.root / "assets")
            _check_path(self.root, store.index_file)
            rows = []
            for item in store.load_index()["entries"].values():
                if not isinstance(item, dict) or (match and item.get(match[0]) != match[1]):
                    continue
                asset, sha = item.get("id"), item.get("sha256")
                if (isinstance(asset, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,127}", asset)
                        and isinstance(sha, str) and re.fullmatch("[0-9a-f]{64}", sha)):
                    rows.append({"id": asset, "sha256": sha})
        except (AssetError, AttributeError, KeyError, OSError, TypeError, ValueError, RecursionError):
            raise InstructionError("instruction_failed", "Cannot read local asset information") from None
        return {"status": "ok", "op": op, "plan_id": plan_id, "plan_sha256": record["plan_sha256"],
                "result": {"assets": rows[:200], "count": len(rows)}}

    def handle(self, request: Mapping[str, Any]) -> dict:
        try:
            if (not isinstance(request, dict) or not {"op", "plan_id"} <= request.keys()
                    or request.keys() - {"op", "plan_id", "plan_sha256", "target_gateway",
                                         "idempotency_key", "payload", "requested_by"}):
                raise _invalid()
            return self.issue(**request)
        except InstructionError as error:
            return {"status": "error", "error": error.as_error()}


def issue(root, op, plan_id, plan_sha256=None, **options):
    if "gateway" in options:
        if "target_gateway" in options:
            raise _invalid()
        options["target_gateway"] = options.pop("gateway")
    return InstructionService(root).issue(op, plan_id, plan_sha256, **options)

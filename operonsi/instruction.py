"""Read-only local asset diagnostics for the historical pool endpoint.

Current builds and execution follow docs/protocol/capsule.md and capsule-run.md.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Mapping

from .assets.index import AssetIndex, INDEX_SCHEMA
from .plan_store import PlanError, PlanStore, read_local, strict_object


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
        self.root = Path(root).expanduser().absolute()
        self.plans = PlanStore(self.root, clock=clock)
        self.gateway = gateway

    def _entries(self):
        raw = read_local(self.root, AssetIndex(self.root / "assets").path, 16 * 1024 * 1024)
        if raw is None:
            return ()
        index = strict_object(raw)
        if index.get("schema") != INDEX_SCHEMA or not isinstance(index.get("entries"), dict):
            raise _invalid()
        return index["entries"].values()

    def issue(self, op, plan_id, plan_sha256=None, *, target_gateway="current",
              idempotency_key=None, payload=None, requested_by=None):
        if op != "asset.query" or target_gateway != "current" or self.gateway not in (None, "current"):
            raise InstructionError("operation_unknown", "Only local asset queries remain available")
        if (idempotency_key is not None or requested_by is not None
                or (plan_sha256 is not None and (not isinstance(plan_sha256, str)
                                                 or not re.fullmatch("[0-9a-f]{64}", plan_sha256)))):
            raise _invalid()
        requested = _selector(payload)
        try:
            digest, body = self.plans.asset_query(plan_id, plan_sha256)
            planned = _selector(body)
            if planned and requested and planned != requested:
                raise _invalid()
            match = requested or planned
            rows = []
            for item in self._entries():
                if not isinstance(item, dict) or (match and item.get(match[0]) != match[1]):
                    continue
                asset, sha = item.get("id"), item.get("sha256")
                if (isinstance(asset, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,127}", asset)
                        and isinstance(sha, str) and re.fullmatch("[0-9a-f]{64}", sha)):
                    rows.append({"id": asset, "sha256": sha})
        except PlanError as error:
            code = "instruction_invalid" if error.code == "plan_invalid" else error.code
            raise InstructionError(code, "Cannot read the selected asset plan") from None
        except (ValueError, RecursionError):
            raise InstructionError("instruction_failed", "Cannot read local asset information") from None
        return {"status": "ok", "op": op, "plan_id": plan_id, "plan_sha256": digest,
                "result": {"assets": rows[:200], "count": len(rows)}}

    def query(self, request):
        if (not isinstance(request, dict) or not {"op", "plan_id"} <= request.keys()
                or request.keys() - {"op", "plan_id", "plan_sha256", "target_gateway", "gateway", "payload"}
                or {"gateway", "target_gateway"} <= request.keys()
                or ("payload" in request and not isinstance(request["payload"], dict))
                or ("plan_sha256" in request and not isinstance(request["plan_sha256"], str))):
            raise _invalid()
        if "gateway" in request:
            request = dict(request)
            request["target_gateway"] = request.pop("gateway")
        return self.issue(**request)

    def handle(self, request: Mapping[str, Any]) -> dict:
        try:
            return self.query(request)
        except InstructionError as error:
            return {"status": "error", "error": error.as_error()}


def issue(root, op, plan_id, plan_sha256=None, **options):
    if "gateway" in options:
        if "target_gateway" in options:
            raise _invalid()
        options["target_gateway"] = options.pop("gateway")
    return InstructionService(root).issue(op, plan_id, plan_sha256, **options)

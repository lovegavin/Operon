"""Instructions: one small request, routed to a tree, answered once.

An *instruction* is not a plan and not a receipt (``PLAN-PUBLISH-v1``,
``INSTRUCTION-v1``):

* a plan is a long-lived, versioned object published by a tree; instructions
  merely reference ``plan_id`` + ``plan_sha256``;
* an instruction is a single use request with a 4 KiB payload, an idempotency
  key and a TTL-free one-shot *response*;
* a receipt is produced only by the executor, under
  ``runs/<run_id>/receipt.json`` — the gateway never fabricates one.

Routing is always gateway -> tree.  The gateway stores which slots each tree
reports and never a slot itself; the tree is chosen by slot requirement
(:mod:`operon.slot_select`).  ``target_gateway`` chooses a gateway, never a
version: a capsule carries the version it needs, so a runtime request cannot pin
one, while packaging may pin a *slot version* (never a tree).

Execution is injected so this module does not import the execution engine:

* ``dispatch_fn(tree, request)`` — defaults to
  :func:`operon.dispatch.dispatch_capsule` with ``target="self"`` and the chosen
  ``tree_fp`` (see the seam note in ``INSTRUCTION-v1``);
* ``pack_fn(tree, request)`` — defaults to :func:`operon.capsule.service.build_capsule`;
* ``asset_fn(tree, request)`` — defaults to ``install_plan`` / ``AssetStore``;
* ``remote_fn(target_gateway)`` — an optional transport factory for a non-local
  gateway; with neither it nor a ``manager`` connection wired, the request fails
  ``gateway_unreachable`` instead of forwarding blindly
  (:mod:`operon.gateway_transport`);
* ``manager`` — the gateway's remote manager; a connected peer receives the
  instruction as one ``issue_instruction`` call and its answer is used as-is;
* ``pool`` — the running capsule service the default dispatcher hands to
  :func:`operon.dispatch.dispatch_capsule`, never a process of its own.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from .engine.fs import atomic_json
from .gateway_transport import GatewayTransportError, forward_instruction
from .plan_store import (
    PLAN_INVALID,
    PLAN_NOT_FOUND,
    PLAN_REVOKED,
    PLAN_SHA_MISMATCH,
    PLAN_STALE,
    PlanError,
    PlanStore,
    canonical_bytes,
    parse_plan_id,
    resolve_scope_from_op,
)
from .slot_select import (
    NO_CAPABLE_TREE,
    SlotSelectionError,
    available_by_abi,
    select_for_asset,
    select_for_capsule,
    select_for_pack,
)

INSTRUCTION_SCHEMA = "instruction/1"
MAX_PAYLOAD_BYTES = 4 * 1024
IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60
INLINE_RESULT_BYTES = 8 * 1024

OPS = ("asset.install", "asset.query", "capsule.pack", "capsule.run")
WRITE_OPS = frozenset({"asset.install", "capsule.pack", "capsule.run"})

PLAN_SCOPE_MISMATCH = "plan_scope_mismatch"
OPERATION_UNKNOWN = "operation_unknown"
INSTRUCTION_INVALID = "instruction_invalid"
INSTRUCTION_FAILED = "instruction_failed"
INSTALL_FAILED = "asset_install_failed"
KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")

_DISPATCH_CODES = {
    "slot_abi_unavailable": NO_CAPABLE_TREE,
    "tree_unknown": NO_CAPABLE_TREE,
    "slot_requirement_invalid": INSTRUCTION_INVALID,
    "pool_unavailable": "gateway_unreachable",
    "remote_forward_unavailable": "gateway_unreachable",
}


class InstructionError(RuntimeError):
    """A refused instruction; ``code`` is the stable protocol error code."""

    def __init__(self, code: str, message: str | None = None, **details: Any) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.details = details

    def as_error(self) -> dict:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


def _clock_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _as_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _default_gateway_id(root: Path) -> str:
    """This gateway's identity: its configured name, else the neutral default.

    ``"current"`` is what the protocol calls the gateway that answers the call;
    a configured gateway reports the name it was started with.
    """

    for candidate in (root / "managed-pool" / "gateway.json", root / "gateway.json"):
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, Mapping):
            name = data.get("id") or data.get("gateway_id")
            if name:
                return str(name)
    return "current"


def _normalise_gateway(gateway: Any, root: Path) -> dict:
    """A gateway is an identity plus an optional address; never a slot holder."""
    if gateway is None:
        return {"id": _default_gateway_id(root), "address": None, "root": True, "peers": []}
    if isinstance(gateway, str):
        return {"id": gateway, "address": None, "root": False, "peers": []}
    if not isinstance(gateway, Mapping):
        raise InstructionError(INSTRUCTION_INVALID, "gateway must be a mapping or an id")
    peers = gateway.get("peers") or []
    if not isinstance(peers, list):
        peers = []
    return {
        "id": str(gateway.get("id") or gateway.get("gateway_id") or _default_gateway_id(root)),
        "address": gateway.get("address") or gateway.get("url"),
        "root": bool(gateway.get("root", gateway.get("is_root", False))),
        "peers": [dict(peer) for peer in peers if isinstance(peer, Mapping)],
        "pool_root": str(gateway.get("pool_root") or root),
    }


def _message(error: Exception) -> str:
    return str(error) or type(error).__name__


class InstructionService:
    """Issue, validate, route and answer instructions for one gateway."""

    def __init__(
        self,
        root: str | Path | None = None,
        gateway: Any = None,
        *,
        plans: PlanStore | None = None,
        clock: Callable[[], datetime] | None = None,
        dispatch_fn: Callable[[Mapping, Mapping], Mapping] | None = None,
        pack_fn: Callable[[Mapping, Mapping], Mapping] | None = None,
        asset_fn: Callable[[Mapping, Mapping], Mapping] | None = None,
        remote_fn: Callable[[Mapping], Any] | None = None,
        manager: Any = None,
        pool: Any = None,
        idempotency_ttl_seconds: int = IDEMPOTENCY_TTL_SECONDS,
        capsule_store: str | Path | None = None,
        asset_store: str | Path | None = None,
    ) -> None:
        if root is None:
            from .gateway import pool_root

            root = pool_root()
        self.root = Path(root).expanduser()
        self.gateway = _normalise_gateway(gateway, self.root)
        self.plans = plans if plans is not None else PlanStore(self.root)
        self.clock = clock or _clock_now
        self.dispatch_fn = dispatch_fn
        self.pack_fn = pack_fn
        self.asset_fn = asset_fn
        self.remote_fn = remote_fn
        self.manager = manager
        self.pool = pool
        self.idempotency_ttl_seconds = int(idempotency_ttl_seconds)
        self.capsule_store = Path(capsule_store) if capsule_store is not None else self.root / "pool" / "capsules"
        self.asset_store = Path(asset_store) if asset_store is not None else self.root / "assets"
        self.instructions_root = self.root / "pool" / "instructions"

    # -- public API -----------------------------------------------------

    @property
    def gateway_id(self) -> str:
        return str(self.gateway["id"])

    def issue(
        self,
        op: str,
        plan_id: str,
        plan_sha256: str | None = None,
        *,
        target_gateway: str | None = None,
        idempotency_key: str | None = None,
        payload: Mapping[str, Any] | None = None,
        requested_by: str | None = None,
    ) -> dict:
        """Validate and route one instruction; returns its one-shot response."""
        op = str(op or "").strip()
        if op not in OPS:
            raise InstructionError(OPERATION_UNKNOWN, f"unknown instruction op {op!r}",
                                   ops=list(OPS))
        payload = self._payload(payload)
        size = len(canonical_bytes(payload))
        if size > MAX_PAYLOAD_BYTES:
            raise InstructionError("instruction_payload_too_large",
                                   f"instruction payload is {size} bytes; the limit is "
                                   f"{MAX_PAYLOAD_BYTES}",
                                   size=size, limit=MAX_PAYLOAD_BYTES)
        target = self._target(target_gateway)
        key = self._key(idempotency_key)
        fingerprint = self._fingerprint(op, plan_id, plan_sha256, target["id"], payload)
        replay = self._idempotent_get(key, fingerprint)
        if replay is not None:
            return replay

        record = self._resolve_plan(op, plan_id, plan_sha256)
        response = self._route_and_respond(op, record, payload, target,
                                           requested_by=requested_by)
        response["idempotency_key"] = key
        self._idempotent_put(key, fingerprint, response, op, plan_id, plan_sha256,
                             target["id"], payload)
        return response

    def handle(self, request: Mapping[str, Any]) -> dict:
        """Wire-level entry: never raises, mirrors the protocol response shape."""
        if not isinstance(request, Mapping):
            return self._error_response(InstructionError(INSTRUCTION_INVALID,
                                                         "an instruction must be an object"))
        schema = request.get("schema")
        if schema not in (None, "", INSTRUCTION_SCHEMA):
            return self._error_response(InstructionError(INSTRUCTION_INVALID,
                                                         f"unsupported instruction schema {schema!r}",
                                                         schema=schema))
        try:
            return self.issue(
                request.get("op"),
                request.get("plan_id"),
                request.get("plan_sha256"),
                target_gateway=request.get("target_gateway"),
                idempotency_key=request.get("idempotency_key"),
                payload=request.get("payload"),
                requested_by=request.get("requested_by"),
            )
        except InstructionError as error:
            return self._error_response(error)
        except Exception as error:  # noqa: BLE001 - the wire never carries a traceback
            return self._error_response(InstructionError(INSTRUCTION_FAILED, _message(error)))

    def expire_idempotency(self, *, now: datetime | None = None) -> list[str]:
        """Drop expired idempotency records; returns the keys removed."""
        moment = now or self.clock()
        removed: list[str] = []
        if not self.instructions_root.is_dir():
            return removed
        for path in sorted(self.instructions_root.glob("*.json")):
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            expires = _as_datetime(document.get("expires_at"))
            if expires is None or expires <= moment:
                try:
                    path.unlink()
                except OSError:
                    continue
                removed.append(str(document.get("idempotency_key") or path.stem))
        return removed

    # -- validation -----------------------------------------------------

    def _payload(self, payload: Any) -> dict:
        if payload is None:
            return {}
        if not isinstance(payload, Mapping):
            raise InstructionError(INSTRUCTION_INVALID, "payload must be an object",
                                   type=type(payload).__name__)
        return dict(payload)

    def _key(self, key: Any) -> str:
        text = str(key or "").strip()
        if not text:
            return f"auto-{secrets.token_hex(12)}"
        if not KEY_PATTERN.match(text):
            raise InstructionError(INSTRUCTION_INVALID,
                                   "idempotency_key must be 8-128 characters of "
                                   "A-Za-z0-9._:-",
                                   idempotency_key=text)
        return text

    def _target(self, target_gateway: Any) -> dict:
        name = str(target_gateway or "").strip()
        if not name or name.lower() == "current":
            name = self.gateway_id
        if name == self.gateway_id:
            return {"id": name, "address": self.gateway.get("address"), "local": True}
        for peer in self.gateway.get("peers") or []:
            peer_id = str(peer.get("id") or peer.get("gateway_id") or "")
            if peer_id and peer_id == name:
                return {"id": name, "address": peer.get("address"),
                        "local": False, "peer": dict(peer)}
        raise InstructionError("gateway_unreachable",
                               f"gateway {name!r} is not known to {self.gateway_id!r}",
                               target_gateway=name,
                               known=[self.gateway_id] +
                                     [str(peer.get("id")) for peer in self.gateway.get("peers") or []])

    def _fingerprint(self, op: str, plan_id: Any, plan_sha256: Any, gateway: str,
                     payload: Mapping) -> str:
        material = {"op": op, "plan_id": str(plan_id or ""),
                    "plan_sha256": str(plan_sha256 or "").lower(),
                    "target_gateway": gateway, "payload": payload}
        return hashlib.sha256(canonical_bytes(material)).hexdigest()

    # -- plan resolution ------------------------------------------------

    def _resolve_plan(self, op: str, plan_id: Any, plan_sha256: Any) -> dict:
        text = str(plan_id or "").strip()
        if not text:
            raise InstructionError(PLAN_NOT_FOUND, "an instruction needs a plan_id")
        try:
            tree_fp, scope, digest = parse_plan_id(text)
        except PlanError:
            # A logical plan id (``<tree_fp>/<scope>``) means "the newest version";
            # an exact id (``<tree_fp>/<scope>/<sha[:16]>``) pins one version.
            parts = [part for part in text.split("/") if part]
            if len(parts) == 2:
                tree_fp, scope, digest = parts[0], parts[1], None
            else:
                raise InstructionError(PLAN_NOT_FOUND,
                                       f"plan_id {text!r} is not a plan id",
                                       plan_id=text) from None
        expected_scope = resolve_scope_from_op(op)
        if scope != expected_scope:
            raise InstructionError(PLAN_SCOPE_MISMATCH,
                                   f"plan {text!r} is scoped {scope!r}; {op} needs "
                                   f"{expected_scope!r}",
                                   plan_id=text, scope=scope, expected=expected_scope)
        try:
            record = self.plans.get(tree_fp, scope, digest, include_stale=True)
        except PlanError as error:
            raise InstructionError(self._plan_code(error.code), error.message,
                                   **error.details) from None
        pinned = str(plan_sha256 or "").strip().lower()
        if pinned:
            if len(pinned) != 64 or not re.fullmatch(r"[0-9a-f]{64}", pinned):
                raise InstructionError(INSTRUCTION_INVALID,
                                       "plan_sha256 must be a full lowercase sha256",
                                       plan_sha256=pinned)
            if pinned != str(record.get("plan_sha256") or "").lower():
                raise InstructionError(PLAN_SHA_MISMATCH,
                                       "the plan content does not match the pinned sha256",
                                       plan_id=record.get("plan_id"),
                                       expected=pinned,
                                       actual=record.get("plan_sha256"))
        if record.get("revoked_at"):
            raise InstructionError(PLAN_NOT_FOUND, "the plan has been revoked",
                                   plan_id=record.get("plan_id"),
                                   revoked_at=record.get("revoked_at"))
        if record.get("stale"):
            raise InstructionError(PLAN_STALE, "the plan has expired; publish it again",
                                   plan_id=record.get("plan_id"),
                                   expires_at=record.get("expires_at"))
        return record

    @staticmethod
    def _plan_code(code: str) -> str:
        return {
            PLAN_STALE: PLAN_STALE,
            PLAN_SHA_MISMATCH: PLAN_SHA_MISMATCH,
            PLAN_REVOKED: PLAN_NOT_FOUND,
            PLAN_INVALID: PLAN_NOT_FOUND,
            PLAN_NOT_FOUND: PLAN_NOT_FOUND,
        }.get(code, PLAN_NOT_FOUND)

    # -- routing and execution ------------------------------------------

    def _route_and_respond(self, op: str, record: Mapping, payload: Mapping,
                           target: Mapping, *, requested_by: str | None) -> dict:
        if not target["local"]:
            return self._respond_peer(op, record, payload, target,
                                        requested_by=requested_by)
        # The plan carries the declarative content; the instruction payload may
        # add per-issue values and wins on conflicts.
        plan_payload = record.get("payload")
        effective = dict(plan_payload) if isinstance(plan_payload, Mapping) else {}
        effective.update(dict(payload))
        tree, slot = self._select(op, effective)
        request = {"op": op, "tree": tree, "slot": slot, "payload": effective,
                   "plan": dict(record), "plan_payload": record.get("payload"),
                   "target_gateway": dict(target), "requested_by": requested_by}
        result = self._execute(op, tree, request)
        if not isinstance(result, Mapping):
            raise InstructionError(INSTRUCTION_FAILED,
                                   f"{op} returned {type(result).__name__}, not an object")
        return self._response(op, record, target, tree, slot, dict(result))

    def _select(self, op: str, payload: Mapping) -> tuple[dict, dict | None]:
        # A tree is never a user-selectable target (it is the executor, chosen by
        # slot); and only packaging may pin a slot *version*.  Runtime requests
        # carry their version inside the capsule, so an attempted pin is refused
        # instead of being silently ignored.
        if payload.get("tree_fp") not in (None, ""):
            raise InstructionError(
                INSTRUCTION_INVALID,
                "a tree cannot be pinned; the gateway chooses the tree from its slot inventory",
                field="tree_fp",
            )
        if op != "capsule.pack" and payload.get("slot_version") not in (None, ""):
            raise InstructionError(
                INSTRUCTION_INVALID,
                "a runtime request cannot pin a slot version; the capsule carries it",
                field="slot_version",
            )
        try:
            if op == "capsule.run":
                return select_for_capsule(self.root, self._capsule_meta(payload)), None
            if op == "capsule.pack":
                tree = select_for_pack(self.root, payload.get("slot_version"),
                                       abi=payload.get("slot_abi"))
                slot = {"slot_abi": tree["slot_abi"], "slot_version": tree["slot_version"]}
                return tree, slot
            return select_for_asset(self.root), None
        except SlotSelectionError as error:
            raise InstructionError(error.code, error.message, **error.details) from None

    def _capsule_meta(self, payload: Mapping) -> Mapping:
        for name in ("capsule", "manifest", "slots", "required_slots"):
            value = payload.get(name)
            if value not in (None, "", [], {}):
                return value
        capsule_id = str(payload.get("capsule_id") or "").strip()
        if capsule_id:
            from .capsule.service import inspect_capsule

            try:
                report = inspect_capsule(capsule_id, store=self.capsule_store)
            except InstructionError:
                raise
            except Exception as error:  # a bad id/path is a protocol error
                raise InstructionError(
                    INSTRUCTION_INVALID,
                    f"cannot inspect capsule {capsule_id!r}: {error}",
                    capsule_id=capsule_id,
                ) from None
            manifest = report.get("manifest") if isinstance(report, Mapping) else None
            if isinstance(manifest, Mapping) and manifest.get("slots"):
                return manifest
            raise InstructionError(INSTRUCTION_INVALID,
                                   f"capsule {capsule_id!r} declares no slots",
                                   capsule_id=capsule_id)
        raise InstructionError(INSTRUCTION_INVALID,
                               "capsule.run needs payload.slots or payload.capsule_id")

    def _execute(self, op: str, tree: Mapping, request: Mapping) -> Mapping:
        if op == "capsule.run":
            handler = self.dispatch_fn or self._default_dispatch
        elif op == "capsule.pack":
            handler = self.pack_fn or self._default_pack
        else:
            handler = self.asset_fn or self._default_asset
        try:
            return handler(tree, request)
        except InstructionError:
            raise
        except Exception as error:  # execution errors become protocol errors
            code = _DISPATCH_CODES.get(getattr(error, "code", ""), INSTRUCTION_FAILED)
            details = dict(getattr(error, "details", {}) or {})
            if code == NO_CAPABLE_TREE:
                details.setdefault("available", available_by_abi(self.root))
            raise InstructionError(code, _message(error), **details) from None

    def _default_dispatch(self, tree: Mapping, request: Mapping) -> Mapping:
        from .dispatch import dispatch_capsule

        payload = request["payload"]
        capsule_id = str(payload.get("capsule_id") or "").strip()
        if not capsule_id:
            raise InstructionError(INSTRUCTION_INVALID,
                                   "capsule.run needs payload.capsule_id")
        answer = dispatch_capsule(
            self.root,
            capsule_id,
            target="self",
            selected_tree=dict(tree),
            required_slot_abi=(request["slot"] or {}).get("slot_abi"),
            required_slot_version=(request["slot"] or {}).get("slot_version"),
            execute=bool(payload.get("execute", True)),
            pool=self.pool,
            run_id=payload.get("run_id"),
            requested_by=request.get("requested_by"),
        )
        run = answer.get("run") if isinstance(answer, Mapping) else None
        if not isinstance(run, Mapping):
            raise InstructionError(INSTRUCTION_FAILED, "the dispatcher returned no run")
        run_id = str(run.get("run_id") or "")
        return {"run_id": run_id,
                "status": run.get("status"),
                "tree_fp": str((answer.get("tree") or {}).get("tree_fp")
                               or tree["tree_fp"]),
                "result_ref": f"runs/{run_id}" if run_id else "runs"}

    def _default_pack(self, tree: Mapping, request: Mapping) -> Mapping:
        from .capsule.service import build_capsule

        payload = request["payload"]
        source = payload.get("source") or payload.get("path")
        if source in (None, ""):
            raise InstructionError(INSTRUCTION_INVALID,
                                   "capsule.pack needs payload.source")
        options = payload.get("options") or {}
        if not isinstance(options, Mapping):
            raise InstructionError(INSTRUCTION_INVALID, "payload.options must be an object")
        try:
            built = build_capsule(source, store=self.capsule_store, **dict(options))
        except TypeError as error:
            raise InstructionError(INSTRUCTION_INVALID,
                                   f"capsule.pack options were rejected: {error}") from None
        capsule_id = str(built.get("capsule_id") or "")
        return {"capsule_id": capsule_id,
                "plan_sha256": built.get("plan_sha256"),
                "tree_fp": str(tree["tree_fp"]),
                "result_ref": capsule_id or "capsules"}

    def _default_asset(self, tree: Mapping, request: Mapping) -> Mapping:
        payload = request["payload"]
        if request["op"] == "asset.query":
            from .assets.store import AssetStore

            index = AssetStore(self.asset_store).load_index()
            entries = index.get("entries") if isinstance(index, Mapping) else None
            rows = list(entries.values()) if isinstance(entries, Mapping) else []
            wanted = str(payload.get("sha256") or payload.get("asset_id")
                         or payload.get("id") or "")
            if wanted:
                rows = [row for row in rows
                        if isinstance(row, Mapping)
                        and wanted in {str(row.get("sha256") or ""),
                                       str(row.get("id") or ""),
                                       str(row.get("key") or "")}]
            return {"assets": rows[:200], "count": len(rows), "result_ref": "assets/index"}
        from .assets.install import install_plan

        options = payload.get("options") or {}
        if not isinstance(options, Mapping):
            raise InstructionError(INSTRUCTION_INVALID, "payload.options must be an object")
        try:
            report = install_plan(request["plan_payload"], self.asset_store, **dict(options))
        except Exception as error:  # AssetError and transport failures alike
            raise InstructionError(INSTALL_FAILED, _message(error),
                                   **dict(getattr(error, "details", {}) or {})) from None
        plan_id = str(report.get("plan_id") or request["plan"].get("plan_id") or "")
        return {"plan_id": plan_id,
                "installed": len(report.get("installed") or []),
                "skipped": len(report.get("skipped") or []),
                "failures": len(report.get("failures") or []),
                "tree_fp": str(tree["tree_fp"]),
                "result_ref": f"assets/{plan_id}" if plan_id else "assets"}

    # -- peer gateway ---------------------------------------------------

    def _respond_peer(self, op: str, record: Mapping, payload: Mapping,
                        target: Mapping, *, requested_by: str | None) -> dict:
        instruction = {
            "schema": INSTRUCTION_SCHEMA, "op": op,
            "plan_id": record.get("plan_id"), "plan_sha256": record.get("plan_sha256"),
            "target_gateway": None, "payload": dict(payload),
            "requested_by": requested_by,
        }
        known = [self.gateway_id]
        for peer in self.gateway.get("peers") or []:
            name = str(peer.get("id") or peer.get("gateway_id") or "").strip()
            if name:
                known.append(name)
        try:
            answer = forward_instruction(
                dict(target, known=known), instruction,
                factory=self.remote_fn, manager=self.manager)
        except GatewayTransportError as error:
            details = {"target_gateway": target["id"], "known": known}
            if target.get("address"):
                details["address"] = target["address"]
            details.update(error.details)
            raise InstructionError("gateway_unreachable", error.message, **details) from None
        response = dict(answer)
        response.setdefault("schema", INSTRUCTION_SCHEMA)
        response["gateway"] = target["id"]
        response["plan_id"] = record.get("plan_id")
        response["plan_sha256"] = record.get("plan_sha256")
        response["op"] = op
        return response

    def _response(self, op: str, record: Mapping, target: Mapping, tree: Mapping,
                  slot: Mapping | None, result: Mapping) -> dict:
        response = {
            "schema": INSTRUCTION_SCHEMA,
            "status": "ok",
            "instruction_id": f"ins-{secrets.token_hex(8)}",
            "op": op,
            "plan_id": record.get("plan_id"),
            "plan_sha256": record.get("plan_sha256"),
            "gateway": target["id"],
            "tree_fp": str(result.get("tree_fp") or tree.get("tree_fp") or ""),
            "slot": ({"slot_abi": slot.get("slot_abi"),
                      "slot_version": slot.get("slot_version")} if slot else None),
            "result_ref": str(result.get("result_ref") or ""),
            "issued_at": _iso(self.clock()),
        }
        if slot is None and tree.get("slots"):
            response["slots"] = list(tree["slots"])
        inline = {key: value for key, value in result.items() if key != "result_ref"}
        encoded = canonical_bytes(inline)
        if len(encoded) <= INLINE_RESULT_BYTES:
            response["result"] = inline
        else:
            response["result_omitted"] = True
            response["result_bytes"] = len(encoded)
        return response

    @staticmethod
    def _error_response(error: InstructionError) -> dict:
        return {"schema": INSTRUCTION_SCHEMA, "status": "error",
                "error": error.as_error()}

    def _idempotency_path(self, key: str) -> Path:
        return self.instructions_root / f"{key}.json"

    def _idempotent_get(self, key: str, fingerprint: str) -> dict | None:
        path = self._idempotency_path(key)
        if not path.is_file():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(record, Mapping):
            return None
        expires = _as_datetime(record.get("expires_at"))
        if expires is not None and expires <= self.clock():
            return None
        if str(record.get("fingerprint") or "") != fingerprint:
            raise InstructionError(
                "idempotency_conflict",
                "the idempotency_key was already used for a different instruction",
                idempotency_key=key,
                issued_at=record.get("issued_at"),
                plan_id=(record.get("response") or {}).get("plan_id"),
                op=(record.get("response") or {}).get("op"))
        response = record.get("response")
        return dict(response) if isinstance(response, Mapping) else None

    def _idempotent_put(self, key: str, fingerprint: str, response: Mapping, op: str,
                        plan_id: Any, plan_sha256: Any, gateway: str,
                        payload: Mapping) -> None:
        now = self.clock()
        document = {
            "schema": INSTRUCTION_SCHEMA,
            "idempotency_key": key,
            "fingerprint": fingerprint,
            "issued_at": _iso(now),
            "expires_at": _iso(now + timedelta(seconds=self.idempotency_ttl_seconds)),
            "request": {"op": op, "plan_id": str(plan_id or ""),
                        "plan_sha256": str(plan_sha256 or "").lower(),
                        "target_gateway": gateway, "payload": dict(payload)},
            "response": dict(response),
        }
        self.instructions_root.mkdir(parents=True, exist_ok=True)
        atomic_json(self._idempotency_path(key), document)


def issue(root: str | Path, op: str, plan_id: str, plan_sha256: str | None = None,
          **options: Any) -> dict:
    """Module-level convenience for CLIs and the HTTP adapter."""
    gateway = options.pop("gateway", None)
    return InstructionService(root, gateway).issue(op, plan_id, plan_sha256, **options)


__all__ = [
    "IDEMPOTENCY_TTL_SECONDS",
    "INLINE_RESULT_BYTES",
    "INSTRUCTION_SCHEMA",
    "InstructionError",
    "InstructionService",
    "MAX_PAYLOAD_BYTES",
    "OPS",
    "WRITE_OPS",
    "issue",
]

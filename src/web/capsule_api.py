"""Local capsule endpoints.

Thin HTTP adapter over :class:`operon.capsule.service.CapsuleService`.  The
service owns every rule; this module only maps payloads and errors.  A run and a
pack leave through :class:`operon.instruction.InstructionService`: the adapter
publishes an ephemeral plan when the caller sends none and issues exactly one
``capsule.run``/``capsule.pack`` instruction, so no HTTP handler dispatches a
capsule itself.  ``execute`` keeps its meaning (off = prepare the run only).

"""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from operon.capsule.errors import CapsuleError
from operon.capsule.service import CapsuleService
from operon.instruction import InstructionError, InstructionService
from operon.plan_store import PlanStore
from operon.slot_select import select_for_capsule, select_for_pack

READ_ERRORS = {
    "capsule_not_found": 404,
    "capsule_id_invalid": 422,
    "capsule_archive_invalid": 422,
    "capsule_archive_too_large": 413,
    "capsule_identity_mismatch": 409,
    "capsule_manifest_invalid": 422,
    "capsule_manifest_path_traversal": 409,
    "capsule_plan_path_invalid": 409,
    "plan_not_ready": 409,
    "graph_binding_required": 409,
    "graph_sha256_mismatch": 409,
    "library_missing": 409,
    "library_not_installed": 409,
    "version_mismatch": 409,
    "capsule_has_results": 409,
}


def _capsule_service(application) -> CapsuleService:
    existing = getattr(application, "capsules", None)
    if isinstance(existing, CapsuleService):
        return existing
    directory = Path(getattr(application.service, "directory", application.service.root))
    service = CapsuleService(directory / "capsules", library_check=_library_check(application))
    application.capsules = service
    return service


def _library_check(application):
    """Version-aware local library inventory; the service caches nothing."""

    def check(operators) -> dict:
        try:
            state = application.service.plugins.state()
            names = {str(item.get("id")) for item in state.get("descriptors") or []
                     if isinstance(item, dict) and item.get("kind") == "operator"}
            names.update(str(item.get("name")) for item in state.get("packages") or []
                         if isinstance(item, dict) and item.get("name"))
        except Exception:  # noqa: BLE001 - absent inventory is reported, not faked
            return {"ok": True, "detail": "library inventory unavailable; capsule checked without library binding verification"}
        missing = sorted(name for name in operators if name not in names)
        return {"ok": not missing, "missing": missing,
                "detail": "all bound operators are installed" if not missing else "missing operators: " + ", ".join(missing)}

    return check


def _error(exc: CapsuleError) -> HTTPException:
    return HTTPException(READ_ERRORS.get(exc.code, 422), {"code": exc.code, "message": exc.message})


#: HTTP status per instruction error code (INSTRUCTION-v1 §7).
INSTRUCTION_ERRORS = {
    "instruction_invalid": 422,
    "instruction_failed": 422,
    "instruction_payload_too_large": 422,
    "operation_unknown": 422,
    "plan_scope_mismatch": 422,
    "pool_unavailable": 422,
    "idempotency_conflict": 409,
    "plan_sha_mismatch": 409,
    "plan_stale": 409,
    "plan_revoked": 409,
    "gateway_unreachable": 404,
    "no_capable_tree": 404,
    "plan_not_found": 404,
    "tree_unknown": 404,
}

#: Ephemeral plans published for a request that brings none.
CAPSULE_PLAN_TTL_SECONDS = 300


def _instruction_service(application) -> InstructionService:
    """One instruction service per application, on the pool's own root."""

    existing = getattr(application, "instructions", None)
    if isinstance(existing, InstructionService):
        return existing
    capsules = _capsule_service(application)
    service = InstructionService(
        Path(application.service.root),
        gateway=getattr(application.service, "gateway", None),
        capsule_store=capsules.root,
        manager=getattr(application.service, "remotes", None),
        pool=capsules,
    )
    application.instructions = service
    return service


def _instruction_reply(exc: InstructionError) -> JSONResponse:
    body = dict(exc.details or {})
    body.update({"code": exc.code, "message": exc.message})
    return JSONResponse(body, status_code=INSTRUCTION_ERRORS.get(exc.code, 422))


def _publish_run_plan(instructions: InstructionService, capsule: CapsuleService,
                      capsule_id: str) -> dict:
    """A short-lived capsule-run plan owned by the tree that will execute it."""

    report = capsule.inspect(capsule_id)
    manifest = report.get("manifest") if isinstance(report, dict) else None
    if not isinstance(manifest, dict):
        raise InstructionError("instruction_invalid",
                               f"capsule {capsule_id!r} carries no manifest",
                               capsule_id=capsule_id)
    tree = select_for_capsule(instructions.root, manifest)
    body = {"capsule_id": capsule_id,
            "slots": manifest.get("required_slots") or manifest.get("slots") or []}
    return PlanStore(instructions.root).publish(
        tree["tree_fp"], "capsule-run", body,
        created_by=tree["tree_fp"], ttl_seconds=CAPSULE_PLAN_TTL_SECONDS)


def _publish_pack_plan(instructions: InstructionService, payload: dict,
                       slot_version: str | None, slot_abi: str | None) -> dict:
    """A short-lived capsule-init plan; packaging may pin a slot version."""

    tree = select_for_pack(instructions.root, slot_version, abi=slot_abi)
    body = dict(payload)
    if slot_version not in (None, ""):
        body["slot_version"] = str(slot_version)
    if slot_abi not in (None, ""):
        body["slot_abi"] = str(slot_abi)
    return PlanStore(instructions.root).publish(
        tree["tree_fp"], "capsule-init", body,
        created_by=tree["tree_fp"], ttl_seconds=CAPSULE_PLAN_TTL_SECONDS)


def mount_capsules(app, application, bridge):
    @app.exception_handler(CapsuleError)
    async def capsule_error(request: Request, exc: CapsuleError):
        payload = {"code": exc.code, "message": exc.message}
        return JSONResponse(payload, status_code=READ_ERRORS.get(exc.code, 422))

    @app.exception_handler(InstructionError)
    async def instruction_error(request: Request, exc: InstructionError):
        return _instruction_reply(exc)

    def actor(request: Request, scope: str) -> str:
        return bridge.actor(request, scope)

    def service() -> CapsuleService:
        return _capsule_service(application)

    def call(scope: str, request: Request, function, *args, **kwargs):
        actor(request, scope)
        return asyncio.to_thread(function, *args, **kwargs)

    def body(payload: dict | None) -> dict:
        return payload if isinstance(payload, dict) else {}

    @app.get("/api/v1/capsules")
    async def list_capsules(request: Request):
        actor(request, "context")
        return {"capsules": await asyncio.to_thread(service().list)}

    @app.post("/api/v1/capsules", response_model=None)
    async def build_capsule(request: Request, payload: dict | None = None):
        data = body(payload)
        source = data.get("source")
        if not isinstance(source, str) or not source:
            raise HTTPException(422, {"code": "capsule_build_request_invalid", "message": "source directory is required"})
        # Packaging pins at most a slot version; a tree is the executor and is
        # never a user-selectable target (INSTRUCTION-v1 §3).
        if data.get("tree") not in (None, "") or data.get("tree_fp") not in (None, ""):
            raise InstructionError(
                "instruction_invalid",
                "a tree cannot be pinned; packaging pins a slot version, never a tree",
                field="tree")
        actor(request, "edit")
        instructions = _instruction_service(application)
        options = {key: data[key] for key in
                   ("results", "overlay_dir", "overlay", "created_by") if key in data}
        plan_payload = {"source": source, "options": options}
        try:
            record = await asyncio.to_thread(
                _publish_pack_plan, instructions, plan_payload,
                data.get("slot_version"), data.get("slot_abi"))
            response = await asyncio.to_thread(
                instructions.issue, "capsule.pack", str(record["plan_id"]),
                payload=plan_payload, requested_by=data.get("created_by"))
        except InstructionError:
            raise
        result = dict(response.get("result") or {})
        result.update({"built": True, "instruction_id": response.get("instruction_id")})
        return result

    @app.post("/api/v1/capsules/import")
    async def import_capsule(request: Request, payload: dict | None = None):
        data = body(payload)
        archive = data.get("archive")
        if not isinstance(archive, str) or not archive:
            raise HTTPException(422, {"code": "capsule_archive_invalid", "message": "archive path is required"})
        actor(request, "edit")
        result = await asyncio.to_thread(
            service().import_archive,
            archive,
            created_by=data.get("created_by"),
            source_name=data.get("source_name"),
        )
        return {**result, "imported": True}

    @app.get("/api/v1/capsules/{capsule_id}")
    async def inspect_capsule(capsule_id: str, request: Request):
        actor(request, "context")
        return await asyncio.to_thread(service().inspect, capsule_id)

    @app.get("/api/v1/capsules/{capsule_id}/open")
    async def open_capsule(capsule_id: str, request: Request):
        actor(request, "context")
        return await asyncio.to_thread(service().open_preview, capsule_id)

    @app.get("/api/v1/capsules/{capsule_id}/asset-plan")
    async def capsule_asset_plan(capsule_id: str, request: Request):
        actor(request, "context")
        try:
            return await asyncio.to_thread(service().asset_plan, capsule_id)
        except CapsuleError as exc:
            raise _error(exc) from exc

    @app.get("/api/v1/capsules/{capsule_id}/identity")
    async def capsule_identity(capsule_id: str, request: Request):
        actor(request, "context")
        try:
            view = await asyncio.to_thread(service().inspect, capsule_id)
        except CapsuleError as exc:
            raise _error(exc) from exc
        return {"capsule_id": capsule_id, "identity": view.get("identity"),
                "plan_sha256": view.get("plan_sha256"),
                "manifest_sha256": view.get("manifest_sha256"),
                "valid": bool(view.get("valid"))}

    @app.get("/api/v1/capsules/{capsule_id}/library")
    async def capsule_library(capsule_id: str, request: Request):
        from operon.capsule.service import library_check_for

        actor(request, "context")
        try:
            await asyncio.to_thread(service().inspect, capsule_id)
        except CapsuleError as exc:
            raise _error(exc) from exc
        check = library_check_for(application)
        if check is None:
            raise HTTPException(409, {"code": "library_missing",
                                      "message": "no local operator library is installed"})
        operators = sorted(
            item.name for item in (service().plan_root(capsule_id) / "operators").glob("*")
            if item.is_dir()
        )
        return {"capsule_id": capsule_id, "operators": operators,
                "result": dict(check(operators)) if operators else {}}

    @app.post("/api/v1/capsules/{capsule_id}/export")
    async def export_capsule(capsule_id: str, request: Request, payload: dict | None = None):
        data = body(payload)
        actor(request, "edit")
        return await asyncio.to_thread(service().export, capsule_id, data.get("destination"))

    @app.get("/api/v1/capsules/{capsule_id}/archive")
    async def download_archive(capsule_id: str, request: Request):
        actor(request, "context")
        exported = await asyncio.to_thread(service().export, capsule_id)
        path = Path(exported["archive"])
        return FileResponse(path, media_type="application/zip", filename=path.name,
                            headers={"x-operon-archive-sha256": exported["sha256"]})

    @app.post("/api/v1/capsules/{capsule_id}/accept")
    async def accept_capsule(capsule_id: str, request: Request, payload: dict | None = None):
        data = body(payload)
        actor(request, "edit")
        return await asyncio.to_thread(service().accept, capsule_id,
                                       accepted_by=data.get("accepted_by"), note=data.get("note"))

    @app.post("/api/v1/capsules/{capsule_id}/reject")
    async def reject_capsule(capsule_id: str, request: Request, payload: dict | None = None):
        data = body(payload)
        actor(request, "edit")
        return await asyncio.to_thread(service().reject, capsule_id,
                                       rejected_by=data.get("rejected_by"), reason=str(data.get("reason") or ""))

    @app.post("/api/v1/capsules/{capsule_id}/repack")
    async def repack_capsule(capsule_id: str, request: Request, payload: dict | None = None):
        data = body(payload)
        actor(request, "edit")
        return await asyncio.to_thread(
            service().repack,
            capsule_id,
            keep_results=bool(data.get("keep_results", False)),
            overlay=data.get("overlay"),
            overlay_dir=data.get("overlay_dir"),
            created_by=data.get("created_by"),
        )

    @app.post("/api/v1/capsules/{capsule_id}/run")
    async def run_capsule(capsule_id: str, request: Request, payload: dict | None = None):
        data = body(payload)
        actor(request, "run")
        mode = str(data.get("mode") or "local")
        if mode == "remote":
            from operon.remote_ops import ManagerTransport, RemoteOps

            key = str(data.get("connection") or "")
            if not key:
                raise HTTPException(422, {"code": "remote_not_connected", "message": "connection key is required"})
            manager = getattr(application.service, "remotes", None)
            if manager is None:
                raise HTTPException(409, {"code": "remote_not_connected", "message": "no remote manager is configured"})
            runtime = getattr(app.state, "remote_runtime", None)
            ops = RemoteOps(ManagerTransport(manager, key), key=key, capsule_service=service(),
                            ledger=getattr(runtime, "ledger", None))
            try:
                plan = service().asset_plan(capsule_id)
            except CapsuleError:
                plan = None
            return await asyncio.to_thread(
                ops.submit_capsule,
                capsule_id,
                plan=plan,
                plan_id=str(data.get("plan_id") or ""),
                wait=bool(data.get("wait", True)),
            )
        # Every capsule run is one instruction: a plan the caller pins, or an
        # ephemeral capsule-run plan this gateway publishes first.  The service
        # routes it to the tree its slots require and the default dispatcher
        # hands it to the running pool, never to a process of its own, so the
        # tree is never selected twice.
        instructions = _instruction_service(application)
        plan_id = str(data.get("plan_id") or "").strip()
        plan_sha256 = str(data.get("plan_sha256") or "").strip() or None
        try:
            if not plan_id:
                record = await asyncio.to_thread(
                    _publish_run_plan, instructions, service(), capsule_id)
                plan_id = str(record["plan_id"])
            target = str(data.get("target") or "").strip()
            target_gateway = None if target in ("", "self", "local", "current") else target
            instruction_payload = {"capsule_id": capsule_id,
                                   "execute": bool(data.get("execute", False))}
            if data.get("run_id"):
                instruction_payload["run_id"] = data["run_id"]
            response = await asyncio.to_thread(
                instructions.issue, "capsule.run", plan_id, plan_sha256,
                target_gateway=target_gateway,
                payload=instruction_payload,
                requested_by=data.get("requested_by"))
        except InstructionError:
            raise
        result = response.get("result")
        if not isinstance(result, dict):
            raise HTTPException(422, {"code": "instruction_failed",
                                      "message": "the instruction carries no inline run result",
                                      "instruction_id": response.get("instruction_id")})
        answer = dict(result)
        answer["instruction_id"] = response.get("instruction_id")
        answer["result_ref"] = response.get("result_ref")
        return answer

    @app.delete("/api/v1/capsules/{capsule_id}")
    async def remove_capsule(capsule_id: str, request: Request, force: bool = False):
        actor(request, "edit")
        return await asyncio.to_thread(service().remove, capsule_id, force=force)

"""Read local historical capsule metadata without opening an execution path."""

from pathlib import Path

from fastapi import HTTPException, Request

from operon.capsule.cli import history
from operon.capsule.errors import CapsuleError
from operon.capsule.service import CapsuleService, library_check_for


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


def mount_capsules(app, application, bridge):
    def read(request, action, capsule_id=None):
        bridge.actor(request, "context")
        existing = getattr(application, "capsules", None)
        if isinstance(existing, CapsuleService):
            store = existing.root
        else:
            service = application.service
            store = Path(getattr(service, "directory", None) or service.root) / "capsules"
        try:
            return history(store, action, capsule_id)
        except CapsuleError as exc:
            status = 422 if exc.code == "capsule_id_invalid" else 404
            raise HTTPException(status, {"code": exc.code, "message": exc.message}) from None

    @app.get("/api/v1/capsules")
    def list_capsules(request: Request):
        return {"capsules": read(request, "list")}

    @app.get("/api/v1/capsules/{capsule_id}")
    @app.get("/api/v1/capsules/{capsule_id}/open")
    @app.get("/api/v1/capsules/{capsule_id}/identity")
    def inspect_capsule(capsule_id: str, request: Request):
        return read(request, "show", capsule_id)

    @app.get("/api/v1/capsules/{capsule_id}/asset-plan")
    def capsule_asset_plan(capsule_id: str, request: Request):
        return read(request, "asset-plan", capsule_id)

    @app.get("/api/v1/capsules/{capsule_id}/library")
    def capsule_library(capsule_id: str, request: Request):
        operators = read(request, "library", capsule_id)
        check = library_check_for(application)
        if check is None:
            raise HTTPException(409, {"code": "library_missing", "message": "No local inventory available"})
        return {"capsule_id": capsule_id, "operators": operators, "result": check(operators)}

"""Read local historical capsule metadata without opening an execution path."""

from pathlib import Path

from fastapi import HTTPException, Request

from operonsi.capsule.cli import history
from operonsi.capsule.errors import CapsuleError
from operonsi.capsule.service import CapsuleService, library_check_for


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

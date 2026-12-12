"""Remote plan and capsule endpoints.

The host sends a plan document and hashes; the peer downloads planned assets
itself and the host only reads receipts and status.  Nothing here browses or
reads remote files.  Local file browsing stays in the local endpoints.
"""

from __future__ import annotations

import asyncio

from fastapi import HTTPException, Request

from operon.remote_ops import RemoteOps, RemoteOpsError

STATUS = {
    "remote_not_connected": 409,
    "remote_permission_denied": 403,
    "remote_conflict": 409,
    "remote_plan_invalid": 422,
    "remote_assets_not_ready": 409,
    "remote_capsule_refused": 409,
    "remote_step_failed": 502,
    "remote_timeout": 504,
    "archive_too_large": 413,
    "capsule_return_invalid": 409,
    "capsule_return_missing": 409,
}


def _manager(application):
    from .remote_service import RemoteManager

    service = application.service
    manager = getattr(service, "remotes", None)
    if manager is None:
        manager = RemoteManager(service)
        service.remotes = manager
    return manager


def _raise(exc: RemoteOpsError) -> None:
    raise HTTPException(STATUS.get(exc.code, 409), exc.to_dict())


def mount_remote_capsules(app, application, bridge):
    def actor(request: Request, scope: str) -> str:
        return bridge.actor(request, scope)

    def _capsules(application):
        from .capsule_api import _capsule_service

        return _capsule_service(application)

    def ops(key: str) -> RemoteOps:
        if not key:
            raise HTTPException(422, {"code": "remote_not_connected", "message": "connection key is required"})
        from operon.remote_ops import ManagerTransport

        runtime = getattr(app.state, "remote_runtime", None)
        return RemoteOps(ManagerTransport(_manager(application), key), key=key,
                         capsule_service=_capsules(application),
                         ledger=getattr(runtime, "ledger", None))

    async def run(scope: str, request: Request, key: str, function, *args, **kwargs):
        actor(request, scope)
        try:
            return await asyncio.to_thread(function, *args, **kwargs)
        except RemoteOpsError as exc:
            _raise(exc)

    @app.get("/api/v1/connections")
    async def connections(request: Request):
        actor(request, "context")
        return _manager(application).status()

    @app.post("/api/v1/connections/{key}/connect")
    async def connect(key: str, request: Request, payload: dict | None = None):
        actor(request, "edit")
        data = payload or {}
        credentials = {name: str(data[name]) for name in ("password", "passphrase") if data.get(name)}
        try:
            return await asyncio.to_thread(_manager(application).connect, key, credentials)
        except Exception as exc:  # noqa: BLE001 - remote errors carry stable codes
            code = getattr(exc, "code", "remote_step_failed")
            raise HTTPException(STATUS.get(code, 422), {"code": code, "message": str(exc)}) from exc

    @app.post("/api/v1/connections/{key}/test")
    async def test(key: str, request: Request, payload: dict | None = None):
        return await run("context", request, key, ops(key).test, attempts=int((payload or {}).get("attempts", 1)))

    @app.get("/api/v1/connections/{key}/roots")
    async def roots(key: str, request: Request):
        return await run("context", request, key, ops(key).roots)

    @app.post("/api/v1/connections/{key}/reconnect")
    async def reconnect(key: str, request: Request, payload: dict | None = None):
        return await run("run", request, key, ops(key).reconnect, attempts=int((payload or {}).get("attempts", 3)))

    @app.post("/api/v1/remote/plans")
    async def upload_plan(request: Request, payload: dict | None = None):
        data = payload or {}
        key = str(data.get("connection") or "")
        plan = data.get("plan")
        if not isinstance(plan, dict):
            raise HTTPException(422, {"code": "remote_plan_invalid", "message": "plan document is required"})
        return await run("edit", request, key, ops(key).upload_plan, plan,
                         capsule_id=str(data.get("capsule_id") or ""))

    @app.get("/api/v1/remote/plans/{plan_id}")
    async def plan_status(plan_id: str, request: Request, connection: str = ""):
        value = await run("context", request, connection, ops(connection).check_assets, plan_id)
        return {"plan_id": plan_id, "connection": connection, **value}

    @app.post("/api/v1/remote/plans/{plan_id}/check")
    async def check_assets(plan_id: str, request: Request, payload: dict | None = None):
        key = str((payload or {}).get("connection") or "")
        return await run("context", request, key, ops(key).check_assets, plan_id)

    @app.post("/api/v1/remote/plans/{plan_id}/download")
    async def download_assets(plan_id: str, request: Request, payload: dict | None = None):
        data = payload or {}
        key = str(data.get("connection") or "")
        return await run("run", request, key, ops(key).fetch_assets, plan_id, wait=bool(data.get("wait", True)))

    @app.get("/api/v1/remote/plans/{plan_id}/environment")
    async def plan_environment(plan_id: str, request: Request, connection: str = ""):
        return await run("context", request, connection, ops(connection).environment, plan_id)

    @app.post("/api/v1/remote/capsules")
    async def submit_capsule(request: Request, payload: dict | None = None):
        data = payload or {}
        key = str(data.get("connection") or "")
        source = data.get("source") or data.get("capsule_id")
        if not isinstance(source, str) or not source:
            raise HTTPException(422, {"code": "remote_plan_invalid", "message": "capsule id or archive path is required"})
        plan = data.get("plan") if isinstance(data.get("plan"), dict) else None
        return await run("run", request, key, ops(key).submit_capsule, source,
                         plan=plan, plan_id=str(data.get("plan_id") or ""), wait=bool(data.get("wait", True)),
                         fetch=bool(data.get("fetch", True)),
                         download_dir=str(data.get("download_dir") or "") or None)

    @app.post("/api/v1/remote/capsules/{capsule_id}/fetch")
    async def capsule_fetch(capsule_id: str, request: Request, payload: dict | None = None):
        """Pull the result capsule a peer already ran and import it as returned."""
        data = payload or {}
        key = str(data.get("connection") or "")
        return await run("run", request, key, ops(key).fetch_capsule, capsule_id,
                         run_id=str(data.get("run_id") or ""),
                         download_dir=str(data.get("download_dir") or "") or None)

    @app.get("/api/v1/remote/capsules/{job_id}/receipt")
    async def capsule_receipt(job_id: str, request: Request, connection: str = ""):
        return await run("context", request, connection, ops(connection).receipt, job_id)

    @app.get("/api/v1/remote/capsules/{job_id}")
    async def capsule_status(job_id: str, request: Request, connection: str = ""):
        return await run("context", request, connection, ops(connection).receipt, job_id)

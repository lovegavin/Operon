"""Read published assets and manage stored publications under docs/protocol/asset-plan.md."""

from __future__ import annotations

import asyncio
import hmac
from pathlib import Path
from typing import Any, Mapping

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from operonsi.assets.inspection import saved_match
from operonsi.assets.install import readiness_report
from operonsi.assets.plan import (
    AssetError,
    list_plans,
    plan_path,
    remove_plan,
    require_current_plan,
    resolve_plan,
    validate_plan,
)


def _assets_root(service) -> Path:
    return Path(service.plugins.directory)


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content={"error": {"code": code, "message": message}})


def _identity(request: Request) -> str:
    """Return the caller identity, raising 403 when a read is not authorized."""

    bridge = getattr(request.app.state, "bridge", None)
    if bridge is not None:
        return bridge.actor(request, "context")
    token = getattr(request.app.state, "token", None)
    presented = request.headers.get("x-studio-token", "")
    if token and hmac.compare_digest(presented, token):
        return "user"
    return "local"


def _require_management(request: Request, *, inspect_only=False) -> str:
    bridge = getattr(request.app.state, "bridge", None)
    if bridge is not None:
        if inspect_only:
            try:
                return bridge.actor(request, "context")
            except HTTPException:
                pass
        return bridge.actor(request, "plugins")
    identity = _identity(request)
    if identity != "user":
        raise HTTPException(403, "Asset plan management requires permission")
    return identity


def _published(root: Path, identifier: str, *, inspect_only=False):
    record = saved_match(root, identifier)
    plan = record[1] if record else resolve_plan(root, identifier)
    if not inspect_only:
        try:
            require_current_plan(plan)
        except AssetError as error:
            raise HTTPException(409, error.message) from error
    return plan


def _incomplete(plan: Mapping[str, Any]) -> str | None:
    """Return an incompleteness reason for a plan that declares missing assets."""

    requires = plan.get("requires") or ()
    if not plan.get("entries") and requires:
        return ("plan declares assets but ships no entries: " + ", ".join(map(str, requires)))
    return None


def _plan_file(root: Path, plan: Mapping[str, Any]) -> Path:
    """Return the file a published plan was loaded from (prefix or legacy id name)."""

    plan_id = str(plan.get("plan_id") or "")
    if not plan_id:
        return plan_path(root, "0" * 64)
    for directory in (root / "asset-plans", root / "plans"):
        if not directory.is_dir():
            continue
        for candidate in sorted(directory.glob("*.json")):
            name = candidate.name
            if (name == f"{plan_id}.json"
                    or name.endswith(f"-{plan_id[:16]}.json")
                    or name.endswith(f"-{plan_id[:12]}.json")):
                return candidate
    return plan_path(root, plan_id)


def _summary(plan: dict, path: Path) -> dict:
    origin = plan.get("origin") if isinstance(plan.get("origin"), Mapping) else {}
    source = plan.get("source") if isinstance(plan.get("source"), Mapping) else {}
    return {
        "plan_id": plan.get("plan_id"),
        "path": str(path),
        "name": origin.get("name") or source.get("operator") or source.get("type"),
        "kind": origin.get("kind") or source.get("type"),
        "source": source.get("type"),
        "entries": len(plan.get("entries") or ()),
        "operators": len(plan.get("operators") or {}),
        "bytes_total": plan.get("bytes_total"),
        "created_at": plan.get("created_at"),
        "origin": dict(origin) or None,
    }


def mount_asset_plans(app, service):
    @app.get("/api/v1/assets/plans")
    async def list_asset_plans_route(request: Request):
        _identity(request)
        root = _assets_root(service)

        def read():
            summaries = [_summary(plan, _plan_file(root, plan))
                         for plan in list_plans(root)]
            summaries.sort(key=lambda item: (item["created_at"] or "", item["plan_id"] or ""))
            return {"plans": summaries, "count": len(summaries)}

        return await asyncio.to_thread(read)

    @app.post("/api/v1/assets/plans/preflight")
    async def preflight_asset_plan_route(request: Request, payload: dict):
        _identity(request)
        plan = payload.get("plan", payload)
        if not isinstance(plan, Mapping):
            return _error(422, "asset_schema_invalid", "请求体必须是计划 JSON 对象")
        try:
            checked = validate_plan(plan)
        except AssetError as error:
            return _error(422, error.code, str(error))
        reason = _incomplete(checked)
        if reason:
            return _error(422, "asset_plan_incomplete", reason)
        missing = []
        for entry in checked.get("entries") or ():
            if not entry.get("sources") and not entry.get("urls"):
                missing.append(entry.get("id"))
        return {"valid": True, "plan_id": checked["plan_id"],
                "entries": len(checked.get("entries") or ()),
                "missing": missing, "sources_declared": not missing}

    @app.get("/api/v1/assets/plans/{identifier}")
    async def show_asset_plan_route(request: Request, identifier: str):
        _identity(request)
        root = _assets_root(service)
        try:
            plan = await asyncio.to_thread(_published, root, identifier, inspect_only=True)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        path = _plan_file(root, plan)
        return {"plan": plan, "path": str(path), "summary": _summary(plan, path)}

    @app.post("/api/v1/assets/plans", include_in_schema=False)
    @app.patch("/api/v1/assets/plans/{identifier}", include_in_schema=False)
    @app.post("/api/v1/assets/plans/{identifier}/install", include_in_schema=False)
    async def retired_asset_plan_write(request: Request):
        _require_management(request)
        return _error(410, "asset_plan_read_only", "Use a frozen capsule or installed library for asset selection")

    @app.post("/api/v1/assets/plans/{identifier}/verify")
    async def verify_asset_plan_route(request: Request, identifier: str):
        _require_management(request, inspect_only=True)
        root = _assets_root(service)
        try:
            plan = await asyncio.to_thread(_published, root, identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        return await asyncio.to_thread(readiness_report, plan, root)

    @app.delete("/api/v1/assets/plans/{identifier}")
    async def delete_asset_plan_route(request: Request, identifier: str):
        _require_management(request)
        root = _assets_root(service)
        try:
            plan = await asyncio.to_thread(_published, root, identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        removed = await asyncio.to_thread(remove_plan, root, plan["plan_id"])
        if not removed:
            raise HTTPException(404, f"no published plan matches {identifier}")
        return {"removed": True, "plan_id": plan["plan_id"]}

    @app.get("/api/v1/assets/plans/{identifier}/status")
    async def asset_plan_status_route(request: Request, identifier: str,
                                      store: str | None = None):
        _identity(request)
        root = _assets_root(service)
        try:
            plan = await asyncio.to_thread(_published, root, identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        target = Path(store) if store else root
        return await asyncio.to_thread(readiness_report, plan, target)

    return app

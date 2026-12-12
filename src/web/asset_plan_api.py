"""HTTP access to published asset plans.

Plans steer native installs, so the studio and agent connections may read them
(list/detail); publishing and deleting are profile-owner actions and stay
unavailable to agent connections (which remain read-only for assets).  The CLI
keeps the full write surface (``operon assets plan ...``).
"""

from __future__ import annotations

import asyncio
import hmac
from pathlib import Path
from typing import Any, Mapping

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from operon.assets.install import install_plan, readiness_report
from operon.assets.plan import (
    AssetError,
    finalize_plan,
    list_plans,
    load_plan,
    plan_path,
    prepare_authored_plan,
    publish_plan,
    verification_report,
    remove_plan,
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


def _require_write(request: Request) -> str:
    """Writers need the profile owner token or an agent's ``assets:write`` grant.

    The HTTP surface maps ``assets:write`` to the ``plugins`` capability (the
    same grant the MCP client asks for with ``--allow-plugins``); a context-only
    agent connection stays read-only.
    """

    bridge = getattr(request.app.state, "bridge", None)
    if bridge is not None:
        try:
            return bridge.actor(request, "context")
        except HTTPException:
            pass
        try:
            return bridge.actor(request, "plugins")
        except HTTPException as error:
            raise HTTPException(403, f"资产计划写入需要 assets:write scope：{error.detail}") from error
    identity = _identity(request)
    if identity != "user":
        raise HTTPException(
            403,
            "发布/删除资产计划需要 profile owner 权限或 assets:write scope；agent 只读连接请用 CLI "
            "`operon assets plan publish`。",
        )
    return identity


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


def _split_payload(payload: Any) -> tuple[Any, Any]:
    if isinstance(payload, Mapping) and "plan" in payload:
        return payload.get("plan"), payload.get("origin")
    return payload, None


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
        plan, _ = _split_payload(payload)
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
                "missing": missing, "ready": not missing}

    @app.get("/api/v1/assets/plans/{identifier}")
    async def show_asset_plan_route(request: Request, identifier: str):
        _identity(request)
        root = _assets_root(service)
        try:
            plan = await asyncio.to_thread(resolve_plan, root, identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        path = _plan_file(root, plan)
        return {"plan": plan, "path": str(path), "summary": _summary(plan, path)}

    @app.post("/api/v1/assets/plans")
    async def publish_asset_plan_route(request: Request, payload: dict):
        _require_write(request)
        plan, origin = _split_payload(payload)
        if not isinstance(plan, Mapping):
            return _error(422, "asset_schema_invalid", "请求体必须是计划 JSON 对象")
        try:
            checked = validate_plan(plan)
        except AssetError as error:
            return _error(422, error.code, str(error))
        reason = _incomplete(checked)
        if reason:
            return _error(422, "asset_plan_incomplete", reason)
        if origin is not None and not isinstance(origin, Mapping):
            return _error(422, "asset_schema_invalid", "origin 必须是对象")
        root = _assets_root(service)
        existed = _plan_file(root, checked).is_file()
        try:
            path = await asyncio.to_thread(publish_plan, root, checked, origin=origin)
        except AssetError as error:
            return _error(422, error.code, str(error))
        return JSONResponse(status_code=200, content={
            "plan_id": checked["plan_id"], "path": str(path), "created": not existed,
            "summary": _summary(load_plan(path), path),
        })

    @app.patch("/api/v1/assets/plans/{identifier}")
    async def update_asset_plan_route(request: Request, identifier: str, payload: dict):
        _require_write(request)
        root = _assets_root(service)
        try:
            previous = await asyncio.to_thread(resolve_plan, root, identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        plan, origin = _split_payload(payload)
        if not isinstance(plan, Mapping):
            return _error(422, "asset_schema_invalid", "请求体必须是计划 JSON 对象")
        merged = dict(plan)
        merged.setdefault("schema", previous.get("schema"))
        try:
            checked = finalize_plan(merged,
                                    created_at=previous.get("created_at"),
                                    require_complete=False)
        except AssetError as error:
            return _error(422, error.code, str(error))
        reason = _incomplete(checked)
        if reason:
            return _error(422, "asset_plan_incomplete", reason)
        record = previous.get("origin")
        if origin is not None and not isinstance(origin, Mapping):
            return _error(422, "asset_schema_invalid", "origin 必须是对象")
        changed = checked["plan_id"] != previous.get("plan_id")
        try:
            path = await asyncio.to_thread(publish_plan, root, checked, origin=origin or record)
        except AssetError as error:
            return _error(422, error.code, str(error))
        if changed:
            await asyncio.to_thread(remove_plan, root, previous["plan_id"])
        return {"plan_id": checked["plan_id"], "path": str(path), "changed": changed,
                "previous_plan_id": previous.get("plan_id"),
                "summary": _summary(load_plan(path), path)}

    @app.post("/api/v1/assets/plans/{identifier}/verify")
    async def verify_asset_plan_route(request: Request, identifier: str):
        _require_write(request)
        root = _assets_root(service)
        try:
            plan = await asyncio.to_thread(resolve_plan, root, identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        return verification_report(plan)

    @app.delete("/api/v1/assets/plans/{identifier}")
    async def delete_asset_plan_route(request: Request, identifier: str):
        _require_write(request)
        root = _assets_root(service)
        try:
            plan = await asyncio.to_thread(resolve_plan, root, identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        removed = await asyncio.to_thread(remove_plan, root, plan["plan_id"])
        if not removed:
            raise HTTPException(404, f"no published plan matches {identifier}")
        return {"removed": True, "plan_id": plan["plan_id"]}

    @app.post("/api/v1/assets/plans/{identifier}/install")
    async def install_asset_plan_route(request: Request, identifier: str,
                                       payload: dict | None = None):
        _require_write(request)
        body = payload if isinstance(payload, Mapping) else {}
        mode = str(body.get("mode") or "auto")
        if mode not in ("auto", "link", "copy"):
            return _error(422, "asset_install_mode", "mode 必须是 auto、link 或 copy")
        store = Path(body.get("store") or body.get("root") or _assets_root(service))
        root = _assets_root(service)
        try:
            plan = await asyncio.to_thread(resolve_plan, root, identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        base_dir = Path(body.get("base_dir") or store)
        try:
            result = await asyncio.to_thread(
                install_plan, plan, store, mode=mode,
                dry_run=bool(body.get("dry_run", False)), base_dir=base_dir,
                record_sha256=bool(body.get("record_sha256", False)))
        except AssetError as error:
            return _error(422, getattr(error, "code", "asset_install_failed"), str(error))
        return result

    @app.get("/api/v1/assets/plans/{identifier}/status")
    async def asset_plan_status_route(request: Request, identifier: str,
                                      store: str | None = None):
        _identity(request)
        root = _assets_root(service)
        try:
            plan = await asyncio.to_thread(resolve_plan, root, identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        target = Path(store) if store else root
        return await asyncio.to_thread(readiness_report, plan, target)

    return app

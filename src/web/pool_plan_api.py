"""HTTP access to the gateway's plans and instructions.

Reads are anonymous: plans are public to the gateway they were published on,
exactly like ``GET /api/pool/plans`` in the protocol.  Writes need the pool
token (``token`` inside the pool directory) or a profile-owner session; agent
connections can publish through the CLI with the same token.

The surface is symmetric: ``POST /api/pool/instructions`` takes a ``gateway``
field that defaults to ``current``.  ``current`` is resolved by this gateway to
its own tree; a peer gateway is just another member of the gateway list.
"""

from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from operon import pool_plans
from operon.instruction import InstructionError
from operon.plan_store import PlanError, PlanStore


def _error(status: int, code: str, message: str, **details) -> JSONResponse:
    body = {"code": code, "message": message}
    nested = {key: value for key, value in details.items() if value is not None}
    if nested:
        # The protocol nests diagnostics under ``details`` so ``code``/``message``
        # stay the only stable keys across every adapter.
        body["details"] = nested
    return JSONResponse(status_code=status, content={"error": body})


def _authorize_write(request: Request, settings) -> str:
    """Pool token first; profile owner token is accepted when no pool token exists."""

    presented = request.headers.get("x-pool-token", "")
    if pool_plans.check_pool_token(presented, settings):
        return "pool"
    token = getattr(request.app.state, "token", None)
    studio = request.headers.get("x-studio-token", "")
    if token and studio and pool_plans.hmac.compare_digest(studio, token):
        return "user"
    raise HTTPException(
        403,
        "写计划/指令需要 pool token（x-pool-token，见 `operon pool status`）或 profile owner 会话。",
    )


def mount_pool_plans(app, service):
    settings = getattr(service, "settings", None)

    def _store() -> PlanStore:
        return pool_plans.plan_store(settings)

    @app.get("/api/pool/plans")
    def list_plans_route(tree: str | None = None, scope: str | None = None,
                         include_stale: bool = False):
        try:
            plans = _store()
            versions = [pool_plans.plan_brief(item)
                        for item in plans.list(tree, scope, include_stale=include_stale)]
            latest = plans.latest(tree, scope) if tree and scope else None
            return {"plans": versions,
                    "latest": pool_plans.plan_brief(latest) if latest else None}
        except PlanError as error:
            return _error(404, error.code, str(error))

    @app.get("/api/pool/plans/{tree_fp}/{scope}/{sha}")
    def get_plan_route(tree_fp: str, scope: str, sha: str, include_stale: bool = False):
        try:
            return _store().get(tree_fp, scope, sha, include_stale=include_stale)
        except PlanError as error:
            return _error(404 if error.code == "plan_not_found" else 400, error.code, str(error))

    @app.post("/api/pool/plans")
    def publish_plan_route(request: Request, payload: dict):
        _authorize_write(request, settings)
        try:
            record = _store().publish(
                payload.get("tree_fp"),
                payload.get("scope"),
                payload.get("payload") if "payload" in payload else payload.get("content"),
                created_by=payload.get("created_by"),
                ttl_seconds=payload.get("ttl_seconds"),
                notes=payload.get("notes"),
            )
            return record
        except PlanError as error:
            return _error(400 if error.code != "plan_too_large" else 413, error.code, str(error))

    @app.post("/api/pool/plans/{tree_fp}/{scope}/{sha}/revoke")
    def revoke_plan_route(tree_fp: str, scope: str, sha: str, request: Request):
        _authorize_write(request, settings)
        try:
            return _store().revoke(tree_fp, scope, sha)
        except PlanError as error:
            status = 404 if error.code == "plan_not_found" else 400
            return _error(status, error.code, str(error))

    @app.post("/api/pool/instructions")
    def issue_instruction_route(request: Request, payload: dict):
        _authorize_write(request, settings)
        gateway = payload.get("gateway") or payload.get("target_gateway") or pool_plans.DEFAULT_GATEWAY
        try:
            response = pool_plans.instruction_service(settings).issue(
                payload.get("op"),
                payload.get("plan_id"),
                payload.get("plan_sha256"),
                target_gateway=gateway,
                idempotency_key=payload.get("idempotency_key"),
                payload=payload.get("payload") or {},
                requested_by=payload.get("requested_by"),
            )
            return response
        except InstructionError as error:
            if error.code in {"plan_not_found", "no_capable_tree", "gateway_unreachable"}:
                status = 404
            elif error.code in {"plan_stale", "idempotency_conflict"}:
                status = 409
            else:
                status = 400
            return _error(status, error.code, str(error), **dict(error.details or {}))

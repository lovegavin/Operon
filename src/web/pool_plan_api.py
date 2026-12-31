"""Authorized local history and asset queries. See docs/protocol/asset-plan.md."""

from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from operonsi import pool_plans
from operonsi.authorization import is_admin
from operonsi.instruction import InstructionError, InstructionService
from operonsi.plan_store import PlanError, PlanStore, strict_object


def _response(body, status=200):
    return JSONResponse(content=body, status_code=status, headers={"Cache-Control": "no-store"})


def _error(error):
    status = {"plan_not_found": 404, "plan_stale": 409}.get(error.code, 400)
    return _response({"error": {"code": error.code, "message": error.message}}, status)


def require_pool_token(request, directory):
    tokens = request.headers.getlist("x-pool-token")
    if (len(tokens) != 1 or "authorization" in request.headers or "x-studio-token" in request.headers
            or not pool_plans.check_pool_token(tokens[0], directory=directory)):
        raise HTTPException(403, "Pool access denied")


def _authorize(request, directory):
    account = getattr(request.state, "account", None)
    if account is None:
        return require_pool_token(request, directory)
    # The UI middleware supplies X-Studio-Token to every verified account.
    # That header alone conveys no authority to inspect shared history.
    bearer = request.headers.getlist("authorization")
    if (not is_admin(account)
            or account.get("status") != "active" or account.get("locked") is not False
            or "x-pool-token" in request.headers or len(bearer) != 1):
        raise HTTPException(403, "Pool access denied")
    scheme, _, value = bearer[0].partition(" ")
    if scheme.lower() != "bearer" or not value or value != getattr(request.state, "session_token", None):
        raise HTTPException(403, "Pool access denied")


def _filters(request, *fields):
    query = request.query_params
    if (len(query.multi_items()) != len(query) or set(query) - {"include_stale", *fields}
            or query.get("include_stale", "false") not in ("true", "false")
            or "transfer-encoding" in request.headers or request.headers.getlist("content-length") not in ([], ["0"])):
        raise HTTPException(400, "Invalid history query")
    return query.get("include_stale") == "true"


async def _query(request):
    types = request.headers.getlist("content-type")
    if (request.query_params or len(types) != 1 or types[0].split(";")[0].strip().lower() != "application/json"
            or "content-encoding" in request.headers):
        raise HTTPException(400, "Invalid local asset query")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 16 * 1024:
            raise HTTPException(413, "Local asset query too large")
        raw.extend(chunk)
    try:
        return strict_object(raw)
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid local asset query") from None


def mount_pool_plans(app, service, *, directory=None):
    if directory is None:
        directory = pool_plans.pool_root(getattr(service, "settings", None))
    root = pool_plans.history_root(directory)
    plans = PlanStore(root)
    instructions = InstructionService(root)

    @app.get("/api/pool/plans")
    def list_plans_route(request: Request):
        _authorize(request, directory)
        stale = _filters(request, "tree", "scope")
        tree, scope = request.query_params.get("tree"), request.query_params.get("scope")
        try:
            return _response(plans.inventory(tree, scope, include_stale=stale))
        except PlanError as error:
            return _error(error)

    @app.get("/api/pool/plans/{tree_fp}/{scope}/{sha}")
    def get_plan_route(tree_fp: str, scope: str, sha: str, request: Request):
        _authorize(request, directory)
        stale = _filters(request)
        try:
            return _response(plans.get(tree_fp, scope, sha, include_stale=stale))
        except PlanError as error:
            return _error(error)

    @app.post("/api/pool/plans")
    @app.post("/api/pool/plans/{tree_fp}/{scope}/{sha}/revoke")
    def retired_write_route(request: Request):
        _authorize(request, directory)
        return _response({"error": {"code": "plan_read_only", "message": "Pool history is read-only"}}, 410)

    @app.post("/api/pool/instructions")
    async def issue_instruction_route(request: Request):
        _authorize(request, directory)
        body = await _query(request)
        try:
            return _response(await run_in_threadpool(instructions.query, body))
        except InstructionError as error:
            return _error(error)

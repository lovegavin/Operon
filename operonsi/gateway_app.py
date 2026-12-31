"""Loopback gateway identity, health and read-only history."""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

from . import __version__, gateway


def create_gateway_app(*, root=None, settings=None):
    """Build the gateway application for one root.

    The state directory is the gateway root; plans live in the shared plan
    store and are therefore untouched by process restarts.
    """

    from src.web.pool_plan_api import mount_pool_plans, require_pool_token

    directory = Path(gateway.pool_root(root, settings)).absolute()
    app = FastAPI(title="OperonSI Gateway", version=__version__, docs_url=None,
                  redoc_url=None, openapi_url=None)
    mount_pool_plans(app, None, directory=directory)
    app.state.gateway_root = str(directory)
    app.state.draining = False

    @app.middleware("http")
    async def _gateway_activity(request: Request, call_next):
        response = await call_next(request)
        if response.status_code < 300:
            gateway.touch(root=directory)
        return response

    @app.get("/api/gateway/handshake")
    def handshake_route():
        return gateway.handshake(root=directory)

    @app.get("/api/gateway/health")
    def health_route():
        document = gateway.handshake(root=directory)
        document["state"] = "draining" if app.state.draining else "ready"
        return document

    @app.post("/api/gateway/drain")
    def drain_route(request: Request):
        require_pool_token(request, directory)
        if (request.query_params or "transfer-encoding" in request.headers
                or request.headers.getlist("content-length") not in ([], ["0"])):
            raise HTTPException(400, "Unexpected drain parameters")
        app.state.draining = True
        shutdown = getattr(app.state, "request_shutdown", None)
        if shutdown is not None:
            threading.Timer(0.1, shutdown).start()
        return {"draining": True, "root_fp": gateway.root_fingerprint(directory)}

    return app

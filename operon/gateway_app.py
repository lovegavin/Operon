"""HTTP surface of the root gateway: plans, instructions, identity and health.

The routes are mounted from :mod:`src.web.pool_plan_api` so the gateway and the
Studio share one implementation of the plan/instruction contract; the gateway
adds only identity, health and drain.

The process never listens on a non-loopback address.  Clients reach it through
``gateway.json`` (written by ``operon gateway serve``), and peer gateways own
the network side of delivery (REMOTE side of the protocol).
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException, Request

from . import __version__, gateway, pool_plans


def create_gateway_app(*, root=None, settings=None):
    """Build the gateway application for one root.

    The state directory is the gateway root; plans live in the shared plan
    store and are therefore untouched by process restarts.
    """

    from src.web.pool_plan_api import mount_pool_plans

    directory = Path(gateway.pool_root(root, settings))
    app = FastAPI(title="Operon Gateway", version=__version__, docs_url=None,
                  redoc_url=None, openapi_url=None)
    mount_pool_plans(app, SimpleNamespace(settings=settings))
    app.state.gateway_root = str(directory)
    app.state.draining = False

    @app.middleware("http")
    async def _gateway_activity(request: Request, call_next):
        # Every request postpones idle retirement; the gateway itself is
        # stateless, so this is the only side effect of touching it.
        gateway.touch(root=directory)
        return await call_next(request)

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
        if not pool_plans.check_pool_token(request.headers.get("x-pool-token", ""), settings):
            raise HTTPException(403, "drain requires the pool token")
        app.state.draining = True
        shutdown = getattr(app.state, "request_shutdown", None)
        if shutdown is not None:
            threading.Timer(0.1, shutdown).start()
        return {"draining": True, "root_fp": gateway.root_fingerprint(directory)}

    return app

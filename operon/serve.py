"""Single-process gateway: Studio UI, HTTP API and MCP over one ASGI app.

``operon host serve`` starts one process that serves the Studio shell, the
``/api`` command surface and the MCP endpoint at ``/mcp`` for one root.  The
MCP endpoint requires ``Authorization: Bearer <mcp-token>``; the token is a
signed, revocable key issued by ``operon mcp-token issue``.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI

MCP_PATH = "/mcp"
_CURRENT_MCP_TOKEN = contextvars.ContextVar("operon_mcp_request_token", default=None)


def _unauthorized(message: str) -> tuple[int, bytes]:
    body = json.dumps(
        {"error": {"code": "mcp_token_required", "message": message}}
    ).encode("utf-8")
    return 401, body


class McpEndpoint:
    """ASGI adapter that authenticates and forwards to the MCP session manager."""

    def __init__(self, manager: Any, token: str, *, verify: Callable[[str], Any] | None = None):
        self.manager = manager
        self.token = token
        self.verify = verify

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.manager.handle_request(scope, receive, send)
            return
        headers = {
            str(key, "latin-1").lower(): str(value, "latin-1")
            for key, value in scope.get("headers") or []
        }
        provided = (headers.get("authorization") or "").strip()
        authorized = provided == f"Bearer {self.token}"
        if authorized and self.verify is not None:
            try:
                self.verify(self.token)
            except Exception:
                authorized = False
        if not authorized:
            status, body = _unauthorized(
                "Authorization: Bearer <mcp-token> is required for /mcp"
            )
            await send(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        if scope.get("path") != MCP_PATH:
            scope = dict(scope)
            scope["path"] = MCP_PATH
        await self.manager.handle_request(scope, receive, send)


class ConfiguredMcpEndpoint:
    """ASGI adapter for the UI-selected MCP token.

    Every request re-reads the selected key id and verifies the Bearer token
    against the account store (sha256, expiry, revocation, account status).
    The verified raw token is exposed only via a context variable for the
    duration of this request so ``dispatch_tool`` runs as that token's owner.
    """

    def __init__(self, manager: Any, root: Path):
        self.manager = manager
        self.root = root

    async def _deny(self, send, code: str, message: str) -> None:
        body = json.dumps({"error": {"code": code, "message": message}}).encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        })
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.manager.handle_request(scope, receive, send)
            return
        from operon import mcp_service
        from operon.accounts import Accounts
        from operon.paths import data_dir, secrets_dir

        headers = {
            str(key, "latin-1").lower(): str(value, "latin-1")
            for key, value in scope.get("headers") or []
        }
        provided = (headers.get("authorization") or "").strip()
        if not provided.lower().startswith("bearer "):
            await self._deny(send, "mcp_token_required", "Authorization: Bearer <mcp-token> is required for /mcp")
            return
        token = provided.split(" ", 1)[1].strip()
        service = mcp_service.read_service(self.root)
        if not service.get("enabled") or not service.get("key_id"):
            await self._deny(send, "mcp_service_not_configured", "No MCP token has been selected in Studio")
            return
        if mcp_service.token_key_id(token) != service.get("key_id"):
            await self._deny(send, "mcp_token_required", "Authorization: Bearer <mcp-token> is required for /mcp")
            return
        accounts = Accounts(data_dir(self.root), secrets_dir(self.root))
        try:
            accounts.verify_mcp_key(token)
        except Exception:
            await self._deny(send, "mcp_token_required", "Authorization: Bearer <mcp-token> is required for /mcp")
            return
        if scope.get("path") != MCP_PATH:
            scope = dict(scope)
            scope["path"] = MCP_PATH
        marker = _CURRENT_MCP_TOKEN.set(token)
        try:
            await self.manager.handle_request(scope, receive, send)
        finally:
            _CURRENT_MCP_TOKEN.reset(marker)


def create_gateway(
    root: str | Path | None = None,
    *,
    mcp_token: str | None = None,
    releases_dir: str | Path | None = None,
    allow_configured_mcp: bool = False,
) -> FastAPI:
    """Build the gateway app for one root.

    Without ``mcp_token`` the plain Studio/HTTP app is returned, so callers can
    use one factory for both modes.
    """

    if releases_dir:
        os.environ["OPERON_RELEASES_DIR"] = str(
            Path(releases_dir).expanduser().resolve()
        )
    from src.web.v0 import create_app

    root_path = Path(root).expanduser().resolve() if root else None
    web = create_app(root_path)
    resolved = Path(web.state.root)
    # Tell the Studio API which MCP mode this process actually serves. A
    # startup token wins over (and is not replaced by) a persisted selection.
    if mcp_token:
        from operon.mcp_service import token_key_id

        web.state.mcp_mode = "static"
        web.state.mcp_static_key_id = token_key_id(mcp_token)
    else:
        web.state.mcp_mode = "selected" if allow_configured_mcp else "none"
    if not mcp_token and not allow_configured_mcp:
        return web

    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

    from operon import command_catalog
    from operon.accounts import Accounts
    from operon.mcp_server import build_server
    from operon.paths import data_dir, secrets_dir

    if mcp_token:
        accounts = Accounts(data_dir(resolved), secrets_dir(resolved))
        try:
            accounts.verify_mcp_key(mcp_token)
        except Exception as error:  # noqa: BLE001 - surfaced as one init failure
            raise ValueError("MCP token rejected: %s" % error) from error
        server = build_server(
            resolved, mcp_token, catalog=command_catalog.load_catalog()
        )
        endpoint: Any = None
    else:
        server = build_server(
            resolved,
            catalog=command_catalog.load_catalog(),
            token_provider=lambda: _CURRENT_MCP_TOKEN.get(),
        )
        endpoint = None
    # A UI selection can change between requests. Keep its identity in the
    # current request only, never in a long-lived SDK session task.
    manager = StreamableHTTPSessionManager(app=server, stateless=not mcp_token)
    if mcp_token:
        endpoint = McpEndpoint(manager, mcp_token, verify=accounts.verify_mcp_key)
    else:
        endpoint = ConfiguredMcpEndpoint(manager, resolved)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with manager.run():
            yield

    from starlette.routing import Route

    gateway = FastAPI(lifespan=lifespan, docs_url=None, openapi_url=None)
    gateway.router.routes.insert(
        0,
        Route(
            MCP_PATH,
            endpoint=endpoint,
            methods=["GET", "POST", "DELETE"],
        ),
    )
    gateway.mount("/", web)
    return gateway


def _open_browser(url: str) -> None:
    import webbrowser

    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001 - opening a browser must never fail serve
        pass


def run_serve(arguments: Any) -> int:
    """Run the gateway; ``arguments`` is an argparse namespace."""

    try:
        import uvicorn
    except ImportError as error:  # pragma: no cover - environment issue
        print("uvicorn is required: %s" % error, file=os.sys.stderr)
        return 2

    host = arguments.host
    port = int(arguments.port or 8765)
    url = "http://%s:%d" % (host, port)
    # Advertise the real bound origin to clients.  Respect an explicitly
    # configured public/proxy URL if the operator supplied one.
    os.environ.setdefault("OPERON_MCP_URL", url + MCP_PATH)
    advertised_mcp_url = os.environ["OPERON_MCP_URL"]
    token = arguments.mcp_token or os.environ.get("OPERON_MCP_TOKEN") or None
    try:
        app = create_gateway(
            arguments.root,
            mcp_token=token,
            releases_dir=arguments.releases,
            allow_configured_mcp=True,
        )
    except (ValueError, OSError) as error:
        print("error: %s" % error, file=os.sys.stderr)
        return 3

    from operon.mcp_service import clear_runtime_endpoint, write_runtime_endpoint

    write_runtime_endpoint(arguments.root, advertised_mcp_url)
    print(
        "OPERON_READY "
        + json.dumps(
            {
                "url": url,
                "root": str(Path(getattr(app.state, "root", "")).resolve())
                if hasattr(app.state, "root")
                else "",
                "mcp": (url + MCP_PATH),
                "pid": os.getpid(),
            }
        ),
        flush=True,
    )
    if arguments.open:
        _open_browser(url)
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    except KeyboardInterrupt:  # pragma: no cover - interactive stop
        return 130
    finally:
        clear_runtime_endpoint(arguments.root)
    return 0

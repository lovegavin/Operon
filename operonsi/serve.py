"""Single Studio, API, CLI and MCP listener (docs/protocol/remote-connection.md).

The gateway keeps its listener through a portable Studio update. The
MCP endpoint requires ``Authorization: Bearer <mcp-token>``; the token is a
signed, revocable key issued by ``operonsi mcp-token issue``.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import ssl
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI

MCP_PATH = "/mcp"
_CURRENT_MCP_TOKEN = contextvars.ContextVar("operonsi_mcp_request_token", default=None)


class ConfiguredMcpEndpoint:
    """ASGI adapter for individually issued MCP tokens.

    Every request verifies the Bearer token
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
        from operonsi.accounts import Accounts
        from operonsi.paths import data_dir, secrets_dir

        headers = {
            str(key, "latin-1").lower(): str(value, "latin-1")
            for key, value in scope.get("headers") or []
        }
        provided = (headers.get("authorization") or "").strip()
        if not provided.lower().startswith("bearer "):
            await self._deny(send, "mcp_token_required", "Authorization: Bearer <mcp-token> is required for /mcp")
            return
        token = provided.split(" ", 1)[1].strip()
        accounts = Accounts(data_dir(self.root), secrets_dir(self.root))
        try:
            accounts.verify_mcp_key(token)
        except Exception:
            await self._deny(send, "mcp_token_required", "Authorization: Bearer <mcp-token> is required for /mcp")
            return
        if scope.get("path") != MCP_PATH:
            scope = dict(scope)
            scope["path"] = MCP_PATH
        from . import transfer_dispatch

        marker = _CURRENT_MCP_TOKEN.set(token)
        try:
            async with transfer_dispatch.observe(receive) as monitored:
                await self.manager.handle_request(scope, monitored, send)
        finally:
            _CURRENT_MCP_TOKEN.reset(marker)


def create_gateway(
    root: str | Path | None = None,
    *,
    mcp_token: str | None = None,
    releases_dir: str | Path | None = None,
    allow_configured_mcp: bool = False,
    advertised_endpoint: str | None = None,
    compute_service: dict | None = None,
) -> FastAPI:
    """Build the single service for docs/protocol/remote-connection.md."""
    if mcp_token is not None:
        raise ValueError("Use independently issued personal credentials for /mcp")

    from src.web.v0 import create_app

    root_path = Path(root).expanduser().resolve() if root else None
    web = create_app(root_path, releases_dir=releases_dir)
    resolved = Path(web.state.root)
    web.state.studio_update.compute_service = compute_service
    if advertised_endpoint is not None:
        from operonsi.mcp_service import validate_endpoint

        web.state.mcp_endpoint = validate_endpoint(advertised_endpoint)
        web.state.accounts.mcp_endpoint = web.state.mcp_endpoint
    web.state.mcp_mode = "personal" if allow_configured_mcp else "none"
    if not allow_configured_mcp:
        return web

    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from operonsi import command_catalog
    from operonsi.mcp_server import build_server

    server = build_server(
        resolved, catalog=command_catalog.load_catalog(),
        token_provider=lambda: _CURRENT_MCP_TOKEN.get(), service_accounts=web.state.accounts,
    )
    manager = StreamableHTTPSessionManager(app=server, stateless=True)
    endpoint = ConfiguredMcpEndpoint(manager, resolved)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Mounted ASGI apps do not receive lifespan events from Starlette.
        async with manager.run(), web.router.lifespan_context(web):
            yield

    from starlette.routing import Route

    gateway = FastAPI(lifespan=lifespan, docs_url=None, openapi_url=None)
    gateway.state.root = resolved
    gateway.state.studio_update = web.state.studio_update
    gateway.router.routes.insert(
        0,
        Route(
            MCP_PATH,
            endpoint=endpoint,
            methods=["GET", "POST", "DELETE"],
        ),
    )
    from src.web.v0.app import PrivateResponses

    gateway.add_middleware(PrivateResponses)
    gateway.mount("/", web)
    return gateway


def _open_browser(url: str) -> None:
    import webbrowser

    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001 - opening a browser must never fail serve
        pass


def _service_addresses(arguments, port: int) -> tuple[str, str]:
    from .mcp_service import public_origin, validate_endpoint

    cert = getattr(arguments, "tls_cert", None)
    key = getattr(arguments, "tls_key", None)
    if (cert is None) != (key is None) or cert == "" or key == "":
        raise ValueError("Supply --tls-cert and --tls-key together")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Specify a fixed port between 1 and 65535")
    host = arguments.host
    if not host or "/" in host:
        raise ValueError("Expected a bind address, not a URL")
    public = getattr(arguments, "public_url", None)
    name = getattr(arguments, "public_host", None)
    if public is None and name is not None:
        public = public_origin(name, port)
    if host in ("0.0.0.0", "::"):
        if not cert or not public:
            raise ValueError("A wildcard needs --tls-cert, --tls-key and a reachable --public-url")
    else:
        origin = public_origin(host, port)
        if public is None:
            public = origin
    try:
        endpoint = validate_endpoint(public.removesuffix("/") + MCP_PATH)
    except ValueError:
        raise ValueError("Set --public-url to a reachable HTTPS address for clients") from None
    return endpoint.removesuffix(MCP_PATH), endpoint


def _certificate(root, hosts):
    from .lan_identity import ensure_identity

    cert, key, trust = ensure_identity(root, hosts)
    raw = ssl.PEM_cert_to_DER_cert(trust.read_text(encoding="ascii"))
    return cert, key, hashlib.sha256(raw).hexdigest().upper()


def run_serve(arguments: Any) -> int:
    """Keep ownership of this root through readiness, updates and shutdown."""
    from .accounts import AccountsError
    from .host_service import authorize_start, service_lock
    from .paths import default_root

    arguments.root = Path(arguments.root or default_root()).expanduser().resolve()
    try:
        authorize_start(arguments.root, arguments)
        with service_lock(arguments.root) as acquired:
            if not acquired:
                print("error: this root already has a running service", file=os.sys.stderr)
                return 3
            from .root_removal import public_state
            if (public_state(arguments.root) or {}).get("due"):
                raise ValueError("This installation has reached its scheduled removal deadline")
            return _serve_locked(arguments)
    except (AccountsError, EOFError, OSError, ValueError) as error:
        print(f"error: cannot run this root: {error}", file=os.sys.stderr)
        return 3


def _serve_locked(arguments):
    import secrets
    from .host_service import consume_stop, stop_request

    instance = secrets.token_hex(16)
    stop = stop_request(arguments.root, instance)

    try:
        import uvicorn
    except ImportError as error:  # pragma: no cover - environment issue
        print("uvicorn is required: %s" % error, file=os.sys.stderr)
        return 2

    from operonsi.mcp_service import MCP_URL_ENV, _listeners, clear_runtime_endpoint, write_runtime_endpoint

    port = int(arguments.port)
    token = None
    try:
        from .mcp_service import public_host
        from .paths import default_root

        if getattr(arguments, "public_host", None) is None:
            try:
                arguments.public_host = public_host(arguments.root or default_root())
            except (OSError, ValueError):
                raise ValueError("Cannot read the deployment name from public-host.json") from None
        from .lan_addresses import bind_addresses, lan_addresses

        automatic = arguments.host is None
        hosts = [*lan_addresses(), "127.0.0.1"] if automatic else [arguments.host]
        arguments.host = hosts[0]
        url, endpoint = _service_addresses(arguments, port)
        cert = getattr(arguments, "tls_cert", None)
        key = getattr(arguments, "tls_key", None)
        trust_sha256 = None
        if cert is None:
            cert, key, trust_sha256 = _certificate(arguments.root, hosts)
        # Fail before publishing a URL. Never prompt for a private key password.
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password=b"")
    except OSError:
        print("error: cannot load TLS certificate and matching private key", file=os.sys.stderr)
        return 3
    except ValueError as error:
        print("error: %s" % error, file=os.sys.stderr)
        return 3
    try:
        app = create_gateway(arguments.root, mcp_token=token, releases_dir=arguments.releases,
                             allow_configured_mcp=True, advertised_endpoint=endpoint)
    except (ValueError, OSError) as error:
        print("error: %s" % error, file=os.sys.stderr)
        return 3

    root = app.state.root
    listeners = _listeners({"studio": dict(host=arguments.host, port=port, scheme="https", url=url)})

    class GatewayServer(uvicorn.Server):
        published = False
        next_certificate_check = time.monotonic() + 86400
        next_removal_check = 0

        async def on_tick(self, counter):
            if time.monotonic() >= self.next_removal_check:
                from .root_removal import public_state
                self.next_removal_check = time.monotonic() + 1
                try:
                    if (public_state(root) or {}).get("due"):
                        return True
                except (ValueError, OSError):
                    print("Cannot verify local removal status. Draining service.", file=os.sys.stderr)
                    return True
            if trust_sha256 and time.monotonic() >= self.next_certificate_check:
                import asyncio
                try:
                    current, private, pin = await asyncio.to_thread(_certificate, root, hosts)
                    if pin != trust_sha256:
                        raise ValueError("Changed trust certificate")
                    self.config.ssl.load_cert_chain(current, private, password=b"")
                    self.next_certificate_check = time.monotonic() + 86400
                except (ValueError, OSError):
                    print("error: HTTPS certificate check failed, stopping safely", file=os.sys.stderr)
                    return True
            if not self.should_exit and stop.is_file() and consume_stop(root, instance, stop):
                return True
            return await super().on_tick(counter)

        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if not self.started:
                return
            try:
                write_runtime_endpoint(root, endpoint, listeners=listeners, instance=instance,
                                       trust_sha256=trust_sha256, addresses=hosts)
                self.published = True
            except BaseException:
                await self.shutdown(sockets=sockets)
                raise
            ready = {"url": url, "mcp": endpoint, "listeners": listeners, "pid": os.getpid()}
            if trust_sha256:
                from .paths import data_dir
                ready.update(trust_sha256=trust_sha256, trust_file=str(data_dir(root) / "OperonSI-Trust.cer"))
            ready["addresses"] = hosts
            print("OPERONSI_READY " + json.dumps(ready), flush=True)
            if arguments.open:
                _open_browser(url)

    config = uvicorn.Config(app, host=arguments.host, port=port,
                            log_level="warning",
                            ssl_certfile=cert, ssl_keyfile=key, proxy_headers=False)
    server = GatewayServer(config)
    updater = getattr(app.state, "studio_update", None)
    if updater is not None:
        from .studio_update import StudioRouter
        updater.attach(arguments, endpoint, token)
        if updater.config:
            app.add_middleware(StudioRouter, controller=updater)
    previous = os.environ.get(MCP_URL_ENV)
    try:
        os.environ[MCP_URL_ENV] = endpoint
        if automatic:
            with bind_addresses(hosts, port) as sockets:
                server.run(sockets=sockets)
        else:
            server.run()
    except OSError as error:
        print(f"error: cannot bind the service listener: {error}",
              file=os.sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130
    finally:
        if previous is None:
            os.environ.pop(MCP_URL_ENV, None)
        else:
            os.environ[MCP_URL_ENV] = previous
        if server.published:
            clear_runtime_endpoint(root)
            stop.unlink(missing_ok=True)
    return 0 if server.started else 3

"""UI authentication for the local root.

The browser UI is one client of the root, not a separate security domain.  It
signs in with a username and password, receives a regular ``Accounts`` session
token, and sends ``Authorization: Bearer <token>`` on every ``/api`` request.
The root checks that token with :meth:`operonsi.accounts.Accounts.verify`; no
cookie and no browser storage are involved.

The desktop shell is a trusted local adapter.  It receives a session minted by
``Accounts.issue_local_session`` in the ``OPERONSI_READY`` pipe and injects it
into the webview, so the token lives only in process memory.  The same
``Accounts`` store is used by the CLI, MCP and remote transports: the root
directory comes from ``OPERONSI_ROOT`` (default ``~/.operonsi``), exactly like the
other adapters.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse

from operonsi.accounts import Accounts, AccountsError
from operonsi.paths import data_dir, secrets_dir


#: Unauthenticated endpoints.  ``/health`` and ``/ready`` are liveness probes,
#: ``/api/login`` is how a token is obtained.
EXEMPT_PATHS = frozenset({"/health", "/ready", "/api/login"})

#: Agent discovery and the external agent API use their own credentials
#: (``X-OperonSI-Bridge`` and scoped MCP keys), so the UI session does not apply.
EXEMPT_AGENT_PATHS = frozenset({"/api/agent/connect", "/api/agent/identity"})
EXEMPT_PREFIXES = ("/api/v1/", "/api/v1")

#: ``EventSource`` cannot set request headers; the streaming endpoint is the
#: only route that accepts the session token in the query string.
STREAM_SUFFIX = "/events"

UNAUTHORIZED = {"error": "unauthorized"}


def local_root(environ=None) -> Path:
    """Return the root directory shared with the CLI and MCP adapters."""
    environ = os.environ if environ is None else environ
    value = environ.get("OPERONSI_ROOT")

    if value:

        return Path(value).expanduser()

    from operonsi.paths import default_root

    return default_root()


def accounts_for(settings, root=None, env=None) -> Accounts:
    """Open the root account store (``<root>/data`` + ``<root>/secrets``)."""
    root = local_root(env) if root is None else Path(root)
    return Accounts(data_dir(root), secrets_dir(root))


def token_from_request(request: Request) -> str:
    """Extract the bearer token.

    Browsers cannot attach an Authorization header to EventSource or to plain
    <a href> downloads, so read-only GET/HEAD requests under /api/jobs/ may
    also carry the token in the query string. The token is still a verifiable
    bearer credential, just transported the only way those browser primitives
    allow; state-changing routes require the header.
    """
    value = request.headers.get("authorization", "")
    scheme, _, credential = value.partition(" ")
    if scheme.lower() == "bearer" and credential.strip():
        return credential.strip()
    readable = request.method in {"GET", "HEAD"} and (
        request.url.path.endswith(STREAM_SUFFIX)
        or request.url.path.startswith("/api/jobs/")
    )
    if readable:
        candidate = request.query_params.get("token", "")
        if candidate.strip():
            return candidate.strip()
    return ""


def unauthorized() -> JSONResponse:
    return JSONResponse(dict(UNAUTHORIZED), status_code=401)


def login_error(error: AccountsError) -> JSONResponse:
    """Map account errors to the transport contract (401/403/429)."""
    details = error.details or {}
    if error.code == "account_locked":
        retry = int(details.get("retry_after") or 0)
        response = JSONResponse(
            {"error": "unauthorized", "code": "account_locked", "retry_after": retry},
            status_code=429,
        )
        if retry:
            response.headers["Retry-After"] = str(retry)
        return response
    if error.code == "account_disabled":
        return JSONResponse({"error": "forbidden", "code": "account_disabled"}, status_code=403)
    return JSONResponse({"error": "unauthorized", "code": "invalid_credentials"}, status_code=401)


def bind_internal_token(request: Request, token: str) -> None:
    """Attach the local adapter credential after the session was verified.

    The existing Studio routes (CSRF check, asset/update/pool plans, the agent
    bridge) still compare ``X-Studio-Token``.  A request that presented a valid
    root session is authorised for the same local user, so the middleware
    replaces any client-supplied value with the process token.  Agent discovery
    and ``/api/v1`` never reach this code.
    """
    headers = [
        (name, value)
        for name, value in request.scope.get("headers", [])
        if name.lower() != b"x-studio-token"
    ]
    headers.append((b"x-studio-token", token.encode("latin-1")))
    request.scope["headers"] = headers


class UiAuth:
    """Verify UI sessions and mint desktop sessions against the root store."""

    def __init__(self, accounts: Accounts):
        self.accounts = accounts

    def account(self, token: str):
        if not token:
            return None
        try:
            return self.accounts.verify(token)
        except AccountsError:
            return None

    def login(self, username: str, password: str):
        return self.accounts.login(username, password, source="ui", channel="local")

    def logout(self, token: str) -> None:
        try:
            self.accounts.logout(token)
        except AccountsError:
            return

    def desktop_session(self):
        """Return a session for the local shell, creating the first admin once."""
        wanted = ensure_desktop_account(self.accounts)
        return self.accounts.issue_local_session(wanted.username, source="desktop", channel="ui")


class DesktopAccount:
    """An account selected for the desktop shell plus a one-time password."""

    def __init__(self, username: str, password: str | None = None):
        self.username = username
        self.password = password


def ensure_desktop_account(accounts: Accounts) -> DesktopAccount:
    """Pick the local account; an empty store requires an install token first."""
    existing = accounts.list()
    active = [item for item in existing if item.get("status") == "active"]
    for item in active:
        if item.get("role") == "admin":
            return DesktopAccount(item["username"])
    if active:
        return DesktopAccount(active[0]["username"])
    if existing:
        raise AccountsError("account_disabled", "no active account is available")
    raise AccountsError(
        "bootstrap_required",
        "run `operonsi account bootstrap-token` and `operonsi account bootstrap` first",
    )

"""Bearer-token authentication and role gates for the v0 HTTP API.

The v0 API reuses the root's own account store and sessions; it never invents
a second identity system. Roles follow the model: ``admin`` (and the legacy
``owner`` bootstrap profile) may invoke everything, ``user`` is treated as the
read-only ``agent`` profile, ``anonymous`` only sees ``/api/bootstrap``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from operon.authorization import role_allows
from typing import Any, Mapping

from operon.accounts import Accounts, AccountsError

from src.web.v0.errors import ApiError

READ_KIND_SUFFIXES = (
    "list",
    "status",
    "verify",
    "describe",
    "help",
    "versions",
    "resolve",
    "show",
    "get",
    "catalog",
)


@dataclass(frozen=True)
class Principal:
    """One authenticated caller."""

    username: str
    role: str
    token: str
    account: Mapping[str, Any] = field(default_factory=dict)

    @property
    def is_operator(self) -> bool:
        return self.role in ("owner", "admin")


def bearer_token(header: str | None) -> str:
    """Extract the token from ``Authorization: Bearer ...`` or raise 401."""
    if not header:
        raise ApiError("unauthorized", "authentication is required")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        raise ApiError("unauthorized", "expected 'Authorization: Bearer <token>'")
    return value.strip()


def authenticate(accounts: Accounts, header: str | None) -> Principal:
    """Verify a bearer token against the account store."""
    token = bearer_token(header)
    try:
        account = accounts.verify(token)
    except AccountsError as error:
        raise ApiError(str(error.code), str(error)) from error
    except Exception as error:  # pragma: no cover - defensive
        raise ApiError("unauthorized", "session is not valid") from error
    if not isinstance(account, Mapping):
        raise ApiError("unauthorized", "session is not valid")
    username = str(account.get("username") or "")
    role = str(account.get("role") or "user")
    return Principal(username=username, role=role, token=token, account=account)


def is_query(spec: Any) -> bool:
    """True when ``spec`` only reads state."""
    kind = str(getattr(spec, "kind", "") or "")
    if kind == "query":
        return True
    if getattr(spec, "mutates", False):
        return False
    return kind.lower().endswith(READ_KIND_SUFFIXES)


def can_execute(principal: Principal, spec: Any) -> bool:
    """Use the same catalog-role policy as the CLI and MCP adapter.

    Visibility and execution are no longer query-only for non-operators: every
    account may use every command the catalog lists for its role.  Tickets,
    scope and per-command validation remain independent gates.
    """
    return role_allows(
        {"role": principal.role, "status": "active"},
        getattr(spec, "roles", ()) or (),
    )


def logout(accounts: Accounts, token: str | None) -> None:
    """Best-effort logout; an expired token is already logged out."""
    if not token:
        return
    try:
        accounts.logout(token)
    except Exception:
        pass

"""Gateway-side access to published plans and one-shot instructions.

The pool directory holds the gateway state, the pool token and the trees this
gateway knows.  Plans and instruction records live one level up, in
``<gateway root>/pool/``, because they are neither connection state nor a
credential:

* plans are immutable documents, addressed by ``<tree_fp>/<scope>/<sha>``;
* instructions are one-shot requests whose response is replayed by key.

This module is the shared seam for the CLI (``operon pool ...``) and the HTTP
surface (``/api/pool/...``), so both adapters read and write the same files.
"""

from __future__ import annotations

import hmac
import os
import socket
import stat
from pathlib import Path
from typing import Any, Mapping

from .instruction import InstructionService
from .plan_store import PlanStore

DEFAULT_GATEWAY = "current"
TOKEN_NAME = "token"


def admission_root(settings=None) -> Path:
    """This host's admission directory.

    Mirrors :func:`operon.managed_pool.locations` without importing it, so plan
    and instruction traffic keeps working while the pool transport modules are
    being reshaped.
    """

    explicit = getattr(settings, "admission_dir", None)
    if explicit:
        return Path(explicit).expanduser()
    from_env = os.environ.get("OPERON_ADMISSION_DIR")
    if from_env:
        return Path(from_env).expanduser()
    return Path.home() / ".operon" / "admission" / socket.gethostname()


def pool_root(settings=None) -> Path:
    """The managed-pool directory (``gateway.json`` and ``token`` live here)."""

    return admission_root(settings) / "managed-pool"


def plan_root(settings=None) -> Path:
    """The gateway root; ``PlanStore`` and instruction records live under it."""

    return admission_root(settings)


def plan_store(settings=None, *, clock=None) -> PlanStore:
    return PlanStore(plan_root(settings), clock=clock)


def instruction_service(settings=None, gateway=None, *, clock=None,
                        **seams) -> InstructionService:
    """Build the instruction service for this gateway.

    ``gateway`` defaults to this gateway (``current``), the same default the
    protocol exposes: users pick a gateway, never "local" versus "remote".
    """

    return InstructionService(plan_root(settings), gateway, clock=clock, **seams)


# ---------------------------------------------------------------------------
# pool token


def token_path(settings=None) -> Path:
    return pool_root(settings) / TOKEN_NAME


def read_pool_token(settings=None) -> str:
    """Return the pool token, or ``""`` when the pool has no token yet."""

    try:
        return token_path(settings).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def write_pool_token(settings=None, value: str | None = None) -> str:
    """Create the pool token (mode ``0600``); never overwrite an existing one."""

    import secrets

    path = token_path(settings)
    token = str(value or read_pool_token(settings) or secrets.token_urlsafe(32))
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token + "\n", encoding="utf-8")
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return token


def check_pool_token(presented: str | None, settings=None) -> bool:
    expected = read_pool_token(settings)
    if not expected or not presented:
        return False
    return hmac.compare_digest(str(presented), expected)


# ---------------------------------------------------------------------------
# rendering


def plan_brief(record: Mapping[str, Any]) -> dict:
    return {
        "plan_id": record.get("plan_id"),
        "tree_fp": record.get("tree_fp"),
        "scope": record.get("scope"),
        "plan_sha256": record.get("plan_sha256"),
        "notes": record.get("notes"),
        "created_at": record.get("created_at"),
        "created_by": record.get("created_by"),
        "expires_at": record.get("expires_at"),
        "revoked": bool(record.get("revoked")),
        "stale": bool(record.get("stale")),
        "latest": bool(record.get("latest")),
    }


def instruction_envelope(response: Mapping[str, Any] | None = None, *, error: Mapping[str, Any] | None = None) -> dict:
    """One response shape for every adapter (no receipts, no retries)."""

    if error is not None:
        return {"status": "error", "error": dict(error), "result": None, "result_ref": None}
    value = dict(response or {})
    value.setdefault("status", "ok" if value.get("instruction_id") else "ok")
    value.setdefault("error", None)
    return value

"""In-process proof that a job submission belongs to a capsule execution.

Every public run enters through :mod:`operon.capsule.session_run`, which builds
a capsule and executes it.  The capsule runner then talks to the ordinary task
service.  Without a marker that submission would be indistinguishable from an
external caller running a graph directly, so the executor seam refuses it.

The marker is a per-execution random token held in a context variable.  It is
never serialized into an HTTP response or a graph document: nobody outside this
process can guess it, and a token minted for one run is invalid in another.
"""

from __future__ import annotations

import secrets
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Mapping

from ..documents import CommandError

CAPSULE_REQUIRED = "capsule_required"
CAPSULE_PROVENANCE_INVALID = "capsule_provenance_invalid"

_ACTIVE: ContextVar[dict[str, str] | None] = ContextVar("operon_capsule_execution", default=None)
_TOKENS: set[str] = set()


def current() -> dict[str, str] | None:
    """The active capsule execution marker, if this call stack is inside one."""
    return _ACTIVE.get()


@contextmanager
def capsule_execution(capsule_id: str, *, run_id: str | None = None):
    """Mark the enclosed calls as executed on behalf of ``capsule_id``."""
    token = secrets.token_hex(16)
    _TOKENS.add(token)
    marker = {"capsule_id": str(capsule_id), "run_id": str(run_id or ""), "token": token}
    previous = _ACTIVE.get()
    _ACTIVE.set(marker)
    try:
        yield marker
    finally:
        _ACTIVE.set(previous)
        _TOKENS.discard(token)


def verify(marker: Any) -> dict[str, str]:
    """Validate an explicit ``{"capsule": {"token": ...}}`` payload marker.

    Tokens are single-use proof of an execution that this process started; a
    forged id (``capsule_id`` alone) never verifies.
    """
    if not isinstance(marker, Mapping) or not marker.get("token"):
        raise CommandError(CAPSULE_REQUIRED, "this execution entry is capsule-only", 422)
    token = str(marker.get("token"))
    if token not in _TOKENS:
        raise CommandError(
            CAPSULE_PROVENANCE_INVALID,
            "the capsule provenance marker is not current in this process",
            422,
        )
    return {"capsule_id": str(marker.get("capsule_id") or ""), "run_id": str(marker.get("run_id") or "")}


def require(*, payload: Mapping[str, Any] | None = None) -> dict[str, str]:
    """Refuse a direct graph run unless it belongs to a capsule execution.

    Called by the executor seam (``TaskService._launch``/``_submit``).  The
    public adapters never reach it without first building and dispatching a
    capsule, so a failure here means some caller found a path around the capsule
    boundary.
    """
    marker = current()
    if marker is None and isinstance(payload, Mapping):
        explicit = payload.get("capsule")
        if explicit is not None:
            marker = verify(explicit)
    if marker is None:
        raise CommandError(
            CAPSULE_REQUIRED,
            "graphs are not executed directly; wrap the run in a capsule first",
            422,
        )
    return marker

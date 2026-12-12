"""Run state vocabulary shared by the capsule runner and remote inventory.

A capsule run moves through a small state machine on the executor.  The wire
contract (``capsule_inventory``) exposes these values verbatim, so they live in
their own module instead of being re-spelled by every caller.
"""

from __future__ import annotations

from enum import Enum


class CapsuleRunState(str, Enum):
    """Lifecycle of one capsule run on a peer."""

    PREPARED = "prepared"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def terminal(self) -> bool:
        """True when the run will not change state without a new submission."""
        return self in {CapsuleRunState.COMPLETED, CapsuleRunState.FAILED,
                        CapsuleRunState.CANCELLED}

    @property
    def succeeded(self) -> bool:
        return self is CapsuleRunState.COMPLETED


_ALIASES = {
    "prepared": CapsuleRunState.PREPARED,
    "pending": CapsuleRunState.PREPARED,
    "queued": CapsuleRunState.PREPARED,
    "submitted": CapsuleRunState.PREPARED,
    "accepted": CapsuleRunState.PREPARED,
    "imported": CapsuleRunState.PREPARED,
    "running": CapsuleRunState.RUNNING,
    "started": CapsuleRunState.RUNNING,
    "executing": CapsuleRunState.RUNNING,
    "completed": CapsuleRunState.COMPLETED,
    "complete": CapsuleRunState.COMPLETED,
    "succeeded": CapsuleRunState.COMPLETED,
    "success": CapsuleRunState.COMPLETED,
    "done": CapsuleRunState.COMPLETED,
    "finished": CapsuleRunState.COMPLETED,
    "failed": CapsuleRunState.FAILED,
    "failure": CapsuleRunState.FAILED,
    "error": CapsuleRunState.FAILED,
    "cancelled": CapsuleRunState.CANCELLED,
    "canceled": CapsuleRunState.CANCELLED,
    "aborted": CapsuleRunState.CANCELLED,
}


def parse(value) -> CapsuleRunState:
    """Best-effort mapping from persisted/wire text to a known state.

    Unknown or missing values are treated as :attr:`CapsuleRunState.PREPARED`
    so a future peer value never crashes a poll cycle; callers that need
    strictness compare against the enum directly.
    """
    if isinstance(value, CapsuleRunState):
        return value
    return _ALIASES.get(str(value or "").strip().lower(), CapsuleRunState.PREPARED)


__all__ = ["CapsuleRunState", "parse"]

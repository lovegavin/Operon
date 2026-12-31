"""Synchronous execution of one plan against one root.

The 1.0.0 model (``docs/design/OPERONSI-MODEL-1.0.0.md``, D18) no longer treats
the root as a polling daemon: a command that arrives over the local socket, the
CLI or MCP is executed by the root immediately, and the caller receives the
receipt in the same exchange.  This module owns that synchronous path: it
submits the envelope through the ordinary mailbox, claims exactly that
envelope, runs the shared handler through :class:`operonsi.root_loop.RootLoop`
(the same executor the daemon uses) and returns the receipt.

Keeping the loop executable separately matters: crash recovery still drains
the mailbox, and both paths must produce identical receipts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .mailbox import Mailbox
from .paths import data_dir
from .root_loop import RootLoop


class HostError(RuntimeError):
    """One synchronous execution failure that the caller must report."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class Host:
    """Execute plans in-process against ``<root>/data``.

    The host reuses :class:`operonsi.mailbox.Mailbox` and
    :class:`operonsi.root_loop.RootLoop`; it adds no new storage and no new
    authorization rule.  It exists so a caller can act on a plan immediately
    instead of waiting for ``operonsi host run`` (or ``operonsi root_loop``) to
    drain the mailbox.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser()
        self.data = data_dir(self.root)
        self.mailbox = Mailbox(self.data)
        self._loop: RootLoop | None = None

    @property
    def loop(self) -> RootLoop:
        if self._loop is None:
            self._loop = RootLoop(self.root)
        return self._loop

    def submit(
        self,
        module: str,
        version: str,
        kind: str,
        payload: Mapping[str, Any],
        *,
        actor: Mapping[str, Any],
        channel: str = "cli",
        origin_extra: Mapping[str, Any] | None = None,
    ) -> dict:
        """Put one envelope into the mailbox and return it."""

        return self.mailbox.submit(
            module,
            version,
            kind,
            payload,
            actor=actor,
            channel=channel,
            origin_extra=origin_extra,
        )

    def execute_claimed(
        self, module: str, version: str, envelope: Mapping[str, Any], *, worker=None
    ) -> tuple[str, dict | None]:
        """Run one already claimed envelope and return ``(status, receipt)``."""

        status = self.loop.process_plan(module, version, envelope, worker=worker)
        if worker is not None:
            return status, self.mailbox.receipt(worker["receipt_id"])
        return status, self.receipt_for(str(envelope.get("plan_id") or ""))

    def receipt_for(self, plan_id: str) -> dict | None:
        """Return the newest receipt for ``plan_id``, or ``None``."""

        if not plan_id:
            return None
        for receipt in reversed(self.mailbox.receipts()):
            if receipt.get("plan_id") == plan_id:
                return receipt
        return None

    def submit_and_run(
        self,
        module: str,
        version: str,
        kind: str,
        payload: Mapping[str, Any],
        *,
        actor: Mapping[str, Any],
        channel: str = "cli",
        origin_extra: Mapping[str, Any] | None = None,
    ) -> tuple[dict, str, dict | None]:
        """Submit, claim this exact envelope, execute it, return the receipt.

        Returns ``(envelope, status, receipt)``.  A claimed envelope that is
        not ours can only appear when another process won the same plan; the
        caller sees :class:`HostError` with ``plan_not_claimed`` instead of a
        receipt from a different plan.
        """

        from .mailbox_recovery import recover_mailbox

        recover_mailbox(self.data)
        envelope = self.submit(
            module,
            version,
            kind,
            payload,
            actor=actor,
            channel=channel,
            origin_extra=origin_extra,
        )
        plan_id = str(envelope.get("plan_id") or "")
        self.mailbox.receipts_store.claim_outcome()
        with self.mailbox.executing(module, version, plan_id) as (claimed, worker):
            if claimed is None or claimed != envelope:
                raise HostError(
                    "plan_not_claimed",
                    "the plan %s was consumed by another executor" % plan_id,
                )
            status, receipt = self.execute_claimed(module, version, claimed, worker=worker)
            return envelope, status, receipt

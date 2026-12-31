"""Root interpreter loop - drain the mailbox and dispatch every plan.

The loop is deliberately small: it claims one envelope at a time from
``$DATA/mailbox/<module>/<version>/inbox``, resolves the acting account,
runs :func:`operonsi.root_modules.handle`, and writes both the console log and
the finish receipt.  A plan that cannot be executed still finishes with a
``failed`` receipt, so the mailbox never holds an envelope the root silently
refuses to answer.

The console text is written through :meth:`operonsi.mailbox.Mailbox.write_console`
rather than a raw file handle: the kernel then applies the same redaction and
truncation rules to root output as to every other module.
"""

from __future__ import annotations

import contextlib
import os
import hashlib
import io
import signal
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Mapping

from .accounts import Accounts, AccountsError
from .mailbox import Mailbox, MailboxError
from .receipts import ReceiptError
from .paths import data_dir, secrets_dir
from .authorization import (
    AuthorizationError, plan_capability, require_admin, retired_history_request, retired_slot_request,
)
from .root_modules import SUCCEEDED, failure, handle

#: Seconds to sleep when a full scan found no envelope.
DEFAULT_INTERVAL = 0.25

#: Console output is buffered in memory until the handler returns; the bound
#: keeps a runaway handler from exhausting RAM before the kernel truncates.
MAX_CONSOLE_BYTES = 256 * 1024

#: Account name used for the console when the envelope names no valid account.
FALLBACK_ACCOUNT = "unknown"

#: Schema of the small file a running executor leaves for ``host.status``.
HOST_SCHEMA = "host/1"


def _now_iso() -> str:
    # UTC timestamp without microseconds, matching the mailbox/receipt shape.
    from datetime import datetime, timezone

    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


class RootLoop:
    """One root interpreter: mailbox in, handler out, receipt back.

    ``root`` is the fixed installation root; state lives under
    ``root/data`` and ``root/secrets`` so the loop matches the layout the root
    CLI already uses.  ``account_resolver`` lets an embedder override the
    account lookup; it must return a public account mapping (or ``None``) for
    an account id.  ``once`` makes :meth:`run_forever` stop after one round.
    """

    def __init__(
        self,
        root: str | Path,
        interval: float = DEFAULT_INTERVAL,
        once: bool = False,
        account_resolver: Callable[[str], Mapping[str, Any] | None] | None = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.data = data_dir(self.root)
        self.secrets = secrets_dir(self.root)
        try:
            self.interval = max(0.0, float(interval))
        except (TypeError, ValueError):
            raise ValueError("interval must be a number of seconds") from None
        self.once = bool(once)
        self.account_resolver = account_resolver
        self.mailbox = Mailbox(self.data)
        self.accounts = Accounts(self.data, self.secrets)
        self._stop = threading.Event()
        self._previous_handlers: dict[int, Any] = {}

    # -- accounts ---------------------------------------------------------

    def _account_table(self) -> dict[str, Mapping[str, Any]]:
        try:
            entries = self.accounts.list()
        except AccountsError:
            return {}
        table: dict[str, Mapping[str, Any]] = {}
        for entry in entries:
            if isinstance(entry, Mapping):
                name = str(entry.get("username") or "")
                if name:
                    table[name] = entry
        return table

    def account(self, account_id: str) -> Mapping[str, Any] | None:
        """Return the public account record for ``account_id``, or ``None``."""

        if not account_id:
            return None
        if self.account_resolver is not None:
            try:
                resolved = self.account_resolver(account_id)
            except Exception:  # noqa: BLE001 - a resolver bug must not stop the loop
                resolved = None
            if isinstance(resolved, Mapping):
                return resolved
        return self._account_table().get(account_id)

    def _authorize(
        self, module: str, version: str, envelope: Mapping[str, Any]
    ) -> tuple[dict | None, str, Mapping[str, Any] | None]:
        """Return ``(failure_result, account_id, account_record)``.

        A non-``None`` failure result means the plan is rejected before the
        handler runs; ``account_id`` is still returned so the console and the
        receipt are written for the claimed envelope.
        """

        actor = envelope.get("actor")
        actor = actor if isinstance(actor, Mapping) else {}
        account_id = str(actor.get("account") or "")
        kind = _plan_kind(envelope)
        if not account_id:
            return (
                failure(module, kind, "unknown_account", "plan has no account in its actor"),
                account_id,
                None,
            )
        record = self.account(account_id)
        if record is None:
            return (
                failure(
                    module, kind, "unknown_account",
                    "no such account: " + account_id,
                ),
                account_id,
                None,
            )
        status = str(record.get("status") or "")
        if status != "active":
            return (
                failure(
                    module, kind, "account_inactive",
                    "account " + account_id + " is " + (status or "not active"),
                ),
                account_id,
                record,
            )
        if "account_created_at" in envelope:
            same_account = bool(record.get("created_at")) and record["created_at"] == envelope["account_created_at"]
        else:
            try:
                same_account = not self.accounts.name_reused(account_id)
            except AccountsError:
                same_account = False
        if not same_account:
            return (
                failure(module, kind, "account_changed", "This plan belongs to an earlier account."),
                account_id,
                record,
            )
        if retired_slot_request(module, envelope.get("plan_type"), envelope.get("payload")):
            return (
                failure(module, kind, "slot_retired", "Slot operations are not supported on this root."),
                account_id,
                record,
            )
        if retired_history_request(module, envelope.get("plan_type"), envelope.get("payload")):
            return (
                failure(module, kind, "history_read_only", "Only historical reads and host status are supported here."),
                account_id,
                record,
            )
        capability = plan_capability(
            envelope.get("plan_type"), module, kind
        )
        if capability:
            try:
                require_admin(record, capability)
            except AuthorizationError as error:
                return (
                    failure(module, kind, "forbidden", error.message),
                    account_id,
                    record,
                )
        return None, account_id, record

    # -- one plan ---------------------------------------------------------

    def process_plan(
        self, module: str, version: str, envelope: Mapping[str, Any], *, worker=None
    ) -> str:
        """Execute one claimed envelope, finish it, and return ``ok``/``failed``."""

        plan_id = str(envelope.get("plan_id") or "")
        started = time.monotonic()
        rejected, account_id, record = self._authorize(module, version, envelope)
        buffer = io.StringIO()
        result: dict[str, Any]

        def log(line):
            print(line, file=buffer)

        log("root loop: module=" + module + " version=" + version + " plan=" + plan_id)
        log("root: " + str(self.root))
        if record is not None:
            log(
                "account: " + account_id
                + " role=" + str(record.get("role") or "")
            )
        if rejected is not None:
            result = rejected
            log("rejected: " + str(rejected.get("message") or rejected.get("code")))
        else:
            try:
                result = handle(
                    envelope,
                    {
                        "root": str(self.root),
                        "console": buffer,
                        "data": str(self.data),
                        "account": account_id,
                        "role": str(record.get("role") or ""),
                        "module": module,
                        "version": version,
                        "plan_type": str(envelope.get("plan_type") or ""),
                    },
                )
            except BaseException as error:  # noqa: BLE001 - loop must survive
                traceback.print_exc(file=buffer)
                result = failure(
                    module, _plan_kind(envelope), "handler_crashed",
                    "handler raised " + type(error).__name__ + ": " + str(error),
                )
            log("result: " + str(result.get("status")))
        console_path, console_sha256 = self._write_console(
            account_id, module, version, plan_id, buffer.getvalue()
        )
        detail = dict(result)
        if console_path:
            detail["console_path"] = console_path
        status = "ok" if result.get("status") == SUCCEEDED else "failed"
        duration_ms = int((time.monotonic() - started) * 1000)
        try:
            self.mailbox.finish(
                module,
                version,
                envelope,
                status=status,
                detail=detail,
                console_sha256=console_sha256,
                duration_ms=duration_ms,
                worker=worker,
            )
        except (ReceiptError, OSError) as error:
            raise MailboxError(
                "receipt_unavailable",
                f"Could not confirm the receipt for {plan_id}. Check this command before retrying.",
            ) from error
        except MailboxError as error:
            print(
                "root loop: could not finish " + plan_id + ": " + str(error),
                file=sys.stderr,
            )
            return "failed"
        return status

    def _write_console(
        self,
        account_id: str,
        module: str,
        version: str,
        plan_id: str,
        text: str,
    ) -> tuple[str | None, str | None]:
        """Persist one console log; return ``(path, sha256)``.

        The account name comes from the envelope and may be unusable as a
        mailbox path; in that case the log is filed under a fixed fallback
        name so the plan still has console evidence.
        """

        candidates = [account_id, FALLBACK_ACCOUNT] if account_id else [FALLBACK_ACCOUNT]
        for name in candidates:
            try:
                path = self.mailbox.write_console(
                    name, module, version, plan_id, text, max_bytes=MAX_CONSOLE_BYTES
                )
            except (MailboxError, OSError):
                continue
            try:
                digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            except OSError:
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            return str(path), digest
        return None, None

    # -- rounds -----------------------------------------------------------

    def pending(self) -> list[tuple[str, str]]:
        """Modules and versions that currently have an inbox entry."""

        try:
            return list(self.mailbox.pending_modules())
        except MailboxError:
            return []

    def run_once(self) -> int:
        """Drain one round of pending plans; return how many were processed."""

        from .mailbox_recovery import recover_mailbox

        recover_mailbox(self.data)
        processed = 0
        for module, version in self.pending():
            while not self._stop.is_set():
                try:
                    with self.mailbox.executing(module, version) as (envelope, worker):
                        if envelope is None:
                            break
                        self.process_plan(module, version, envelope, worker=worker)
                        processed += 1
                except MailboxError:
                    break
        return processed

    def run_forever(self) -> int:
        """Process plans until SIGINT; return the number processed."""

        total = 0
        state_path = self.announce_host()
        self._install_signal_handlers()
        try:
            while not self._stop.is_set():
                try:
                    count = self.run_once()
                except KeyboardInterrupt:
                    self._stop.set()
                    break
                total += count
                if self.once:
                    break
                if count == 0:
                    self._stop.wait(self.interval)
        finally:
            self._restore_signal_handlers()
            if self.once:
                # Keep a closed record behind: ``host status`` must be able to
                # report what a one-shot run did, not just forget it happened.
                self.record_host_finish(state_path, executed=total)
            else:
                self.withdraw_host(state_path)
        return total

    # -- host state --------------------------------------------------------

    def host_state_path(self) -> Path:
        # The file ``operonsi host status`` reads; one running executor at a time.
        return self.data / "root" / "host.json"

    def announce_host(self) -> Path:
        # Write pid/start/interval so a later ``host status`` can tell whether
        # the foreground executor is still alive.
        import json

        path = self.host_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "schema": HOST_SCHEMA,
            "state": "running",
            "pid": os.getpid(),
            "root": str(self.root),
            "started_at": _now_iso(),
            "interval": self.interval,
        }
        temp = path.with_suffix(".json.tmp")
        with open(temp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(document, handle, sort_keys=True)
        os.replace(temp, path)
        return path

    def record_host_finish(self, path: Path | None = None, executed: int = 0) -> None:
        # A one-shot run leaves a closed host record: same pid, state stopped,
        # plus when it finished and how many plans it drained.
        import json

        path = path or self.host_state_path()
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            document = {"schema": HOST_SCHEMA, "pid": os.getpid(), "root": str(self.root)}
        if not isinstance(document, dict):
            document = {"schema": HOST_SCHEMA, "pid": os.getpid(), "root": str(self.root)}
        document.update(
            {
                "schema": HOST_SCHEMA,
                "state": "stopped",
                "finished_at": _now_iso(),
                "executed": int(executed),
            }
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".json.tmp")
        with open(temp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(document, handle, sort_keys=True)
        os.replace(temp, path)

    def withdraw_host(self, path: Path | None = None) -> None:
        # Only the process that wrote the file removes it.
        import json

        path = path or self.host_state_path()
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(document, dict) and document.get("pid") == os.getpid():
            with contextlib.suppress(OSError):
                path.unlink()

    # -- signals ----------------------------------------------------------

    def stop(self) -> None:
        """Ask the running loop to stop after the current plan."""

        self._stop.set()

    def _install_signal_handlers(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        for name in ("SIGINT", "SIGTERM"):
            number = getattr(signal, name, None)
            if number is None:
                continue
            try:
                self._previous_handlers[int(number)] = signal.getsignal(number)
                signal.signal(number, self._handle_signal)
            except (OSError, RuntimeError, ValueError):
                self._previous_handlers.pop(int(number), None)

    def _restore_signal_handlers(self) -> None:
        while self._previous_handlers:
            number, previous = self._previous_handlers.popitem()
            try:
                signal.signal(number, previous)
            except (OSError, RuntimeError, ValueError):
                pass

    def _handle_signal(self, number: int, frame: Any) -> None:
        self._stop.set()
        try:
            name = signal.Signals(number).name
        except ValueError:
            name = str(number)
        print(
            "root loop: " + name + " received; finishing the current plan",
            file=sys.stderr,
        )


def _plan_kind(envelope: Mapping[str, Any]) -> str:
    payload = envelope.get("payload")
    if isinstance(payload, Mapping):
        kind = payload.get("kind") or payload.get("action")
        if isinstance(kind, str) and kind:
            return kind
    return str(envelope.get("plan_type") or "")


__all__ = ["DEFAULT_INTERVAL", "FALLBACK_ACCOUNT", "MAX_CONSOLE_BYTES", "RootLoop"]


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Run the OperonSI root interpreter loop.")
    parser.add_argument("--root", default=os.environ.get("OPERONSI_ROOT") or str(Path.home() / ".operonsi"),
                        help="root installation directory")
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL,
                        help="seconds between empty polls")
    parser.add_argument("--once", action="store_true", help="finish after one round")
    args = parser.parse_args(argv)
    RootLoop(args.root, interval=args.interval, once=args.once).run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

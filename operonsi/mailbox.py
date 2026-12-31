"""Mailbox kernel for OperonSI 1.0.0 (model sections 7 and 8).

There is one mailbox per module version under
``<data_root>/mailbox/<module>/<version>/{inbox,running,done}/``. The root
process is the only writer of ``inbox/``; module interpreters read from it
through this kernel. Receipts are stored per kind under
``<data_root>/receipts/<kind>/<id>.json`` together with an append-only copy
index in ``receipts/index.json``.

The module has no dependency on the rest of the application: the root loop,
the CLI adapter and module interpreters can all import it directly. It is
stdlib-only.
"""

from __future__ import annotations

import calendar
import copy
import hashlib
import json
import os
import re
import threading
import uuid
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .authorization import retired_history_request, retired_slot_request
from .receipts import ReceiptError, ReceiptStore, iso_utc as _receipt_iso_utc

ENVELOPE_VERSION = "envelope/1"
RECEIPT_VERSION = "receipt/1"

# Includes historical types so inbox entries can be claimed and settled once.
PLAN_TYPES = {
    "slot-install",
    "slot-uninstall",
    "slot-build",
    "library-install",
    "library-uninstall",
    "library-build",
    "library-deploy-assets",
    "asset-plan",
    "asset-query",
    "asset-install",
    "asset-add",
    "asset-remove",
    "asset-resolve",
    "graph",
    "graph-delete",
    "graph-list",
    "graph-show",
    "capsule-build",
    "capsule-remove",
    "run",
    "run-remote",
    "run-resume",
    "run-cancel",
    "run-status",
    "run-journal",
    "module-command",
    "capsule-import",
    "capsule-export",
    "instruction",
    "slot-pack",
    "env-status",
    "env-resolve",
    "asset-list",
    "capsule-query",
    "capsule-verify",
    "library-query",
    "slot-query",
    "library-fetch-assets",
    "library-fetch-status",
    "library-verify-assets",
}

STATES = ("inbox", "running", "done")

CONSOLE_TRUNCATION_MARKER = "[console truncated]\n"

DIR_MODE = 0o700
FILE_MODE = 0o600

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_ENTRY_PATTERN = re.compile(r"^(\d{20})-([A-Za-z0-9][A-Za-z0-9._-]{0,63})\.json$")
_SECRET_PATTERN = re.compile(r"(password|token|secret|key)(\s*[:=]\s*)\S+", re.IGNORECASE)
_SECRET_VALUE = "[redacted]"
_SECRET_TOKEN = re.compile(
    r"\b(?:bst1|ses1|rec1|mcp1|elev1|rses1)_[0-9a-f]{16,}\b",
    re.IGNORECASE,
)


class MailboxError(Exception):
    """A stable machine-readable mailbox error (``code`` is the contract)."""

    def __init__(self, code, message=""):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}" if message else code)

    def to_dict(self):
        return {"code": self.code, "message": self.message}


def redact(text):
    """Mask obvious credentials before console text is written to disk."""

    if not isinstance(text, str):
        text = str(text)
    text = _SECRET_PATTERN.sub(
        lambda match: match.group(1) + match.group(2) + _SECRET_VALUE, text
    )
    return _SECRET_TOKEN.sub(_SECRET_VALUE, text)


def _chmod(path, mode):
    if os.name != "posix":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _fsync_dir(path):
    if os.name != "posix":
        return
    try:
        handle = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)


def _canonical_bytes(value):
    """Canonical JSON used for payload digests (sorted keys, UTF-8, compact)."""

    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _iso_utc(value):
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _check_name(value, kind):
    if (
        not isinstance(value, str)
        or not value
        or ".." in value
        or not _NAME_PATTERN.fullmatch(value)
    ):
        raise MailboxError(
            f"invalid_{kind}",
            f"{kind} must match {_NAME_PATTERN.pattern} and must not contain '..'",
        )
    return value


def _check_actor(actor):
    if not isinstance(actor, dict):
        raise MailboxError("invalid_actor", "actor must be an object")
    account = actor.get("account")
    role = actor.get("role")
    if not isinstance(account, str) or not account:
        raise MailboxError("invalid_actor", "actor.account must be a non-empty string")
    if not isinstance(role, str) or not role:
        raise MailboxError("invalid_actor", "actor.role must be a non-empty string")
    return {"account": account, "role": role}


def _plan_id_from_name(name):
    match = _ENTRY_PATTERN.fullmatch(name)
    return match.group(2) if match else None


class Mailbox:
    """One mailbox tree plus its receipt and console stores."""

    def __init__(self, data_root, *, clock=None):
        self.data_root = Path(data_root)
        self.root = self.data_root / "mailbox"
        self.receipt_root = self.data_root / "receipts"
        self.receipts_store = ReceiptStore(self.data_root)
        self.log_root = self.data_root / "logs"
        self._clock = clock
        self._lock = threading.RLock()
        self._last_stamp = 0

    # -- clocks
    def _now(self):
        value = self._clock() if self._clock is not None else None
        if value is None:
            return datetime.now(timezone.utc)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
        return datetime.fromtimestamp(float(value), tz=timezone.utc)

    def _stamp(self, now):
        """Monotonic nanosecond stamp ordering entries inside one mailbox."""

        stamp = calendar.timegm(now.utctimetuple()) * 1_000_000_000 + now.microsecond * 1000
        self._last_stamp = max(stamp, self._last_stamp + 1)
        return self._last_stamp

    # -- paths
    def _state_dir(self, module, version, state):
        return self.root / module / version / state

    def _entry_name(self, stamp, plan_id):
        return f"{stamp:020d}-{plan_id}.json"

    def _entry_names(self, directory):
        if not directory.is_dir():
            return []
        names = []
        for entry in directory.iterdir():
            if entry.is_file() and _plan_id_from_name(entry.name) is not None:
                names.append(entry.name)
        return sorted(names)

    def _ensure_dir(self, path):
        path = Path(path)
        missing = []
        current = path
        while not current.exists():
            missing.append(current)
            parent = current.parent
            if parent == current:
                break
            current = parent
        path.mkdir(parents=True, exist_ok=True)
        for item in reversed(missing):
            _chmod(item, DIR_MODE)
        return path

    def _atomic_write(self, path, data):
        path = Path(path)
        staging = self._ensure_dir(self.root / ".staging")
        temporary = staging / f"{uuid.uuid4().hex}.tmp"
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            handle = os.open(temporary, flags, FILE_MODE)
            try:
                view = memoryview(data)
                while view:
                    written = os.write(handle, view)
                    if written <= 0:
                        raise OSError("short write")
                    view = view[written:]
                os.fsync(handle)
            finally:
                os.close(handle)
            _chmod(temporary, FILE_MODE)
            self._ensure_dir(path.parent)
            os.replace(temporary, path)
            _fsync_dir(path.parent)
        except BaseException:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise

    def _write_json(self, path, document):
        payload = json.dumps(
            document, ensure_ascii=False, sort_keys=True, indent=2
        ).encode("utf-8") + b"\n"
        self._atomic_write(path, payload)

    def _read_json(self, path, code):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                document = json.load(handle)
        except (OSError, ValueError) as exc:
            raise MailboxError(code, f"{path}: {exc}") from exc
        if not isinstance(document, dict):
            raise MailboxError(code, f"{path}: expected a JSON object")
        return document

    def _read_envelope(self, path):
        document = self._read_json(path, "envelope_corrupt")
        for key in (
            "envelope_version",
            "plan_id",
            "plan_type",
            "module",
            "module_version",
            "actor",
            "submitted_at",
            "origin",
            "payload",
            "payload_sha256",
        ):
            if key not in document:
                raise MailboxError("envelope_corrupt", f"{path}: missing field {key}")
        if not isinstance(document["payload"], dict):
            raise MailboxError("envelope_corrupt", f"{path}: payload must be an object")
        if not isinstance(document["plan_type"], str) or document["plan_type"] not in PLAN_TYPES:
            raise MailboxError("envelope_corrupt", f"{path}: unknown plan type")
        return document

    # -- submission
    def submit(
        self,
        module,
        version,
        plan_type,
        payload,
        *,
        actor,
        channel="cli",
        remote=None,
        plan_id=None,
        origin_extra=None,
    ):
        module = _check_name(module, "module")
        version = _check_name(version, "version")
        if retired_slot_request(module, plan_type, payload):
            raise MailboxError("slot_retired", "Slot operations are not supported on this root.")
        if not isinstance(plan_type, str) or plan_type not in PLAN_TYPES:
            raise MailboxError("invalid_plan_type", f"unknown plan type: {plan_type!r}")
        if not isinstance(payload, dict):
            raise MailboxError("invalid_payload", "payload must be a JSON object")
        if retired_history_request(module, plan_type, payload):
            raise MailboxError("history_read_only", "Only historical reads and host status are supported here.")
        try:
            digest = hashlib.sha256(_canonical_bytes(payload)).hexdigest()
        except (TypeError, ValueError) as exc:
            raise MailboxError("invalid_payload", str(exc)) from exc
        if plan_id is None:
            plan_id = uuid.uuid4().hex
        else:
            plan_id = _check_name(plan_id, "plan_id")
        if not isinstance(channel, str) or not channel:
            raise MailboxError("invalid_channel", "channel must be a non-empty string")
        if remote is not None and not isinstance(remote, str):
            raise MailboxError("invalid_remote", "remote must be a string or None")
        if origin_extra is not None and not isinstance(origin_extra, dict):
            raise MailboxError("invalid_origin", "origin_extra must be a JSON object")
        try:
            if origin_extra:
                _canonical_bytes(origin_extra)
        except (TypeError, ValueError) as exc:
            raise MailboxError("invalid_origin", str(exc)) from exc
        account_created_at = actor.get("account_created_at") if isinstance(actor, dict) else None
        actor = _check_actor(actor)

        with self._mutation():
            if self._find_entry(module, version, plan_id) is not None:
                raise MailboxError("plan_id_exists", f"plan_id already submitted: {plan_id}")
            now = self._now()
            stamp = self._stamp(now)
            origin = {"channel": channel, "remote": remote}
            if origin_extra:
                origin.update(copy.deepcopy(origin_extra))
            envelope = {
                "envelope_version": ENVELOPE_VERSION,
                "plan_id": plan_id,
                "plan_type": plan_type,
                "module": module,
                "module_version": version,
                "actor": actor,
                "submitted_at": _iso_utc(now),
                "origin": origin,
                "payload": copy.deepcopy(payload),
                "payload_sha256": digest,
            }
            if account_created_at:
                envelope["account_created_at"] = account_created_at
            inbox = self._ensure_dir(self._state_dir(module, version, "inbox"))
            entry = inbox / self._entry_name(stamp, plan_id)
            self._write_json(entry, envelope)
            return copy.deepcopy(envelope)

    @contextmanager
    def _mutation(self):
        from .engine.fs import FileLock
        from .mailbox_recovery import _identity

        with self._lock:
            _identity(self._ensure_dir(self.root), directory=True)
            lock = self.root / ".claim.lock"
            if os.path.lexists(lock):
                _identity(lock)
            with FileLock(lock):
                yield

    def _find_entry(self, module, version, plan_id):
        for state in STATES:
            directory = self._state_dir(module, version, state)
            for name in self._entry_names(directory):
                if _plan_id_from_name(name) == plan_id:
                    return directory / name
        return None

    # -- reading and claiming
    def list(self, module, version, state="inbox"):
        module = _check_name(module, "module")
        version = _check_name(version, "version")
        if state not in STATES:
            raise MailboxError("invalid_state", f"unknown mailbox state: {state!r}")
        directory = self._state_dir(module, version, state)
        return [self._read_envelope(directory / name) for name in self._entry_names(directory)]

    def list_all(self, state="inbox"):
        """List envelopes across every module/version mailbox in one state."""

        if state not in STATES:
            raise MailboxError("invalid_state", f"unknown mailbox state: {state!r}")
        envelopes = []
        if self.root.is_dir():
            for module_dir in sorted(self.root.iterdir()):
                if not module_dir.is_dir():
                    continue
                for version_dir in sorted(module_dir.iterdir()):
                    if not version_dir.is_dir():
                        continue
                    directory = version_dir / state
                    for name in self._entry_names(directory):
                        envelopes.append(self._read_envelope(directory / name))
        envelopes.sort(key=lambda item: str(item.get("submitted_at") or ""))
        return envelopes

    @contextmanager
    def executing(self, module, version, plan_id=None):
        """Keep the OS lease while a host or polling loop processes this entry."""
        with ExitStack() as stack:
            result = self.claim(module, version, plan_id=plan_id, _stack=stack)
            yield result if result is not None else (None, None)

    def claim(self, module, version, plan_id=None, *, _stack=None):
        # Claim the oldest pending envelope, or exactly ``plan_id``.  The
        # polling loop takes whatever is oldest; a synchronous executor claims
        # the one plan it just submitted so two executors cannot answer the
        # same command.
        module = _check_name(module, "module")
        version = _check_name(version, "version")
        if plan_id is not None:
            plan_id = _check_name(plan_id, "plan_id")
        from .mailbox_recovery import _identity, hold_claim, marker_for

        with self._mutation():
            inbox = self._state_dir(module, version, "inbox")
            names = self._entry_names(inbox)
            if not names:
                return None
            _identity(inbox, directory=True)
            running = self._ensure_dir(self._state_dir(module, version, "running"))
            _identity(running, directory=True)
            done = self._state_dir(module, version, "done")
            if os.path.lexists(done):
                _identity(done, directory=True)
            running_ids = {
                _plan_id_from_name(name) for name in self._entry_names(running)
            }
            done_ids = {_plan_id_from_name(name) for name in self._entry_names(done)}
            for name in names:
                candidate = _plan_id_from_name(name)
                if candidate is None or candidate in running_ids or candidate in done_ids:
                    continue
                if plan_id is not None and candidate != plan_id:
                    continue
                source, target = inbox / name, running / name
                # Only recovery may release a prior reservation, after checking
                # the original command. Don't block other valid inbox entries.
                if os.path.lexists(target) or os.path.lexists(marker_for(self, module, version, name)):
                    continue
                worker = None
                if _stack is not None:
                    worker = _stack.enter_context(hold_claim(self, source, module, version))
                try:
                    os.replace(source, target)
                except FileNotFoundError:
                    continue
                item = self._read_envelope(target)
                if worker is not None:
                    from .mailbox_recovery import verify_running

                    verify_running(self, target, worker, item)
                    return item, worker
                return item
            return None

    # -- finishing
    def _archive(self, module, version, name):
        source = self._state_dir(module, version, "running") / name
        done = self._ensure_dir(self._state_dir(module, version, "done"))
        if (done.resolve() != Path(os.path.abspath(done)) or os.path.lexists(done / name)):
            raise MailboxError("claim_conflict", "Cannot archive this mailbox command")
        os.replace(source, done / name)

    def finish(
        self,
        module,
        version,
        envelope,
        *,
        status="ok",
        detail=None,
        console_sha256=None,
        duration_ms=None,
        worker=None,
    ):
        # Manual clients can race to finish a raw claim without a worker lease.
        with self._mutation():
            return self._finish(module, version, envelope, status, detail,
                                console_sha256, duration_ms, worker)

    def _finish(self, module, version, envelope, status, detail, console_sha256, duration_ms, worker):
        module = _check_name(module, "module")
        version = _check_name(version, "version")
        if status not in ("ok", "failed") and not (worker and status == "interrupted"):
            raise MailboxError("invalid_status", f"status must be 'ok' or 'failed': {status!r}")
        if isinstance(envelope, dict):
            plan_id = envelope.get("plan_id")
        elif isinstance(envelope, str):
            plan_id = envelope
        else:
            raise MailboxError("invalid_envelope", "envelope must be an object or a plan_id")
        plan_id = _check_name(plan_id, "plan_id")
        try:
            json.dumps(detail)
        except (TypeError, ValueError) as exc:
            raise MailboxError("invalid_detail", str(exc)) from exc
        if console_sha256 is not None and not isinstance(console_sha256, str):
            raise MailboxError("invalid_console_sha256", "console_sha256 must be a string or None")
        if duration_ms is not None and (
            isinstance(duration_ms, bool) or not isinstance(duration_ms, (int, float))
        ):
            raise MailboxError("invalid_duration", "duration_ms must be a number or None")

        running = self._state_dir(module, version, "running")
        name = self._entry_named_plan(running, plan_id)
        if name is None:
            done = self._state_dir(module, version, "done")
            if self._entry_named_plan(done, plan_id) is not None:
                existing = self._find_receipt_for_plan(plan_id)
                if existing is not None:
                    return existing
            raise MailboxError("envelope_not_found", f"no running envelope: {plan_id}")
        from .mailbox_recovery import marker_for, verify_running

        if worker is not None:
            verify_running(self, running / name, worker, envelope)
        elif os.path.lexists(marker_for(self, module, version, name)):
            raise MailboxError("claim_conflict", "The command belongs to an executor")
        document = self._read_envelope(running / name)
        receipt_id = worker["receipt_id"] if worker else "rcp1_" + uuid.uuid4().hex
        started_at = _receipt_iso_utc(self._now())
        plan_type = document["plan_type"]
        actor = document.get("actor") or {}
        account = actor.get("account", "") if isinstance(actor, dict) else ""
        root_id = ""
        try:
            from .tree_registry import root_id as installation_root_id

            root_id = installation_root_id(self.data_root.parent)
        except Exception:
            root_id = ""
        try:
            from . import __version__ as application_version

            build = str(application_version)
        except Exception:
            build = ""
        legacy = {
            "receipt_version": RECEIPT_VERSION,
            "id": receipt_id,
            "kind": plan_type,
            "status": status,
            "actor": document["actor"],
            "origin": document["origin"],
            "detail": detail,
            "created_at": started_at,
            "console_sha256": console_sha256,
            "duration_ms": duration_ms,
        }
        if "account_created_at" in document:
            legacy["account_created_at"] = document["account_created_at"]
        fields = dict(
            command=plan_type,
            target="local",
            state="succeeded" if status == "ok" else status,
            error=({"code": detail["code"], "message": detail["message"]}
                   if status == "interrupted" else None),
            plan_id=plan_id,
            plan_sha256=str(document.get("payload_sha256", "") or ""),
            steps=[],
            artifacts=[],
            console={
                "path": "",
                "bytes": 0,
                "truncated": False,
                "tail_sha256": console_sha256 or "",
            },
            executor={"root_id": root_id, "account": account, "build": build},
            started_at=started_at,
            finished_at=started_at,
            receipt_id=receipt_id,
            extra=legacy,
        )
        try:
            receipt = self.receipts_store.write(**fields)
        except (OSError, ReceiptError):
            if worker is None:
                raise
            from .mailbox_recovery import confirmed_receipt

            # Retry only the append, never the handler. A record may have
            # reached disk even if updating the index raised an exception.
            verify_running(self, running / name, worker, envelope)
            self.receipts_store.recover_publication()
            receipt = confirmed_receipt(self.receipts_store, worker, document)
            if receipt is None:
                receipt = self.receipts_store.write(**fields)
            elif receipt["state"] == fields["state"] and receipt.get("detail") == detail:
                self.receipts_store.capture_id(receipt_id)
            else:
                raise
        if worker is not None:
            verify_running(self, running / name, worker, envelope)
        try:
            self._archive(module, version, name)
        except OSError:
            # A later scan can retry the rename without executing the command again.
            if worker is None:
                raise
            verify_running(self, running / name, worker, envelope)
        return receipt

    def _entry_named_plan(self, directory, plan_id):
        for name in self._entry_names(directory):
            if _plan_id_from_name(name) == plan_id:
                return name
        return None

    # -- receipts
    def _read_index(self):
        try:
            return self.receipts_store._read_index()
        except (OSError, ReceiptError):
            return []

    def _receipt_dirs(self):
        if not self.receipt_root.is_dir():
            return []
        return sorted(
            entry
            for entry in self.receipt_root.iterdir()
            if entry.is_dir() and _NAME_PATTERN.fullmatch(entry.name)
        )

    def _receipt_files(self):
        for directory in self._receipt_dirs():
            for entry in sorted(directory.iterdir()):
                if not entry.is_file() or not entry.name.endswith(".json"):
                    continue
                if _NAME_PATTERN.fullmatch(entry.name[:-5]):
                    yield entry

    def _find_receipt_for_plan(self, plan_id):
        for item in reversed(self._read_index()):
            if not isinstance(item, dict) or item.get("plan_id") != plan_id:
                continue
            receipt_id = item.get("receipt_id") or item.get("id")
            if not receipt_id:
                continue
            if item.get("receipt_id"):
                document = self.receipt(receipt_id)
                if document is not None:
                    return document
            return item
        for path in self._receipt_files():
            document = self._read_json(path, "receipt_corrupt")
            if document.get("plan_id") == plan_id:
                return document
        return None

    def receipts(self, kind=None):
        if kind is None:
            directories = self._receipt_dirs()
        else:
            kind = _check_name(kind, "kind")
            directory = self.receipt_root / kind
            directories = [directory] if directory.is_dir() else []
        documents = []
        for directory in directories:
            for name in sorted(directory.iterdir()):
                if not name.is_file() or not name.name.endswith(".json"):
                    continue
                if not _NAME_PATTERN.fullmatch(name.name[:-5]):
                    continue
                documents.append(self._read_json(name, "receipt_corrupt"))
        documents.sort(key=lambda item: (str(item.get("created_at", "")), str(item.get("id", ""))))
        return documents

    def receipt(self, receipt_id):
        receipt_id = _check_name(receipt_id, "receipt_id")
        for directory in self._receipt_dirs():
            path = directory / f"{receipt_id}.json"
            if path.is_file():
                return self._read_json(path, "receipt_corrupt")
        return None

    # -- discovery
    def pending_modules(self):
        if not self.root.is_dir():
            return []
        pending = []
        for module_dir in sorted(self.root.iterdir()):
            if not module_dir.is_dir() or not _NAME_PATTERN.fullmatch(module_dir.name):
                continue
            for version_dir in sorted(module_dir.iterdir()):
                if not version_dir.is_dir() or not _NAME_PATTERN.fullmatch(version_dir.name):
                    continue
                if self._entry_names(version_dir / "inbox"):
                    pending.append((module_dir.name, version_dir.name))
        return pending

    # -- console logs
    def console_path(self, account, module, version, plan_id):
        account = _check_name(account, "account")
        module = _check_name(module, "module")
        version = _check_name(version, "version")
        plan_id = _check_name(plan_id, "plan_id")
        return self.log_root / account / module / version / plan_id / "console.txt"

    def write_console(
        self, account, module, version, plan_id, text, *, max_bytes=10 * 1024 * 1024
    ):
        if isinstance(text, (bytes, bytearray)):
            text = bytes(text).decode("utf-8", errors="replace")
        payload = redact(text).encode("utf-8")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
            raise MailboxError("invalid_max_bytes", "max_bytes must be a positive integer")
        path = self.console_path(account, module, version, plan_id)
        self._ensure_dir(path.parent)
        existing = path.read_bytes() if path.is_file() else b""
        merged = existing + payload
        if len(merged) > max_bytes:
            marker = CONSOLE_TRUNCATION_MARKER.encode("utf-8")
            keep = max_bytes - len(marker)
            if keep > 0:
                merged = marker + merged[-keep:]
            else:
                merged = merged[-max_bytes:]
        self._atomic_write(path, merged)
        _chmod(path, FILE_MODE)
        return path

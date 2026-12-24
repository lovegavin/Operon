"""Operon receipt store (``receipt/1``).

Receipt documents live under ``<data>/receipts/<family>/<receipt_id>.json``
and are indexed by ``<data>/receipts/index.json``.  Every receipt is chained to
its predecessor with ``prev_sha256`` and sealed with ``sha256`` so a rewritten,
reordered or removed document is detectable.  Built-in commands and module
executors both write through :class:`ReceiptStore`; ``receipt ls/show/wait``
read through it as well.  Legacy ``receipt_version`` documents written by the
earlier mailbox kernel stay readable.
"""

from __future__ import annotations

import copy
import errno
import hashlib
import json
import math
import os
import re
import stat
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .authorization import is_admin

RECEIPT_SCHEMA = "receipt/1"
RECEIPT_VERSION = "receipt/1"
RECEIPT_ID_PREFIX = "rcp1_"
RECEIPT_ID_HEX = 32
ZERO_SHA256 = "0" * 64

#: States from the run state machine (model section 8.2).  Built-in commands
#: only use ``succeeded``/``failed``; module receipts may use all of them.
STATES = (
    "queued",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    "interrupted",
)

_ID_PATTERN = re.compile(
    r"^(?:%s[0-9a-fA-F]{%d}|[0-9a-fA-F]{%d})$"
    % (re.escape(RECEIPT_ID_PREFIX), RECEIPT_ID_HEX, RECEIPT_ID_HEX)
)
_FAMILY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

_RESERVED_KEYS = frozenset(
    {
        "schema",
        "receipt_id",
        "plan_id",
        "plan_sha256",
        "run_id",
        "command",
        "target",
        "state",
        "steps",
        "artifacts",
        "console",
        "error",
        "executor",
        "started_at",
        "finished_at",
        "seq",
        "prev_sha256",
        "sha256",
    }
)


class ReceiptError(ValueError):
    """A receipt could not be written or read."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# -- helpers ----------------------------------------------------------


def canonical_bytes(payload):
    """Canonical JSON bytes used for digests and seals."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_of(payload):
    """SHA-256 hex digest of one canonical JSON value."""
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def new_receipt_id():
    return RECEIPT_ID_PREFIX + uuid.uuid4().hex


def iso_utc(moment=None):
    """ISO-8601 UTC timestamp with millisecond precision and ``Z``."""
    if moment is None:
        moment = datetime.now(timezone.utc)
    if isinstance(moment, str):
        return moment
    if not isinstance(moment, datetime):
        raise ReceiptError("invalid_timestamp", "timestamp must be datetime or str")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (moment.microsecond // 1000)


def _check_family(family):
    if not isinstance(family, str) or not _FAMILY_PATTERN.fullmatch(family):
        raise ReceiptError("invalid_receipt_family", "invalid receipt family: %r" % (family,))
    return family


def _normalise_console(console):
    empty = {"path": "", "bytes": 0, "truncated": False, "tail_sha256": ""}
    if console is None:
        return empty
    if not isinstance(console, dict):
        raise ReceiptError("invalid_console", "console must be an object or None")
    document = copy.deepcopy(console)
    document.setdefault("path", "")
    document.setdefault("bytes", 0)
    document.setdefault("truncated", False)
    document.setdefault("tail_sha256", "")
    return document


def _normalise_error(error):
    if error is None:
        return None
    if not isinstance(error, dict):
        raise ReceiptError("invalid_error", "error must be an object or None")
    document = copy.deepcopy(error)
    if not isinstance(document.get("code"), str) or not document.get("code"):
        raise ReceiptError("invalid_error", "error.code must be a non-empty string")
    document.setdefault("message", "")
    return document


def _normalise_executor(executor):
    if executor is None:
        return {"root_id": "", "account": "", "build": ""}
    if not isinstance(executor, dict):
        raise ReceiptError("invalid_executor", "executor must be an object or None")
    document = copy.deepcopy(executor)
    document.setdefault("root_id", "")
    document.setdefault("account", "")
    document.setdefault("build", "")
    return document


class _CapturedIds(list):
    # Mailbox ownership survives a write failure even before an ID is published.
    claimed = False


_capture = ContextVar("operon_receipt_capture", default=None)


def is_receipt_result(command, document):
    """A failed operation can itself be the result of a successful history read."""
    return (command in ("receipt.show", "receipt.wait") and isinstance(document, dict)
            and bool(document.get("receipt_id")) and bool(document.get("state")))


def owner_account(document: dict[str, Any]) -> str | None:
    """Logical receipt owner; legacy receipts fall back to their executor.

    Delegated receipts name the initiating/requester account separately from the
    executor root/account that performed the work.  Older receipts predate that
    metadata and keep their established executor-owned behaviour.
    """
    for key in ("owner", "requester", "initiator"):
        if key not in document:
            continue
        value = document.get(key)
        if isinstance(value, dict):
            account = value.get("account") or value.get("username") or value.get("name")
        elif isinstance(value, str):
            account = value
        else:
            account = None
        return account if isinstance(account, str) and account else None
    executor = document.get("executor")
    if isinstance(executor, dict):
        account = executor.get("account") or executor.get("username") or executor.get("name")
        if isinstance(account, str) and account:
            return account
    return None


class HistoryAccess:
    """Match local receipts, mailbox entries and their live task views to one login."""

    def __init__(self, accounts, account):
        self.username = account["username"]
        self.created_at = account.get("created_at")
        self.admin = is_admin(account)
        self.allow_unbound = not self.admin and not accounts.name_reused(self.username)

    def _owns(self, username, record):
        if self.admin:
            return True
        if not username or username != self.username:
            return False
        # Old records identify the account only by name. After deletion that
        # name no longer suffices, even if the record's wall clock looks newer.
        if "account_created_at" not in record:
            return self.allow_unbound
        return bool(self.created_at) and record["account_created_at"] == self.created_at

    def receipt(self, document):
        return self._owns(owner_account(document), document)

    def task(self, document):
        return self._owns(document.get("account"), document)

    def envelope(self, document):
        actor = document.get("actor")
        return isinstance(actor, dict) and self._owns(actor.get("account"), document)


class ReceiptStore:
    """One root's receipt chain."""

    def __init__(self, data_root, *, clock=None):
        self.data_root = Path(data_root)
        self.root = self.data_root / "receipts"
        self.index_path = self.root / "index.json"
        self.lock_path = self.root / "index.lock"
        self.pending_path = self.root / ".publication"
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    @contextmanager
    def capture_ids(self, *, forward=False):
        """Optionally forward a nested command's own IDs to its HTTP caller."""
        parent = _capture.get()
        ids = _CapturedIds()
        marker = _capture.set((self.root, ids))
        try:
            yield ids
        finally:
            _capture.reset(marker)
            if forward and parent is not None and parent[0] == self.root:
                parent[1].extend(ids)
                parent[1].claimed |= ids.claimed

    def claim_outcome(self):
        capture = _capture.get()
        if capture is not None and capture[0] == self.root:
            capture[1].claimed = True

    def capture_id(self, receipt_id):
        capture = _capture.get()
        if capture is not None and capture[0] == self.root and receipt_id not in capture[1]:
            capture[1].append(receipt_id)

    @staticmethod
    def _identity(path, *, directory=False, optional=False):
        try:
            info = path.lstat()
            plain = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            if (plain and info.st_ino and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    and path.resolve(strict=True) == Path(os.path.abspath(path))):
                return [info.st_dev, info.st_ino]
        except FileNotFoundError:
            if optional:
                return None
        except (OSError, RuntimeError) as exc:
            raise ReceiptError("receipt_io_error", "Cannot inspect the receipt store") from exc
        raise ReceiptError("receipt_io_error", "Cannot confirm the receipt location")

    @contextmanager
    def index_lock(self, *, readonly=False):
        """Coordinate index replacement across processes and Windows file readers."""
        self._identity(self.root, directory=True, optional=True)
        self._identity(self.lock_path, optional=True)
        if readonly:
            if os.name != "nt":
                yield
                return
            try:
                handle = self.lock_path.open("rb")
            except FileNotFoundError:
                # Reading an empty or older store must not create a directory or lock.
                yield
                return
        else:
            self._ensure_dir(self.root)
            handle = self.lock_path.open("a+b")
        with handle:
            if os.name == "nt":
                import msvcrt

                # LK_LOCK sleeps a second per collision and gives up after ten attempts.
                handle.seek(0)
                deadline = time.monotonic() + 10
                while True:
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError as error:
                        if error.errno not in (errno.EACCES, errno.EAGAIN) or time.monotonic() >= deadline:
                            raise ReceiptError("receipt_io_error", "cannot lock receipt index") from error
                        time.sleep(0.005)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX)
            if not readonly and os.path.lexists(self.pending_path):
                self._finish_publication()
            yield

    @staticmethod
    def _index_row(document):
        return {
            "receipt_id": document["receipt_id"],
            "command": document["command"],
            "state": document["state"],
            "plan_id": document["plan_id"],
            "created_at": document["started_at"],
            "seq": document["seq"],
        }

    def _finish_publication(self):
        """Complete only the interrupted append named by the last index writer."""
        def mismatch():
            return ReceiptError("receipt_chain_broken", "Cannot confirm the pending receipt")

        try:
            pending = self.pending_path
            record = self._read_json(pending)
            checksum = record.pop("checksum")
            if checksum != sha256_of(record) or record["store"] != self._identity(self.root, directory=True):
                raise mismatch()
            receipt_id, family = record["receipt_id"], _check_family(record["family"])
            if (not _ID_PATTERN.fullmatch(receipt_id) or
                    not re.fullmatch("[0-9a-f]{64}", record["sha256"])):
                raise mismatch()
            path = self.root / family / (receipt_id + ".json")
            entries = self._load_index()
            matches = [r for r in entries if r.get("receipt_id") == receipt_id]
            self._identity(path.parent, directory=True)
            if self._identity(path, optional=True):
                doc = self._read_json(path)
                if (doc["receipt_id"] != receipt_id or doc["command"].split(".", 1)[0] != family
                        or doc["schema"] != RECEIPT_SCHEMA or doc["sha256"] != record["sha256"]
                        or doc["sha256"] != sha256_of({k: v for k, v in doc.items() if k != "sha256"})):
                    raise mismatch()
                row = self._index_row(doc)
                if matches:
                    if matches != [row] or entries[-1] != row:
                        raise mismatch()
                else:
                    if (doc["seq"] != self._next_seq(entries)
                            or doc["prev_sha256"] != self._previous_sha256(entries, exclude=receipt_id)):
                        raise mismatch()
                    self._write_json(self.index_path, entries + [row])
            elif matches:
                raise mismatch()
            # No document and no row means publication stopped before the first rename.
            pending.unlink()
        except ReceiptError:
            raise
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
            raise mismatch() from exc

    def recover_publication(self):
        """Enter the writer only if a previous append may have been interrupted."""
        if os.path.lexists(self.pending_path):
            with self.index_lock():
                pass

    # -- writing ------------------------------------------------------

    def write(
        self,
        *,
        command,
        target="local",
        state="succeeded",
        plan_id="",
        plan_sha256="",
        run_id=None,
        steps=None,
        artifacts=None,
        console=None,
        error=None,
        executor=None,
        started_at=None,
        finished_at=None,
        seq=None,
        receipt_id=None,
        extra=None,
    ):
        """Append one sealed receipt and return the document written."""
        if not isinstance(command, str) or not command:
            raise ReceiptError("invalid_command", "command must be a non-empty string")
        if not isinstance(target, str) or not target:
            raise ReceiptError("invalid_target", "target must be a non-empty string")
        if state not in STATES:
            raise ReceiptError("invalid_state", "unknown receipt state: %r" % (state,))
        if not isinstance(plan_id, str):
            raise ReceiptError("invalid_plan_id", "plan_id must be a string")
        if not isinstance(plan_sha256, str):
            raise ReceiptError("invalid_plan_sha256", "plan_sha256 must be a string")
        if run_id is not None and not isinstance(run_id, str):
            raise ReceiptError("invalid_run_id", "run_id must be a string or None")
        if steps is None:
            steps = []
        if artifacts is None:
            artifacts = []
        if not isinstance(steps, list) or not isinstance(artifacts, list):
            raise ReceiptError("invalid_receipt_body", "steps and artifacts must be lists")
        console = _normalise_console(console)
        error_document = _normalise_error(error)
        executor = _normalise_executor(executor)
        started = iso_utc(started_at)
        finished = iso_utc(finished_at if finished_at is not None else self._clock())
        if receipt_id is None:
            receipt_id = new_receipt_id()
        if not isinstance(receipt_id, str) or not _ID_PATTERN.fullmatch(receipt_id):
            raise ReceiptError("invalid_receipt_id", "invalid receipt id: %r" % (receipt_id,))
        if extra is not None and not isinstance(extra, dict):
            raise ReceiptError("invalid_extra", "extra must be an object or None")

        family = _check_family(command.split(".", 1)[0] or "root")

        document = {
            "schema": RECEIPT_SCHEMA,
            "receipt_id": receipt_id,
            "plan_id": plan_id,
            "plan_sha256": plan_sha256,
        }
        if run_id is not None:
            document["run_id"] = run_id
        document.update(
            {
                "command": command,
                "target": target,
                "state": state,
                "steps": copy.deepcopy(steps),
                "artifacts": copy.deepcopy(artifacts),
                "console": console,
                "executor": executor,
                "started_at": started,
                "finished_at": finished,
            }
        )
        if error_document is not None:
            document["error"] = error_document
        if extra:
            collisions = _RESERVED_KEYS.intersection(extra)
            if collisions:
                raise ReceiptError(
                    "invalid_extra",
                    "extra cannot override managed keys: %s" % ", ".join(sorted(collisions)),
                )
            document.update(copy.deepcopy(extra))

        with self.index_lock():
            entries = self._load_index()
            if seq is None:
                seq = self._next_seq(entries)
            document["seq"] = seq
            document["prev_sha256"] = self._previous_sha256(entries)
            document["sha256"] = sha256_of(
                {key: value for key, value in document.items() if key != "sha256"}
            )

            directory = self.root / family
            self._ensure_dir(directory)
            path = directory / (receipt_id + ".json")
            if os.path.lexists(path) or any(r.get("receipt_id") == receipt_id for r in entries):
                raise ReceiptError("receipt_id_exists", "A receipt already has this id")
            publication = {
                "receipt_id": receipt_id, "family": family, "sha256": document["sha256"],
                "store": self._identity(self.root, directory=True),
            }
            self._write_json(self.pending_path, dict(publication, checksum=sha256_of(publication)))
            self._write_json(path, document)
            entries.append(self._index_row(document))
            self._write_json(self.index_path, entries)
            try:
                self.pending_path.unlink()
            except OSError:
                # Publication is complete. The next writer can validate and remove the marker.
                pass
        self.capture_id(receipt_id)
        return copy.deepcopy(document)

    def _next_seq(self, entries):
        highest = 0
        for item in entries:
            value = item.get("seq") if isinstance(item, dict) else None
            if isinstance(value, int) and not isinstance(value, bool) and value > highest:
                highest = value
        return highest + 1

    def _previous_sha256(self, entries, *, exclude=None):
        candidates = [
            item
            for item in entries
            if isinstance(item, dict) and isinstance(item.get("seq"), int) and item.get("receipt_id")
        ]
        if candidates:
            latest = max(candidates, key=lambda item: item["seq"])
            document = self.get(latest["receipt_id"])
            if document is None:
                raise ReceiptError(
                    "receipt_chain_broken",
                    "index points at missing receipt %s" % latest["receipt_id"],
                )
            digest = document.get("sha256")
            if isinstance(digest, str) and len(digest) == 64:
                return digest
            return sha256_of(
                {key: value for key, value in document.items() if key != "sha256"}
            )
        legacy = [
            item
            for item in self.list()
            if (exclude is None or item.get("receipt_id") != exclude)
            and (isinstance(item.get("created_at"), str) or isinstance(item.get("started_at"), str))
        ]
        if legacy:
            document = legacy[-1]
            digest = document.get("sha256")
            if isinstance(digest, str) and len(digest) == 64:
                return digest
            return sha256_of(
                {key: value for key, value in document.items() if key != "sha256"}
            )
        return ZERO_SHA256

    # -- reading ------------------------------------------------------

    def _read_index(self):
        with self.index_lock(readonly=True):
            return self._load_index()

    def _load_index(self):
        if self._identity(self.index_path, optional=True) is None:
            return []
        try:
            with open(self.index_path, "r", encoding="utf-8") as handle:
                document = json.load(handle)
        except (OSError, ValueError) as exc:
            raise ReceiptError("receipt_index_corrupt", "index unreadable: %s" % exc) from exc
        if not isinstance(document, list):
            raise ReceiptError("receipt_index_corrupt", "index is not a list")
        if not all(isinstance(item, dict) for item in document):
            raise ReceiptError("receipt_index_corrupt", "index contains an invalid row")
        return document

    def families(self):
        if not self.root.is_dir():
            return []
        return sorted(
            entry.name
            for entry in self.root.iterdir()
            if entry.is_dir() and _FAMILY_PATTERN.fullmatch(entry.name)
        )

    def list(self, family=None):
        if family is None:
            families = self.families()
        else:
            families = [_check_family(family)]
        documents = []
        for name in families:
            directory = self.root / name
            if not directory.is_dir():
                continue
            for path in sorted(directory.iterdir()):
                if not path.is_file() or not path.name.endswith(".json"):
                    continue
                stem = path.name[:-5]
                if not _ID_PATTERN.fullmatch(stem):
                    continue
                try:
                    document = self._read_json(path)
                except ReceiptError:
                    continue
                documents.append(document)
        documents.sort(
            key=lambda item: (
                str(item.get("created_at") or item.get("started_at") or ""),
                str(item.get("receipt_id") or item.get("id") or ""),
            )
        )
        return documents

    def get(self, receipt_id):
        if not isinstance(receipt_id, str) or not _ID_PATTERN.fullmatch(receipt_id):
            raise ReceiptError("invalid_receipt_id", "invalid receipt id: %r" % (receipt_id,))
        for family in self.families():
            path = self.root / family / (receipt_id + ".json")
            if path.is_file():
                return self._read_json(path)
        return None

    def wait(self, receipt_id=None, plan_id=None, timeout=60.0, interval=0.25, *, visible=None):
        if receipt_id is None and plan_id is None:
            raise ReceiptError("invalid_request", "receipt wait needs receipt_id or plan_id")
        if receipt_id is not None:
            if not _ID_PATTERN.fullmatch(str(receipt_id)):
                raise ReceiptError("invalid_receipt_id", "invalid receipt id: %r" % (receipt_id,))
        if timeout is None or not math.isfinite(timeout) or timeout < 0:
            raise ReceiptError("invalid_timeout", "timeout must be >= 0")
        interval = max(0.05, min(float(interval), 5.0))
        deadline = time.monotonic() + float(timeout)
        while True:
            if receipt_id is not None:
                document = self.get(receipt_id)
                if document is not None and visible is not None and not visible(document):
                    document = None
            else:
                document = next((item for item in reversed(self.list())
                                 if item.get("plan_id") == plan_id and (visible is None or visible(item))), None)
            if document is not None:
                return document
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            time.sleep(min(interval, remaining))

    def view(self, document):
        """Return ``document`` with ``receipt/1`` aliases filled in.

        Legacy receipts (``receipt_version``/``id``/``kind``/``status``) are
        presented through the new names so callers never branch on the format.
        """
        view = copy.deepcopy(document)
        receipt_id = view.get("receipt_id") or view.get("id") or ""
        view["receipt_id"] = receipt_id
        command = view.get("command") or view.get("kind") or ""
        view["command"] = command
        state = view.get("state")
        if not state:
            status = view.get("status")
            if status == "ok":
                state = "succeeded"
            elif status in STATES:
                state = status
            else:
                state = "unknown"
        view["state"] = state
        view.setdefault("seq", 0)
        view.setdefault("sha256", "")
        view.setdefault("plan_id", "")
        view.setdefault("target", "local")
        return view

    # -- filesystem ---------------------------------------------------

    def _ensure_dir(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self._identity(directory, directory=True)
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
        return directory

    def _write_json(self, path, document):
        directory = path.parent
        self._ensure_dir(directory)
        staging = directory / (".tmp-" + uuid.uuid4().hex)
        text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
        try:
            with open(staging, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(staging, 0o600)
            except OSError:
                pass
            os.replace(staging, path)
        except OSError as exc:
            try:
                staging.unlink()
            except OSError:
                pass
            raise ReceiptError("receipt_io_error", "cannot write %s: %s" % (path, exc)) from exc

    def _read_json(self, path):
        self._identity(path)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                document = json.load(handle)
        except (OSError, ValueError) as exc:
            raise ReceiptError("receipt_corrupt", "cannot read %s: %s" % (path, exc)) from exc
        if not isinstance(document, dict):
            raise ReceiptError("receipt_corrupt", "%s is not an object" % path)
        return document

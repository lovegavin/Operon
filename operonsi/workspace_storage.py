"""Account storage accounting and atomic admission. See docs/protocol/identity.md."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat

from .accounts import Accounts, AccountsError
from .analysis import AnalysisError, Workspace, _encode
from .analysis_files import _plain
from .authorization import is_admin
from .bytecode import io_path
from .engine.fs import FileLock
from .root_state import runtime_fingerprint

LIMITS = ("storage_bytes", "upload_bytes_per_second", "download_bytes_per_second",
          "monthly_upload_bytes", "monthly_download_bytes")
MAX_INTEGER = 2**53 - 1


def _size(path):
    try:
        info = io_path(path).lstat()
    except FileNotFoundError:
        return 0
    if not _plain(info) or not stat.S_ISREG(info.st_mode):
        raise AnalysisError("permission_denied", "Expected an ordinary workspace file")
    return info.st_size


def _tree(root, seen, *, analysis=False):
    pending = [root]
    while pending:
        folder = pending.pop()
        try:
            info = io_path(folder).lstat()
            if not _plain(info) or not stat.S_ISDIR(info.st_mode):
                continue
            with os.scandir(io_path(folder)) as entries:
                for entry in entries:
                    try:
                        info = os.lstat(entry.path) if os.name == "nt" else entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if not _plain(info):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if not (analysis and entry.name.startswith(".import-")):
                            pending.append(folder / entry.name)
                    elif stat.S_ISREG(info.st_mode):
                        if analysis and entry.name.endswith((".lock", ".receiving")):
                            continue
                        if info.st_nlink > 1:
                            inode = info.st_dev, info.st_ino
                            if inode in seen:
                                continue
                            seen.add(inode)
                        yield info.st_size
        except FileNotFoundError:
            continue


class Storage:
    def __init__(self, ws):
        self.ws = ws
        self.accounts = ws.data / "accounts" / "accounts.json"
        self.state = ws.data / "accounts" / "storage" / ws.base.name
        self.lock = FileLock(self.state / "usage.lock", timeout=30)

    def account(self):
        row = Accounts._read_accounts(self.accounts)["accounts"].get(self.ws.username)
        if not row or row.get("created_at") != self.ws.created_at:
            raise AnalysisError("permission_denied", "Workspace account changed")
        if any(type(row.get(k, 0)) is not int or not 0 <= row.get(k, 0) <= MAX_INTEGER for k in LIMITS):
            raise AnalysisError("state_corrupt", "Invalid storage settings")
        return row

    def remember_inbox(self, binding):
        # A credential rotation changes the peer generation but retains existing results.
        if not re.fullmatch("[0-9a-f]{64}", binding):
            raise AnalysisError("integrity_error", "Invalid incoming storage identity")
        with self.lock:
            (self.state / binding).touch(exist_ok=True)

    def used(self, row):
        ws = self.ws
        personal = Accounts.workspace_directory(ws.data, ws.username, created_at=ws.created_at)
        seen = set()
        total = sum(_tree(personal, seen))
        roots = [ws.graphs, ws.capsules, ws.base / "inputs", ws.base / "canvases", ws.base / "mail"]
        bindings = {p.name for p in self.state.glob("*") if re.fullmatch("[0-9a-f]{64}", p.name)}
        root_id = runtime_fingerprint(ws.root, ws.data)
        if row.get("peer_generation") and root_id:
            bindings.add(Accounts._compute_binding(ws.username, row["peer_generation"], root_id))
        roots.extend(ws.data / "incoming" / key / "capsules" for key in bindings)
        for path in roots:
            if path.resolve() != path.absolute():
                raise AnalysisError("permission_denied", "Unexpected storage link")
            total += sum(_tree(path, seen, analysis=True))
        return total

    def summary(self):
        from .transfer_usage import usage
        with self.lock:
            row = self.account()
            used = self.used(row)
            limit = row.get("storage_bytes", 0)
            return {"username": self.ws.username, "created_at": self.ws.created_at,
                    "used_bytes": used, "remaining_bytes": max(0, limit - used) if limit else None,
                    **{k: row.get(k, 0) for k in LIMITS}, **usage(self.ws)}

    @contextmanager
    def admit(self, sizes=None, *, extra=0):
        """Hold through publication. Never hold this lock across an async suspension."""
        if not self.accounts.exists():  # isolated, non-interactive engine
            yield
            return
        with self.lock:
            row = self.account()
            limit = row.get("storage_bytes", 0)
            if limit:
                delta = extra + sum(size - _size(path) for path, size in (sizes or {}).items())
                if delta > 0 and self.used(row) + delta > limit:
                    raise AnalysisError("storage_quota_exceeded", "Not enough free space in this account")
            yield

    def snapshots(self, changes, **options):
        return self.admit({path: len(_encode(obj)) for path, obj in changes.items()}, **options)


def list_storage(accounts, caller, *, everyone=False):
    if everyone and not is_admin(caller):
        raise AccountsError("permission_denied", "An owner or administrator is required")
    rows = accounts.list(only=None if everyone else caller["username"])
    return [Storage(Workspace(accounts.data_root, row, root=accounts.execution_root)).summary()
            for row in rows if row["status"] == "active" and
            (not everyone or caller.get("is_owner") or not is_admin(row) or row["username"] == caller["username"])]


def configure(accounts, caller, username, created_at, storage_bytes, upload_bytes_per_second,
              download_bytes_per_second=None, monthly_upload_bytes=None, monthly_download_bytes=None):
    limits = dict(zip(LIMITS, (storage_bytes, upload_bytes_per_second)))
    limits.update({k: v for k, v in zip(LIMITS[2:], (download_bytes_per_second, monthly_upload_bytes,
                                                      monthly_download_bytes)) if v is not None})
    if any(type(value) is not int or not 0 <= value <= MAX_INTEGER for value in limits.values()):
        raise AccountsError("invalid_argument", "Limits must be non-negative whole bytes")
    if not is_admin(caller):
        raise AccountsError("permission_denied", "An owner or administrator is required")
    ws = Workspace(accounts.data_root, {"username": username, "created_at": created_at}, root=accounts.execution_root)
    storage = Storage(ws)
    with storage.lock:
        document = accounts._load_accounts()
        actor = document["accounts"].get(caller["username"])
        if (not actor or not is_admin(actor) or actor.get("status") != "active"
                or actor.get("created_at") != caller["created_at"] or accounts._is_locked(actor)):
            raise AccountsError("permission_denied", "An active owner or administrator is required")
        target = document["accounts"].get(username)
        if not target or target["created_at"] != created_at or target.get("status") != "active":
            raise AccountsError("account_changed", "Refresh the account list")
        accounts._manager(document, caller, target)
        target.update(limits)
        accounts._save_accounts(document)
        accounts.record_audit("account.set-storage", account=username, details={"by": caller["username"], **limits})
        return storage.summary()

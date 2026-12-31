"""Private account settings under docs/protocol/{identity,remote-connection}.md."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import stat

from .accounts import Accounts, AccountsError, USERNAME_PATTERN, _distinct_json_object
from .authorization import is_admin
from .backup_files import PREFERENCE_VALUES
from .engine.fs import FileLock, atomic_json


_DEFAULTS = {"theme": "auto", "language": "zh", "start_page": "canvas"}
_MANAGEMENT = {"accounts", "update"}
_KEY_ID = re.compile("[0-9a-f]{16}")


def account_key(account: Mapping) -> str:
    if not isinstance(account, Mapping):
        raise ValueError("Verified account required")
    username, created = account.get("username"), account.get("created_at")
    if (not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username)
            or not isinstance(created, str) or not created):
        raise ValueError("Verified account required")
    identity = json.dumps([username, created], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def settings_path(data: Path, account: Mapping) -> Path:
    return Path(data) / "accounts" / "settings" / (account_key(account) + ".json")


def _active(data, account):
    try:
        current = Accounts._read_accounts(data / "accounts" / "accounts.json")["accounts"].get(account["username"])
    except AccountsError:
        raise ValueError("Cannot verify the active account") from None
    if (not isinstance(current, dict) or current.get("status") != "active"
            or current.get("created_at") != account["created_at"] or current.get("username") != account["username"]):
        raise ValueError("The active account has changed")
    return current


def _plain(path, *, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Invalid account settings path")
    return True


def _read(path):
    if not _plain(path):
        return None
    try:
        value = json.loads(path.read_bytes(), object_pairs_hook=_distinct_json_object)
    except (ValueError, RecursionError):
        raise ValueError("Invalid account settings") from None
    if not isinstance(value, dict):
        raise ValueError("Invalid account settings")
    return value


def _preferences(value, current, *, saved=False):
    if (not isinstance(value, dict) or value.keys() - PREFERENCE_VALUES.keys()
            or any(not isinstance(v, str) or v not in PREFERENCE_VALUES[k] for k, v in value.items())):
        raise ValueError("Invalid account preferences")
    if value.get("start_page") in _MANAGEMENT and not is_admin(current):
        if not saved:
            raise ValueError("This start page requires an administrator")
        value = {**value, "start_page": _DEFAULTS["start_page"]}
    return {**_DEFAULTS, **value}


def _valid_timestamp(value):
    if value is None:
        return True
    try:
        return isinstance(value, str) and datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def _checked(document, key, current):
    # Restored settings contain only preferences and unverified service origins.
    restored = document.keys() == {"owner", "preferences", "connections"}
    if restored:
        document["mcp"] = {"key_id": None, "updated_at": None}
    if (document.keys() != {"owner", "preferences", "connections", "mcp"} or document["owner"] != key
            or not isinstance(document["connections"], dict)):
        raise ValueError("Invalid account settings")
    document["preferences"] = _preferences(document["preferences"], current, saved=True)
    selection = document["mcp"]
    if (not isinstance(selection, dict) or selection.keys() != {"key_id", "updated_at"}
            or not (selection["key_id"] is None or isinstance(selection["key_id"], str)
                    and _KEY_ID.fullmatch(selection["key_id"]))
            or not _valid_timestamp(selection["updated_at"])):
        raise ValueError("Invalid MCP selection")
    if document["connections"]:
        from .root_remote import _stored_profile
        if restored and any(not isinstance(row, dict) or row.keys() != {"name", "channel", "target"}
                            for row in document["connections"].values()):
            raise ValueError("Invalid restored connection")
        document["connections"] = {name: _stored_profile(name, item, current["username"], legacy=restored)
                                   for name, item in document["connections"].items()}
    return document


def _legacy_mcp_selection(data, item, current):
    key = item.get("key_id")
    if (item.get("schema") != "mcp-service/1" or item.get("enabled") is not True
            or not isinstance(key, str) or not _KEY_ID.fullmatch(key)):
        return None
    store = _read(data / "accounts" / "mcp_keys.json")
    if not store or not isinstance(store.get("keys"), dict):
        return None
    record = store["keys"].get(key)
    accounts = Accounts._read_accounts(data / "accounts" / "accounts.json")
    if (not Accounts._owns_mcp_key(accounts, current["username"], record)
            or record.get("revoked") or record.get("key_id") != key):
        return None
    updated = item.get("updated_at")
    return {"key_id": key, "updated_at": updated if _valid_timestamp(updated) else None}


def _initial(data, key, current):
    # Read only stores already indexed by the same account creation identity.
    document = {"owner": key, "preferences": dict(_DEFAULTS), "connections": {},
                "mcp": {"key_id": None, "updated_at": None}}
    migrated = []
    old = data / "accounts" / "mcp-service" / (key + ".json")
    if _plain(old.parent, directory=True) and (item := _read(old)) is not None:
        if selection := _legacy_mcp_selection(data, item, current):
            document["mcp"] = selection
        migrated.append(old)
    directory = data / "root" / "remotes" / key
    if all(_plain(p, directory=True) for p in (directory.parent.parent, directory.parent, directory)):
        from .root_remote import _stored_profile
        for path in directory.glob("*.json"):
            document["connections"][path.stem] = _stored_profile(
                path.stem, _read(path), current["username"], legacy=True)
            migrated.append(path)
    return _checked(document, key, current), migrated


@contextmanager
def locked(data: Path, account: Mapping):
    """Serialize every read-modify-write for this one creation identity."""
    data = Path(data)
    path = settings_path(data, account)
    _plain(path.parent.parent, directory=True)
    _active(data, account)
    if not _plain(path.parent, directory=True):
        path.parent.mkdir(mode=0o700, exist_ok=True)
        _plain(path.parent, directory=True)
    lock = path.with_suffix(".lock")
    _plain(lock)
    with FileLock(lock, timeout=15):
        yield _active(data, account)


@contextmanager
def edit(data: Path, account: Mapping):
    data = Path(data)
    path = settings_path(data, account)
    with locked(data, account) as current:
        document = _read(path)
        migrated = []
        if document is None:
            document, migrated = _initial(data, path.stem, current)
            previous = None
        else:
            previous = deepcopy(document)
            document = _checked(document, path.stem, current)
        yield document, current
        if document != previous:
            _checked(document, path.stem, _active(data, account))
            _plain(path)
            atomic_json(path, document)
            for old in migrated:
                # The new file now owns the selection, even if cleanup is interrupted.
                try:
                    old.unlink(missing_ok=True)
                except OSError:
                    pass


def snapshot(data: Path, account: Mapping) -> dict:
    """Read offline labels without creating a settings file or upgrading an old profile."""
    data = Path(data)
    path = settings_path(data, account)
    _plain(path.parent.parent, directory=True)
    current = _active(data, account)
    if _plain(path.parent, directory=True) and (document := _read(path)) is not None:
        return _checked(document, path.stem, current)
    return _initial(data, path.stem, current)[0]


def read_preferences(data: Path, account: Mapping) -> dict:
    try:
        with edit(data, account) as (document, _):
            return dict(document["preferences"])
    except OSError:
        raise ValueError("Cannot open account preferences") from None


def update_preferences(data: Path, account: Mapping, patch: dict) -> dict:
    try:
        with edit(data, account) as (document, current):
            _preferences(patch, current)
            document["preferences"].update(patch)
            return dict(document["preferences"])
    except OSError:
        raise ValueError("Cannot save account preferences") from None

"""Read archived pool metadata. Current asset plans follow docs/protocol/asset-plan.md."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re

from . import history_files

PLAN_SCHEMA = "plan/1"
SCOPES = ("asset", "capsule-init", "capsule-run")
MAX_PLAN_BYTES = 262_144
LATEST_NAME = "latest.json"

_IDENTITY = {"schema", "tree_fp", "scope", "plan_sha256", "plan_id"}
_RECORD = _IDENTITY | {"created_at", "created_by", "notes", "expires_at", "revoked_at", "payload"}


class PlanError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = {}

    def as_dict(self):
        return {"code": self.code, "message": self.message, "details": {}}


def _invalid():
    return PlanError("plan_invalid", "Invalid historical plan")


def _not_found():
    return PlanError("plan_not_found", "Historical plan unavailable")


def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def plan_sha256(payload):
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def plan_id_for(tree_fp, scope, sha256):
    return f"{tree_fp}/{scope}/{sha256[:16]}"


def _tree(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}", value)
            or value.endswith(".")):
        raise _invalid()
    return value


def _scope(value):
    if value not in SCOPES:
        raise _invalid()
    return value


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{16}(?:[0-9a-f]{48})?", value):
        raise _invalid()
    return value


def parse_plan_id(plan_id):
    parts = plan_id.split("/") if isinstance(plan_id, str) else []
    if len(parts) != 3 or len(_digest(parts[2])) != 16:
        raise _invalid()
    return _tree(parts[0]), _scope(parts[1]), parts[2]


def _time(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", value):
        raise _invalid()
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _invalid() from None


def strict_object(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj

    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError
        return number

    text = raw if isinstance(raw, str) else raw.decode("utf-8")
    data = json.loads(text, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)
    if not isinstance(data, dict):
        raise ValueError
    return data


def read_local(root, path, limit):
    """Keep the history directory pinned through the file read."""
    try:
        with history_files.directory(root, *path.parent.relative_to(root).parts) as (folder, fd):
            return history_files.read_text(folder, fd, path.name, limit=limit)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise _invalid() from None


def _document(root, path):
    raw = read_local(root, path, MAX_PLAN_BYTES * 8)
    if raw is None:
        return None
    try:
        return strict_object(raw)
    except (ValueError, RecursionError):
        raise _invalid() from None


def _entries(root, directory):
    try:
        with history_files.directory(root, *directory.relative_to(root).parts) as (folder, fd):
            return [folder / name for name in history_files.names(folder, fd)]
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        raise _invalid() from None


def _identity(record, tree, scope):
    digest = _digest(record["plan_sha256"])
    if (len(digest) != 64 or record["schema"] != PLAN_SCHEMA
            or record["tree_fp"] != tree or record["scope"] != scope
            or record["plan_id"] != plan_id_for(tree, scope, digest)):
        raise _invalid()
    return digest


class PlanStore:
    def __init__(self, root, *, clock=None):
        self.root = Path(root).expanduser().absolute()
        self.directory = self.root / "pool" / "plans"
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def scope_dir(self, tree_fp, scope):
        return self.directory / _tree(tree_fp) / _scope(scope)

    def record_path(self, tree_fp, scope, sha256):
        return self.scope_dir(tree_fp, scope) / f"{_digest(sha256)[:16]}.json"

    def latest_path(self, tree_fp, scope):
        return self.scope_dir(tree_fp, scope) / LATEST_NAME

    def _pointer(self, tree, scope):
        item = _document(self.root, self.latest_path(tree, scope))
        if item is None:
            return None
        if item.keys() != _IDENTITY | {"updated_at"}:
            raise _invalid()
        _time(item["updated_at"])
        return _identity(item, tree, scope)

    def _read(self, tree, scope, sha):
        record = _document(self.root, self.record_path(tree, scope, sha))
        if record is None:
            return None
        # The old revoker persisted its computed flags. Derive them again from
        # the timestamps and pointer, without trusting the saved display values.
        if record.get("revoked_at") is not None:
            for flag in ("stale", "latest"):
                if flag in record and type(record.pop(flag)) is not bool:
                    raise _invalid()
        if record.keys() != _RECORD or not isinstance(record["payload"], dict):
            raise _invalid()
        digest = _identity(record, tree, scope)
        try:
            body = canonical_bytes(record["payload"])
        except (ValueError, RecursionError):
            raise _invalid() from None
        if (len(body) > MAX_PLAN_BYTES or digest != hashlib.sha256(body).hexdigest()
                or digest[:16] != sha[:16] or not isinstance(record["created_by"], str)
                or not isinstance(record["notes"], str)):
            raise _invalid()
        if len(sha) == 64 and sha != digest:
            return None
        _time(record["created_at"])
        if record["revoked_at"] is not None:
            _time(record["revoked_at"])
        expired = record["expires_at"] is not None and self._clock() >= _time(record["expires_at"])
        record["revoked"] = record["revoked_at"] is not None
        record["stale"] = expired or record["revoked"]
        return record

    def _pinned(self, tree, scope, sha, include_stale):
        record = self._read(tree, scope, sha)
        if record is None or (record["revoked"] and not include_stale):
            raise _not_found()
        if record["stale"] and not include_stale:
            raise PlanError("plan_stale", "Expired historical plan")
        return record

    def asset_query(self, plan_id, pin):
        tree, scope, prefix = parse_plan_id(plan_id)
        if scope != "asset":
            raise PlanError("plan_scope_mismatch", "Expected an asset plan")
        record = self._pinned(tree, scope, prefix, False)
        if pin is not None and record["plan_sha256"] != pin:
            raise PlanError("plan_sha_mismatch", "Asset plan identity mismatch")
        return record["plan_sha256"], record["payload"]

    @staticmethod
    def _brief(record, pointer):
        fields = ("plan_id", "tree_fp", "scope", "plan_sha256", "created_at", "expires_at", "revoked", "stale")
        return {**{key: record[key] for key in fields}, "latest": record["plan_sha256"] == pointer}

    def get(self, tree_fp, scope, sha256=None, *, include_stale=False):
        pointer = self._pointer(tree_fp, scope)
        selected = sha256 if sha256 is not None else pointer
        if selected is None:
            raise _not_found()
        return self._brief(self._pinned(tree_fp, scope, selected, include_stale), pointer)

    def latest(self, tree_fp, scope, *, include_stale=False):
        pointer = self._pointer(tree_fp, scope)
        if pointer is None:
            return None
        record = self._read(tree_fp, scope, pointer)
        if record is None or (record["stale"] and not include_stale):
            return None
        return self._brief(record, pointer)

    def list(self, tree_fp=None, scope=None, *, include_stale=False):
        scopes = [_scope(scope)] if scope is not None else SCOPES
        trees = [_tree(tree_fp)] if tree_fp is not None else [
            _tree(entry.name) for entry in _entries(self.root, self.directory)]
        records = []
        for tree in trees:
            for name in scopes:
                pointer = self._pointer(tree, name)
                for path in _entries(self.root, self.scope_dir(tree, name)):
                    if path.name == LATEST_NAME or path.suffix != ".json":
                        continue
                    if len(path.stem) != 16:
                        raise _invalid()
                    record = self._read(tree, name, path.stem)
                    if record is not None and (include_stale or not record["stale"]):
                        records.append(self._brief(record, pointer))
        return sorted(records, key=lambda row: (_time(row["created_at"]), row["plan_sha256"]),
                      reverse=True)

    def inventory(self, tree, scope, *, include_stale=False):
        rows = self.list(tree, scope, include_stale=include_stale)
        latest = next((row for row in rows if row["latest"]), None) if tree and scope else None
        return {"plans": rows, "latest": latest}

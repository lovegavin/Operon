"""Plan store: content-addressed, multi-version plans published by trees.

A *plan* is the durable object a tree publishes (see
``docs/design/protocols/PLAN-PUBLISH-v1.zh.md``); an *instruction* is the one-shot
request that references it (``INSTRUCTION-v1.zh.md``).  The gateway never owns a
plan; it keeps the inventory of what each tree reported, exactly as it keeps the
slot inventory but not the slots.

Layout (``root`` is the pool root that also owns ``pool/instructions``)::

    <root>/pool/plans/<tree_fp>/<scope>/<sha256[:16]>.json   one version
    <root>/pool/plans/<tree_fp>/<scope>/latest.json          newest pointer

Several versions of the same ``(tree_fp, scope)`` coexist because the file name is
content-addressed.  ``latest.json`` is only a pointer: it is never the source of
authority for a pinned instruction, and it is re-pointed (never deleted) when the
newest version expires or is revoked.

Reads are lock-free and safe against concurrent writers: every file is replaced
atomically, so a reader sees either the previous or the next complete document.

Plans are small references, not payload transports: a 256 KiB canonical body is
the hard limit, and anything larger belongs in the asset store or in a capsule.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

from .engine.fs import atomic_json

PLAN_SCHEMA = "plan/1"

SCOPES = ("asset", "capsule-init", "capsule-run")

MAX_PLAN_BYTES = 262_144
"""Canonical payload limit (256 KiB); bigger data is a reference, not a plan."""

LATEST_NAME = "latest.json"

_SHA_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_COMPONENT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")


class PlanError(RuntimeError):
    """One protocol failure with a stable code and JSON-ready details."""

    def __init__(self, code: str, message: str | None = None, **details: Any) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.details = details

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


PLAN_NOT_FOUND = "plan_not_found"
PLAN_STALE = "plan_stale"
PLAN_SHA_MISMATCH = "plan_sha_mismatch"
PLAN_PAYLOAD_TOO_LARGE = "plan_payload_too_large"
PLAN_INVALID = "plan_invalid"
PLAN_REVOKED = "plan_revoked"


def plans_root(root: str | os.PathLike[str]) -> Path:
    return Path(root).expanduser() / "pool" / "plans"


def canonical_bytes(value: Any) -> bytes:
    """The one canonical encoding used for every digest and every size limit."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def plan_sha256(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(dict(payload))).hexdigest()


def plan_id_for(tree_fp: str, scope: str, sha256: str) -> str:
    return f"{tree_fp}/{scope}/{sha256[:16]}"


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(value: datetime.datetime) -> str:
    return value.astimezone(datetime.timezone.utc).isoformat(timespec="microseconds")


def _component(value: Any, field: str) -> str:
    """One path component; plans may not escape their tree directory."""
    text = str(value or "")
    if (not text or text in {".", ".."} or "/" in text or "\\" in text
            or not _COMPONENT_PATTERN.match(text)):
        raise PlanError(PLAN_INVALID, f"{field} is not a single safe component",
                        field=field, value=text)
    return text


def _scope(value: Any) -> str:
    text = str(value or "")
    if text not in SCOPES:
        raise PlanError(PLAN_INVALID, f"scope must be one of {', '.join(SCOPES)}",
                        scope=text)
    return text


def _sha(value: Any, field: str = "plan_sha256") -> str:
    text = str(value or "").strip().lower()
    if not _SHA_PATTERN.match(text):
        raise PlanError(PLAN_INVALID, f"{field} must be 64 lowercase hex characters",
                        field=field, value=text)
    return text


def _parse_time(value: Any) -> datetime.datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


class PlanStore:
    """The gateway-side plan inventory, addressed by ``(tree_fp, scope, sha256)``."""

    def __init__(self, root: str | os.PathLike[str] | None = None, *,
                 directory: str | os.PathLike[str] | None = None,
                 default_ttl_seconds: int | None = None,
                 clock=None) -> None:
        base = directory if directory is not None else (root or "")
        self.root = Path(base).expanduser()
        self.directory = self.root if directory is not None else plans_root(self.root)
        self.default_ttl_seconds = default_ttl_seconds
        self._clock = clock or _now

    # -- paths ---------------------------------------------------------------
    def scope_dir(self, tree_fp: str, scope: str) -> Path:
        return self.directory / _component(tree_fp, "tree_fp") / _scope(scope)

    def record_path(self, tree_fp: str, scope: str, sha256: str) -> Path:
        return self.scope_dir(tree_fp, scope) / f"{_sha(sha256)[:16]}.json"

    def latest_path(self, tree_fp: str, scope: str) -> Path:
        return self.scope_dir(tree_fp, scope) / LATEST_NAME

    # -- reads ---------------------------------------------------------------
    def get(self, tree_fp: str, scope: str, sha256: str | None = None, *,
            include_stale: bool = False) -> dict:
        """One version, or the newest version when ``sha256`` is omitted.

        Expired versions raise :data:`PLAN_STALE`; revoked versions raise
        :data:`PLAN_NOT_FOUND`.  ``include_stale=True`` returns the record with
        ``stale``/``revoked_at`` so callers can inspect it.
        """
        if sha256 is None:
            record = self.latest(tree_fp, scope, include_stale=include_stale)
            if record is None:
                raise PlanError(PLAN_NOT_FOUND, "no plan published for this tree and scope",
                                tree_fp=tree_fp, scope=scope)
            return record
        record = self._read_record(tree_fp, scope, sha256)
        if record is None:
            raise PlanError(PLAN_NOT_FOUND, "plan not found",
                            tree_fp=tree_fp, scope=scope, plan_sha256=str(sha256))
        if include_stale:
            return self._decorate(record)
        if record.get("revoked_at"):
            raise PlanError(PLAN_NOT_FOUND, "plan revoked", tree_fp=tree_fp,
                            scope=scope, plan_sha256=record["plan_sha256"],
                            revoked_at=record["revoked_at"])
        if self._is_stale(record):
            raise PlanError(PLAN_STALE, "plan expired", tree_fp=tree_fp, scope=scope,
                            plan_id=record["plan_id"],
                            plan_sha256=record["plan_sha256"],
                            expires_at=record.get("expires_at"))
        return self._decorate(record)

    def latest(self, tree_fp: str, scope: str, *, include_stale: bool = False) -> dict | None:
        """The newest version, repairing the pointer when it dangles."""
        pointer = self._read_json(self.latest_path(tree_fp, scope))
        if pointer:
            record = self._read_record(tree_fp, scope, pointer.get("plan_sha256"))
            if record is not None:
                fresh = not self._is_stale(record) and not record.get("revoked_at")
                if fresh or include_stale:
                    value = self._decorate(record)
                    value["latest"] = True
                    return value
        return self._repair_latest(tree_fp, scope, include_stale=include_stale)

    def list(self, tree_fp: str | None = None, scope: str | None = None, *,
             include_stale: bool = False) -> list[dict]:
        """All versions, newest first; expired/revoked hidden unless asked for."""
        trees = [tree_fp] if tree_fp else self._trees()
        scopes = [scope] if scope else list(SCOPES)
        records: list[dict] = []
        for tree in trees:
            for name in scopes:
                directory = self.directory / tree / _scope(name)
                pointer = self._read_json(self.latest_path(tree, name)) or {}
                pointer_sha = pointer.get("plan_sha256")
                for path in sorted(directory.glob("*.json")):
                    if path.name == LATEST_NAME:
                        continue
                    record = self._read_json(path)
                    if not record:
                        continue
                    if not include_stale and (self._is_stale(record) or record.get("revoked_at")):
                        continue
                    value = self._decorate(record)
                    value["latest"] = bool(pointer_sha) and value.get("plan_sha256") == pointer_sha
                    records.append(value)
        records.sort(key=lambda item: (str(item.get("created_at") or ""),
                                       str(item.get("plan_sha256") or "")), reverse=True)
        return records

    # -- writes --------------------------------------------------------------
    def publish(self, tree_fp: str, scope: str, payload: Mapping[str, Any], *,
                ttl_seconds: int | None = None, created_by: str | None = None,
                plan_sha256: str | None = None, notes: str | None = None) -> dict:
        """Store one version; re-publishing identical content is idempotent."""
        tree = _component(tree_fp, "tree_fp")
        name = _scope(scope)
        if not isinstance(payload, Mapping):
            raise PlanError(PLAN_INVALID, "plan payload must be a JSON object", field="payload")
        body = dict(payload)
        encoded = canonical_bytes(body)
        if len(encoded) > MAX_PLAN_BYTES:
            raise PlanError(PLAN_PAYLOAD_TOO_LARGE, "plan payload exceeds the size limit",
                            limit=MAX_PLAN_BYTES, actual=len(encoded))
        digest = hashlib.sha256(encoded).hexdigest()
        if plan_sha256 is not None and _sha(plan_sha256) != digest:
            raise PlanError(PLAN_SHA_MISMATCH, "provided digest does not match the payload",
                            provided=_sha(plan_sha256), computed=digest)
        existing = self._read_record(tree, name, digest)
        if existing is not None:
            if existing.get("revoked_at"):
                raise PlanError(PLAN_REVOKED, "the same plan version was revoked",
                                plan_id=existing["plan_id"],
                                revoked_at=existing["revoked_at"])
            return self._decorate(existing)
        created = self._clock()
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds
        record = {
            "schema": PLAN_SCHEMA,
            "plan_id": plan_id_for(tree, name, digest),
            "tree_fp": tree,
            "scope": name,
            "plan_sha256": digest,
            "created_at": _iso(created),
            "created_by": str(created_by or ""),
            "expires_at": _iso(created + datetime.timedelta(seconds=int(ttl))) if ttl else None,
            "notes": str(notes or ""),
            "revoked_at": None,
            "payload": body,
        }
        self._write(record)
        self._point_latest(record)
        return self._decorate(record)

    def revoke(self, tree_fp: str, scope: str, sha256: str | None = None) -> dict:
        """Retire one version; the file stays for audit, the pointer moves back."""
        record = self.get(tree_fp, scope, sha256, include_stale=True)
        if record.get("revoked_at"):
            return self._decorate(record)
        updated = dict(record)
        updated["revoked_at"] = _iso(self._clock())
        self._write(updated)
        pointer = self._read_json(self.latest_path(tree_fp, scope))
        if pointer and pointer.get("plan_sha256") == updated["plan_sha256"]:
            self._repair_latest(tree_fp, scope)
        return self._decorate(updated)

    def expire(self, *, now: datetime.datetime | None = None) -> list[str]:
        """Sweep expired versions and repair every pointer that dangles."""
        moment = now or self._clock()
        expired: list[str] = []
        for tree in self._trees():
            for name in SCOPES:
                directory = self.directory / tree / name
                if not directory.is_dir():
                    continue
                for path in sorted(directory.glob("*.json")):
                    if path.name == LATEST_NAME:
                        continue
                    record = self._read_json(path)
                    if not record or record.get("revoked_at"):
                        continue
                    if self._is_stale(record, moment):
                        expired.append(str(record.get("plan_id")))
                self._repair_latest(tree, name, now=moment)
        return sorted(expired)

    # -- internals -----------------------------------------------------------
    def _trees(self) -> list[str]:
        if not self.directory.is_dir():
            return []
        return sorted(path.name for path in self.directory.iterdir() if path.is_dir())

    def _read_json(self, path: Path) -> dict | None:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return document if isinstance(document, dict) else None

    def _read_record(self, tree_fp: str, scope: str, sha256: Any) -> dict | None:
        prefix = str(sha256 or "").lower()
        if not prefix:
            return None
        direct = self.directory / str(tree_fp) / str(scope) / f"{prefix[:16]}.json"
        record = self._read_json(direct) if direct.is_file() else None
        if record is None:
            return None
        if len(prefix) > 16 and record.get("plan_sha256") != prefix:
            return None
        return record

    def _is_stale(self, record: Mapping[str, Any], now: datetime.datetime | None = None) -> bool:
        expires = _parse_time(record.get("expires_at"))
        if expires is None:
            return False
        return (now or self._clock()) >= expires

    def _decorate(self, record: Mapping[str, Any]) -> dict:
        value = dict(record)
        # A revoked version is retired even before its TTL elapses, so callers
        # see one flag for "not usable as the current plan".
        value["stale"] = self._is_stale(value) or bool(value.get("revoked_at"))
        return value

    def _write(self, record: Mapping[str, Any]) -> None:
        self._write_json(self.record_path(record["tree_fp"], record["scope"],
                                          record["plan_sha256"]), dict(record))

    def _write_json(self, path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, value)

    def _point_latest(self, record: Mapping[str, Any]) -> None:
        self._write_json(self.latest_path(record["tree_fp"], record["scope"]), {
            "schema": PLAN_SCHEMA,
            "plan_id": record["plan_id"],
            "plan_sha256": record["plan_sha256"],
            "tree_fp": record["tree_fp"],
            "scope": record["scope"],
            "updated_at": _iso(self._clock()),
        })

    def _repair_latest(self, tree_fp: str, scope: str, *,
                       include_stale: bool = False,
                       now: datetime.datetime | None = None) -> dict | None:
        best: dict | None = None
        for path in sorted((self.directory / str(tree_fp) / str(scope)).glob("*.json")):
            if path.name == LATEST_NAME:
                continue
            record = self._read_json(path)
            if not record:
                continue
            if not include_stale and (record.get("revoked_at") or self._is_stale(record, now)):
                continue
            if best is None or str(record.get("created_at") or "") > str(best.get("created_at") or ""):
                best = record
        if best is None:
            return None
        self._point_latest(best)
        return self._decorate(best)

    # -- publishing rights ---------------------------------------------------
    def _registered_trees(self) -> list[str]:
        """Installed trees, as the tree registry reports them (best effort)."""
        try:
            from .tree_registry import TreeRegistry

            return [str(record.get("tree_fp") or "") for record in TreeRegistry(self.root).trees()]
        except Exception:  # the registry is advisory for plan storage
            return []

    def tree_is_known(self, tree_fp: str) -> bool:
        """Whether an installed tree exists; publishing is that tree's right."""
        name = _component(tree_fp, "tree_fp")
        return name in self._registered_trees() or name in self._trees()

    def known_trees(self) -> list[str]:
        """Every installed or previously published tree fingerprint."""
        names = {name for name in [*self._registered_trees(), *self._trees()] if name}
        return sorted(names)


def parse_plan_id(plan_id: str) -> tuple[str, str, str]:
    """``<tree_fp>/<scope>/<sha[:16]>`` -> the three addressing components."""
    text = str(plan_id or "").strip()
    parts = text.split("/")
    if len(parts) != 3:
        raise PlanError(PLAN_INVALID, "plan_id must be <tree_fp>/<scope>/<sha>", plan_id=text)
    tree, scope, digest = parts
    _component(tree, "tree_fp")
    _scope(scope)
    if not re.match(r"^[0-9a-f]{16}$", digest):
        raise PlanError(PLAN_INVALID, "plan_id digest must be 16 lowercase hex characters",
                        plan_id=text)
    return tree, scope, digest


def resolve_scope_from_op(op: str) -> str:
    """The plan scope an operation consumes; routing never invents one."""
    return {"asset.install": "asset", "asset.query": "asset",
            "capsule.pack": "capsule-init", "capsule.run": "capsule-run"}.get(str(op), "")


__all__ = [
    "MAX_PLAN_BYTES",
    "PLAN_SCHEMA",
    "PLAN_INVALID",
    "PLAN_NOT_FOUND",
    "PLAN_PAYLOAD_TOO_LARGE",
    "PLAN_REVOKED",
    "PLAN_SHA_MISMATCH",
    "PLAN_STALE",
    "SCOPES",
    "PlanError",
    "PlanStore",
    "canonical_bytes",
    "parse_plan_id",
    "plan_id_for",
    "plan_sha256",
    "plans_root",
    "resolve_scope_from_op",
]

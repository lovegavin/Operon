"""Resolve ``asset-requirements/1`` into an ``asset-plan/1`` document.

Implements the resolution rules of OPERON-MODEL-0.0.0 §5.3:

* a selector with ``sha256`` first uses the content-addressed store
  (``<data>/assets/blobs/<sha256>``), then falls back to the actor workspace;
* a selector without ``sha256`` resolves ``path_hint`` under
  ``<data>/workspaces/<actor>`` only;
* every resolved path must stay inside the actor workspace (symlink escapes are
  denied), and asset files are referenced in place, never copied;
* an unmatched *required* requirement becomes ``unresolved`` and makes the
  command exit with the target-unavailable class instead of a generic failure.

The plan id is content addressed: the same requirements, entries and unresolved
set always produce the same ``asp1_<32hex>`` id, independent of time and actor.
"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from . import requirements as requirement_lib
from .canonical import canonical_bytes
from .errors import AssetError

SCHEMA_ID = "asset-plan/1"
PLAN_ID_PATTERN = re.compile(r"^asp1_[0-9a-f]{32}$")

BLOBS_DIR = "blobs"
ASSET_DIR = "assets"
PLANS_DIR = "plans"
WORKSPACES_DIR = "workspaces"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _size_of(path: Path) -> int:
    if path.is_dir():
        total = 0
        for entry in path.rglob("*"):
            if entry.is_file():
                total += entry.stat().st_size
        return total
    return path.stat().st_size


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _workspace_root(data: str | Path, actor: str) -> Path:
    return (Path(data) / WORKSPACES_DIR / actor).resolve()


def _safe_workspace_path(data: str | Path, actor: str, hint: str) -> Path:
    if not isinstance(hint, str) or not hint.strip():
        raise AssetError("asset_path_denied", "path_hint must be a non-empty string")
    workspace = _workspace_root(data, actor)
    candidate = (workspace / hint).resolve()
    if not _inside(candidate, workspace):
        raise AssetError(
            "asset_path_denied",
            "path_hint escapes the actor workspace: " + hint,
        )
    return candidate


def _selector_error(identifier: str, selector: Mapping[str, Any], target: Path) -> str | None:
    """Return an unresolved reason for size/format/media-type mismatches."""

    if selector.get("max_bytes") is not None and _size_of(target) > selector["max_bytes"]:
        return "size_out_of_range"
    if selector.get("min_bytes") is not None and _size_of(target) < selector["min_bytes"]:
        return "size_out_of_range"
    if selector.get("format"):
        suffix = "." + str(selector["format"]).lstrip(".").lower()
        if not target.name.lower().endswith(suffix):
            return "format_mismatch"
    if selector.get("media_type"):
        guessed, _ = mimetypes.guess_type(target.name)
        wanted = str(selector["media_type"]).split(";", 1)[0].strip()
        if guessed != wanted:
            return "media_type_mismatch"
    return None


def _entry_for(
    requirement: Mapping[str, Any],
    target: Path,
    origin: str,
    *,
    data: str | Path,
) -> dict[str, Any]:
    realpath = target.resolve()
    if target.is_file():
        sha256 = _sha256_file(target)
        size = target.stat().st_size
    else:
        sha256 = None
        size = _size_of(target)
    workspace = _workspace_root(data, str(requirement.get("_actor") or ""))
    mount = requirement["mount"]
    return {
        "requirement_id": requirement["id"],
        "kind": requirement["kind"],
        "origin": origin,
        "path": str(target),
        "realpath": str(realpath),
        "mount": mount,
        "sha256": sha256,
        "size": size,
        "media_type": mimetypes.guess_type(target.name)[0],
        "mode": "ro",
        "share": _inside(realpath, workspace) and "workspace" or "host",
    }


def _match_store(data: str | Path, sha256: str) -> Path | None:
    blob = Path(data) / ASSET_DIR / BLOBS_DIR / sha256
    return blob if blob.is_file() else None


def _resolve_requirement(
    data: str | Path,
    actor: str,
    requirement: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return ``(entry, unresolved)`` for one validated requirement."""

    identifier = requirement["id"]
    kind = requirement["kind"]
    selector = requirement.get("selector") or {}
    hint = selector.get("path_hint")
    digest = selector.get("sha256")

    candidate: Path | None = None
    origin = "workspace"
    if digest:
        candidate = _match_store(data, digest)
        if candidate is not None:
            origin = "store"
        elif hint:
            try:
                hinted = _safe_workspace_path(data, actor, hint)
            except AssetError as error:
                return None, {"requirement_id": identifier, "reason": error.code}
            if hinted.is_file() and _sha256_file(hinted) == digest:
                candidate = hinted
            else:
                return None, {"requirement_id": identifier, "reason": "asset_unavailable_on_target"}
        else:
            return None, {"requirement_id": identifier, "reason": "asset_unavailable_on_target"}
    elif hint:
        try:
            candidate = _safe_workspace_path(data, actor, hint)
        except AssetError as error:
            return None, {"requirement_id": identifier, "reason": error.code}
        if not candidate.exists():
            return None, {"requirement_id": identifier, "reason": "asset_unavailable_on_target"}
    else:
        return None, {"requirement_id": identifier, "reason": "selector_miss"}

    if kind == "file" and not candidate.is_file():
        return None, {"requirement_id": identifier, "reason": "asset_kind_mismatch"}
    if kind == "directory" and not candidate.is_dir():
        return None, {"requirement_id": identifier, "reason": "asset_kind_mismatch"}
    if kind == "dataset" and not candidate.exists():
        return None, {"requirement_id": identifier, "reason": "asset_kind_mismatch"}

    reason = _selector_error(identifier, selector, candidate)
    if reason is not None:
        return None, {"requirement_id": identifier, "reason": reason}

    enriched = dict(requirement)
    enriched["_actor"] = actor
    return _entry_for(enriched, candidate, origin, data=data), None


def plan_id(requirements_sha256: str, entries: list[dict[str, Any]], unresolved: list[dict[str, Any]]) -> str:
    body = {
        "requirements_sha256": requirements_sha256,
        "entries": entries,
        "unresolved": unresolved,
    }
    return "asp1_" + hashlib.sha256(canonical_bytes(body)).hexdigest()[:32]


def resolve(
    data: str | Path,
    requirements: Mapping[str, Any],
    actor: str,
    *,
    capsule_id: str | None = None,
    target: str = "local",
    now: str | None = None,
    root_id: str | None = None,
) -> dict[str, Any]:
    """Build one ``asset-plan/1`` document from validated requirements."""

    if target != "local":
        raise AssetError("asset_requirements_invalid", "only target 'local' is supported")
    document = requirement_lib.validate(requirements)
    entries: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    mounts: dict[str, str] = {}
    for requirement in document["requirements"]:
        mount = requirement["mount"]
        if mount in mounts:
            raise AssetError(
                "asset_mount_conflict",
                "mount %r is used by %s and %s"
                % (mount, mounts[mount], requirement["id"]),
            )
        mounts[mount] = requirement["id"]
        entry, missing = _resolve_requirement(data, actor, requirement)
        if entry is not None:
            entries.append(entry)
        elif missing is not None and requirement.get("required", True):
            unresolved.append(missing)
        elif missing is not None:
            # optional requirements may stay unresolved without failing the plan
            pass
    requirements_sha256 = requirement_lib.sha256(document)
    identifier = plan_id(requirements_sha256, entries, unresolved)
    plan = {
        "schema": SCHEMA_ID,
        "plan_id": identifier,
        "requirements_sha256": requirements_sha256,
        "entries": entries,
        "unresolved": unresolved,
        "target": target,
        "created_at": now or _now(),
        "created_by": {
            "username": actor,
            "root_id": root_id,
        },
    }
    if capsule_id:
        plan["capsule_id"] = capsule_id
    return plan


def validate(plan: Any) -> dict[str, Any]:
    """Validate the structure of an ``asset-plan/1`` document."""

    if not isinstance(plan, Mapping) or plan.get("schema") != SCHEMA_ID:
        raise AssetError("asset_plan_invalid", "schema must be asset-plan/1")
    identifier = plan.get("plan_id")
    if not isinstance(identifier, str) or not PLAN_ID_PATTERN.match(identifier):
        raise AssetError("asset_plan_invalid", "plan_id must look like asp1_<32hex>")
    entries = plan.get("entries")
    unresolved = plan.get("unresolved")
    if not isinstance(entries, list) or not isinstance(unresolved, list):
        raise AssetError("asset_plan_invalid", "entries and unresolved must be arrays")
    return dict(plan)


def save_plan(data: str | Path, plan: Mapping[str, Any]) -> Path:
    plan = validate(plan)
    directory = Path(data) / PLANS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (plan["plan_id"] + ".json")
    path.write_text(
        canonical_bytes(plan).decode("utf-8") + "\n",
        encoding="utf-8",
    )
    return path


__all__ = [
    "SCHEMA_ID",
    "PLAN_ID_PATTERN",
    "resolve",
    "validate",
    "save_plan",
    "plan_id",
]

"""Resolve local asset references under docs/protocol/asset-plan.md."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Mapping

from . import requirements as requirement_lib
from .canonical import canonical_bytes
from .errors import AssetError
from .manifest import check_artifact_fields
from .media import guess_media_type

SCHEMA_ID = "asset-plan/1"
PLAN_ID_PATTERN = re.compile(r"^asp1_[0-9a-f]{32}$")

BLOBS_DIR = "blobs"
ASSET_DIR = "assets"
WORKSPACES_DIR = "workspaces"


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


def _workspace_root(data: str | Path, actor: str, *, created_at=None) -> Path:
    from ..accounts import Accounts, AccountsError

    try:
        return Accounts.workspace_directory(data, actor, created_at=created_at)
    except (AccountsError, OSError, RuntimeError) as error:
        raise AssetError("asset_path_denied", "Cannot access this workspace") from error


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
        guessed = guess_media_type(target.name)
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
        "media_type": guess_media_type(target.name),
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


def content_sha256(requirements_sha256: str, entries: list[dict[str, Any]], unresolved: list[dict[str, Any]]) -> str:
    body = {
        "requirements_sha256": requirements_sha256,
        "entries": entries,
        "unresolved": unresolved,
    }
    return hashlib.sha256(canonical_bytes(body)).hexdigest()


def resolve(
    data: str | Path,
    requirements: Mapping[str, Any],
    actor: str,
) -> dict[str, Any]:
    """Inspect local matches only. Results are not an asset plan (docs/protocol/asset-plan.md)."""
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
    return {"entries": entries, "unresolved": unresolved}


def validate(plan: Any) -> dict[str, Any]:
    """Check the fields required for reading a historical record."""

    if not isinstance(plan, Mapping) or plan.get("schema") != SCHEMA_ID:
        raise AssetError("asset_plan_invalid", "schema must be asset-plan/1")
    check_artifact_fields(plan)
    identifier = plan.get("plan_id")
    if not isinstance(identifier, str) or not PLAN_ID_PATTERN.match(identifier):
        raise AssetError("asset_plan_invalid", "plan_id must look like asp1_<32hex>")
    entries = plan.get("entries")
    unresolved = plan.get("unresolved")
    if not isinstance(entries, list) or not isinstance(unresolved, list):
        raise AssetError("asset_plan_invalid", "entries and unresolved must be arrays")
    return dict(plan)


def is_resolver_plan(document: Any) -> bool:
    """Recognize a historical resolution before reading or declining a write."""

    if not isinstance(document, Mapping):
        return False
    identifier = document.get("plan_id")
    return bool(
        (isinstance(identifier, str) and identifier.startswith("asp1_"))
        or "requirements_sha256" in document
    )


def _is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def validate_resolved(plan: Any) -> dict[str, Any]:
    """Check the saved digest before displaying or protecting a historical record."""

    if not isinstance(plan, Mapping) or plan.get("schema") != SCHEMA_ID:
        raise AssetError("asset_plan_invalid", "schema must be asset-plan/1")
    check_artifact_fields(plan)
    identifier = plan.get("plan_id")
    if not isinstance(identifier, str) or not PLAN_ID_PATTERN.match(identifier):
        raise AssetError("asset_plan_invalid", "plan_id must look like asp1_<32hex>")
    requirements_sha256 = plan.get("requirements_sha256")
    if not _is_sha256(requirements_sha256):
        raise AssetError("asset_plan_invalid", "requirements_sha256 must be 64 lowercase hex characters")
    entries = plan.get("entries")
    unresolved = plan.get("unresolved")
    if not isinstance(entries, list) or not isinstance(unresolved, list):
        raise AssetError("asset_plan_invalid", "entries and unresolved must be arrays")
    seen_mounts: set[str] = set()
    for index, entry in enumerate(entries):
        where = f"entries[{index}]"
        if not isinstance(entry, Mapping):
            raise AssetError("asset_plan_invalid", where + " must be an object")
        for field in ("requirement_id", "kind", "origin", "path", "realpath", "mount", "mode", "share"):
            value = entry.get(field)
            if not isinstance(value, str) or not value:
                raise AssetError("asset_plan_invalid", f"{where}.{field} must be a non-empty string")
        if entry["kind"] not in requirement_lib.KINDS:
            raise AssetError("asset_plan_invalid", where + ".kind is invalid")
        if entry["origin"] not in ("workspace", "store"):
            raise AssetError("asset_plan_invalid", where + ".origin is invalid")
        if entry["mode"] != "ro":
            raise AssetError("asset_plan_invalid", where + ".mode must be ro")
        if entry["share"] not in ("workspace", "host"):
            raise AssetError("asset_plan_invalid", where + ".share is invalid")
        if not Path(entry["path"]).is_absolute() or not Path(entry["realpath"]).is_absolute():
            raise AssetError("asset_plan_invalid", where + " paths must be absolute")
        digest = entry.get("sha256")
        if digest is not None and not _is_sha256(digest):
            raise AssetError("asset_plan_invalid", where + ".sha256 must be null or 64 lowercase hex characters")
        size = entry.get("size")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise AssetError("asset_plan_invalid", where + ".size must be a non-negative integer")
        media_type = entry.get("media_type")
        if media_type is not None and not isinstance(media_type, str):
            raise AssetError("asset_plan_invalid", where + ".media_type must be a string or null")
        mount = entry["mount"]
        if mount in seen_mounts:
            raise AssetError("asset_plan_invalid", where + ".mount must be unique")
        seen_mounts.add(mount)
    for index, item in enumerate(unresolved):
        if not isinstance(item, Mapping):
            raise AssetError("asset_plan_invalid", f"unresolved[{index}] must be an object")
        if not isinstance(item.get("requirement_id"), str) or not item.get("requirement_id"):
            raise AssetError("asset_plan_invalid", f"unresolved[{index}].requirement_id must be a non-empty string")
        if not isinstance(item.get("reason"), str) or not item.get("reason"):
            raise AssetError("asset_plan_invalid", f"unresolved[{index}].reason must be a non-empty string")
    created_by = plan.get("created_by")
    if not isinstance(created_by, Mapping) or not isinstance(created_by.get("username"), str) or not created_by["username"]:
        raise AssetError("asset_plan_invalid", "created_by.username must be a non-empty string")
    if plan.get("target", "local") != "local":
        raise AssetError("asset_plan_invalid", "target must be local")
    if not isinstance(plan.get("created_at"), str) or not plan.get("created_at"):
        raise AssetError("asset_plan_invalid", "created_at must be a non-empty string")
    if "capsule_id" in plan and (not isinstance(plan["capsule_id"], str) or not plan["capsule_id"]):
        raise AssetError("asset_plan_invalid", "capsule_id must be a non-empty string")
    expected_content = content_sha256(requirements_sha256, entries, unresolved)
    stored_content = plan.get("content_sha256")
    if stored_content is None:
        # Backwards compatibility for plans saved before identity became stable.
        if "asp1_" + expected_content[:32] != identifier:
            raise AssetError("asset_plan_id_mismatch", "plan_id does not match entries and requirements")
    else:
        if not _is_sha256(stored_content):
            raise AssetError("asset_plan_invalid", "content_sha256 must be 64 lowercase hex characters")
        if stored_content != expected_content:
            raise AssetError("asset_plan_id_mismatch", "content_sha256 does not match entries and requirements")
    return dict(plan)


def finalize_plan_edit(
    document: Mapping[str, Any],
    existing: Mapping[str, Any],
    *,
    data_root: str | Path | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Historical resolutions may be inspected but cannot be edited."""
    raise AssetError("asset_plan_read_only", "Historical resolution is read-only")


def save_plan(data: str | Path, plan: Mapping[str, Any]) -> Path:
    raise AssetError("asset_plan_read_only", "Historical resolution is read-only")


__all__ = [
    "SCHEMA_ID",
    "PLAN_ID_PATTERN",
    "is_resolver_plan",
    "resolve",
    "validate",
    "validate_resolved",
    "finalize_plan_edit",
    "save_plan",
    "content_sha256",
]

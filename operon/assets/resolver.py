"""Resolve ``asset-requirements/1`` into an ``asset-plan/1`` document.

Implements the resolution rules of OPERON-MODEL-1.0.0 §5.3:

* a selector with ``sha256`` first uses the content-addressed store
  (``<data>/assets/blobs/<sha256>``), then falls back to the actor workspace;
* a selector without ``sha256`` resolves ``path_hint`` under
  ``<data>/workspaces/<actor>`` only;
* every resolved path must stay inside the actor workspace (symlink escapes are
  denied), and asset files are referenced in place, never copied;
* an unmatched *required* requirement becomes ``unresolved`` and makes the
  command exit with the target-unavailable class instead of a generic failure.

A newly resolved plan id is content addressed: the same requirements, entries
and unresolved set always produce the same ``asp1_<32hex>`` id, independent of
time and actor. Once saved, a plan keeps that id across edits; the verified
content digest is stored separately in ``content_sha256``.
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


def content_sha256(requirements_sha256: str, entries: list[dict[str, Any]], unresolved: list[dict[str, Any]]) -> str:
    body = {
        "requirements_sha256": requirements_sha256,
        "entries": entries,
        "unresolved": unresolved,
    }
    return hashlib.sha256(canonical_bytes(body)).hexdigest()


def plan_id(requirements_sha256: str, entries: list[dict[str, Any]], unresolved: list[dict[str, Any]]) -> str:
    return "asp1_" + content_sha256(requirements_sha256, entries, unresolved)[:32]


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
    digest = content_sha256(requirements_sha256, entries, unresolved)
    identifier = "asp1_" + digest[:32]
    plan = {
        "schema": SCHEMA_ID,
        "plan_id": identifier,
        "content_sha256": digest,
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


def is_resolver_plan(document: Any) -> bool:
    """Return whether *document* is an ``asp1_`` capsule-origin asset plan."""

    if not isinstance(document, Mapping) or document.get("schema") != SCHEMA_ID:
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
    """Validate a resolved capsule plan including its content-addressed id.

    ``validate`` intentionally keeps its original shallow contract.  This
    stricter form is used when a plan is listed or edited so a file can never
    be mistaken for a valid capsule plan just because it carries an ``asp1_``
    prefix.
    """

    if not isinstance(plan, Mapping) or plan.get("schema") != SCHEMA_ID:
        raise AssetError("asset_plan_invalid", "schema must be asset-plan/1")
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


def _entry_source_path(raw: Mapping[str, Any]) -> str | None:
    """Return a UI-supplied local source path, if the editor provided one."""

    sources = raw.get("sources")
    if sources is None:
        return None
    if not isinstance(sources, list):
        raise AssetError("asset_plan_invalid", "sources must be an array")
    chosen: str | None = None
    for source in sources:
        if not isinstance(source, Mapping):
            raise AssetError("asset_plan_invalid", "sources entries must be objects")
        kind = source.get("kind") or source.get("type")
        value = source.get("path") if kind == "local" else (source.get("url") or source.get("path") or source.get("value"))
        if not isinstance(value, str) or not value.strip():
            continue
        if kind != "local":
            raise AssetError(
                "asset_plan_invalid",
                "capsule asset plans support local workspace paths only; choose source kind local",
            )
        chosen = value
    return chosen


def _finalized_entry(raw: Mapping[str, Any], data_root: Path, data: Path, workspace: Path) -> dict[str, Any]:
    requirement_id = raw.get("requirement_id")
    if not isinstance(requirement_id, str) or not requirement_id:
        raise AssetError(
            "asset_plan_invalid",
            "entry requirement_id must be a non-empty string; add entries by resolving capsule requirements, not with Add entry",
        )
    kind = raw.get("kind")
    if kind not in requirement_lib.KINDS:
        raise AssetError("asset_plan_invalid", f"{requirement_id}: kind must be one of " + ", ".join(requirement_lib.KINDS))
    mount = raw.get("mount")
    if not isinstance(mount, str) or not mount:
        raise AssetError("asset_plan_invalid", f"{requirement_id}: mount must be a non-empty string")
    path_value = raw.get("path")
    override = _entry_source_path(raw)
    if override is not None:
        path_value = override
    if not isinstance(path_value, str) or not path_value.strip():
        raise AssetError("asset_plan_invalid", f"{requirement_id}: path must be a non-empty string")
    candidate = Path(path_value).expanduser()
    if not candidate.is_absolute():
        raise AssetError("asset_plan_invalid", f"{requirement_id}: path must be absolute; choose a file from Browse root files")
    target = candidate.resolve()
    workspace_ok = _inside(target, workspace)
    blob_sha = raw.get("sha256")
    blob = Path(data_root) / ASSET_DIR / BLOBS_DIR / blob_sha if _is_sha256(blob_sha) else None
    store_ok = blob is not None and target == blob.resolve()
    if not workspace_ok and not store_ok:
        raise AssetError(
            "asset_path_denied",
            f"{requirement_id}: asset path must stay inside the plan owner's workspace or the content-addressed store: {target}",
        )
    if not target.exists():
        raise AssetError("asset_source_missing", f"{requirement_id}: asset path does not exist: {target}")
    if kind == "file" and not target.is_file():
        raise AssetError("asset_kind_mismatch", f"{requirement_id}: kind file requires a regular file: {target}")
    if kind == "directory" and not target.is_dir():
        raise AssetError("asset_kind_mismatch", f"{requirement_id}: kind directory requires a directory: {target}")
    digest = _sha256_file(target) if target.is_file() else None
    return {
        "requirement_id": requirement_id,
        "kind": kind,
        "origin": "store" if store_ok else "workspace",
        "path": str(target),
        "realpath": str(target),
        "mount": mount,
        "sha256": digest,
        "size": _size_of(target),
        "media_type": mimetypes.guess_type(target.name)[0],
        "mode": "ro",
        "share": "workspace" if workspace_ok else "host",
    }


def finalize_plan(
    document: Mapping[str, Any],
    *,
    created_at: str | None = None,
    data_root: str | Path | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Validate and re-finalize an edited resolved capsule plan.

    Capsule plans address one concrete requirement resolution, so paths are
    re-checked and the digest-bound fields (``sha256``, ``size``, ``realpath``)
    are recomputed from the new local target.  The requirements digest and
    unresolved set are intentionally preserved from the original plan.
    """

    if not isinstance(document, Mapping):
        raise AssetError("asset_plan_invalid", "asset plan must be an object")
    if document.get("schema") != SCHEMA_ID:
        raise AssetError("asset_plan_invalid", "schema must be asset-plan/1")
    if data_root is None:
        raise AssetError("asset_plan_invalid", "editing a capsule asset plan requires a data root")
    created_by = document.get("created_by")
    if not isinstance(created_by, Mapping) or not isinstance(created_by.get("username"), str) or not created_by["username"]:
        raise AssetError("asset_plan_invalid", "created_by.username must be a non-empty string")
    owner = created_by["username"]
    if actor is not None and actor != owner:
        raise AssetError("asset_plan_invalid", "created_by.username does not match the plan owner")
    requirements_sha256 = document.get("requirements_sha256")
    if not _is_sha256(requirements_sha256):
        raise AssetError("asset_plan_invalid", "requirements_sha256 must be 64 lowercase hex characters")
    raw_entries = document.get("entries")
    raw_unresolved = document.get("unresolved")
    if not isinstance(raw_entries, list) or not isinstance(raw_unresolved, list):
        raise AssetError("asset_plan_invalid", "entries and unresolved must be arrays")
    data = Path(data_root).resolve()
    workspace = _workspace_root(data, owner)
    entries = []
    for entry in raw_entries:
        if not isinstance(entry, Mapping):
            raise AssetError("asset_plan_invalid", "entries must be objects")
        entries.append(_finalized_entry(entry, data, data, workspace))
    unresolved = [dict(item) if isinstance(item, Mapping) else item for item in raw_unresolved]
    digest = content_sha256(requirements_sha256, entries, unresolved)
    result = {
        "schema": SCHEMA_ID,
        "plan_id": "asp1_" + digest[:32],
        "content_sha256": digest,
        "requirements_sha256": requirements_sha256,
        "entries": entries,
        "unresolved": unresolved,
        "target": "local",
        "created_at": created_at or document.get("created_at") or _now(),
        "created_by": dict(created_by),
    }
    if document.get("capsule_id"):
        result["capsule_id"] = document["capsule_id"]
    if isinstance(document.get("origin"), Mapping):
        result["origin"] = dict(document["origin"])
    return validate_resolved(result)


def finalize_plan_edit(
    document: Mapping[str, Any],
    existing: Mapping[str, Any],
    *,
    data_root: str | Path | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Finalize an edit while preserving the saved resolver plan identity.

    Resolver plans are content-addressed when first created.  A saved plan is
    editable under that original ``asp1_`` id; the freshly computed content
    digest is stored in ``content_sha256`` and is validated on every read.
    """

    if not isinstance(existing, Mapping):
        raise AssetError("asset_plan_invalid", "existing asset plan must be an object")
    saved_id = existing.get("plan_id")
    if not isinstance(saved_id, str) or not PLAN_ID_PATTERN.match(saved_id):
        raise AssetError("asset_plan_invalid", "plan_id must look like asp1_<32hex>")
    if not isinstance(document, Mapping) or document.get("plan_id") != saved_id:
        raise AssetError("asset_plan_id_mismatch", "plan_id cannot be changed while editing a saved plan")
    candidate = dict(document)
    # Provenance is server-owned.  Restore it here as well as at the HTTP and
    # CLI boundaries so direct callers cannot change it through an edit.
    for key in ("created_by", "created_at", "capsule_id", "origin"):
        if key in existing:
            candidate[key] = existing[key]
        else:
            candidate.pop(key, None)
    checked = finalize_plan(
        candidate,
        created_at=existing.get("created_at"),
        data_root=data_root,
        actor=actor,
    )
    checked["plan_id"] = saved_id
    return validate_resolved(checked)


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
    "is_resolver_plan",
    "resolve",
    "validate",
    "validate_resolved",
    "finalize_plan",
    "finalize_plan_edit",
    "save_plan",
    "plan_id",
    "content_sha256",
]

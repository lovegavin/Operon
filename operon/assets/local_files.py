"""Local file acquisition for docs/protocol/{asset-plan,asset-library}.md."""

from __future__ import annotations

from pathlib import Path

from ..accounts import USERNAME_PATTERN
from ..graphs.bindings import _filename, validate_declaration, validate_files
from . import blob_store, requirements as requirement_lib, resolver
from .canonical import canonical_bytes
from .errors import AssetError


def _checked(document: dict) -> dict:
    try:
        validate_files(document.get("requirements") if isinstance(document, dict) else None)
        return requirement_lib.validate(document)
    except ValueError as exc:
        raise AssetError("asset_requirements_invalid", str(exc)) from exc


def requirements(operators: dict) -> dict:
    """Collect declarations from the approved catalog or verified frozen operators."""
    entries = {}
    for metadata, _ in operators.values():
        validate_declaration(metadata)
        for entry in metadata["assets"]:
            if entries.setdefault(entry["id"], entry) != entry:
                raise AssetError("asset_requirements_invalid", "conflicting local file requirements")
    document = requirement_lib.empty()
    document["requirements"] = [entries[key] for key in sorted(entries)]
    return _checked(document)


def _workspace(data: Path, actor: str) -> Path:
    if not isinstance(actor, str) or not USERNAME_PATTERN.fullmatch(actor):
        raise AssetError("asset_path_denied", "expected the authenticated local account")
    workspace = data.resolve() / resolver.WORKSPACES_DIR / actor
    if workspace.resolve() != workspace:
        raise AssetError("asset_path_denied", "unexpected workspace link")
    return workspace


def _source(workspace: Path, hint: str) -> Path:
    if not isinstance(hint, str) or not hint:
        raise AssetError("asset_path_denied", "expected a relative workspace filename")
    try:
        for part in hint.split("/"):
            _filename(part, "local file")
    except ValueError as exc:
        raise AssetError("asset_path_denied", "expected a relative workspace filename") from exc
    path = workspace / hint
    if path.resolve() != path:
        raise AssetError("asset_path_denied", "unexpected workspace link")
    return path


def link_plan(data: Path, actor: str, requirements: dict, sources: dict, *, capsule_id=None) -> dict:
    """Bind each digest to a selected local file, without modifying the library."""
    checked = _checked(requirements)
    expected = {item["selector"]["sha256"] for item in checked["requirements"]}
    if not isinstance(sources, dict) or sources.keys() != expected:
        raise AssetError("asset_plan_incomplete", "select one local file per required digest")
    try:
        workspace = _workspace(Path(data), actor)
        entries = [{"requirement_id": item["id"], "mount": item["mount"], "kind": item["kind"],
                    "path": str(_source(workspace, sources[item["selector"]["sha256"]]))}
                   for item in checked["requirements"]]
        raw = {"schema": resolver.SCHEMA_ID, "created_by": {"username": actor},
               "requirements_sha256": requirement_lib.sha256(checked), "entries": entries, "unresolved": []}
        if capsule_id is not None:
            raw["capsule_id"] = capsule_id
        plan = resolver.finalize_plan(raw, data_root=data, actor=actor)
        for item, entry in zip(checked["requirements"], plan["entries"], strict=True):
            selector = item["selector"]
            if entry["sha256"] != selector["sha256"]:
                raise AssetError("asset_mismatch", "local file digest does not match " + item["id"])
            entry["media_type"] = entry["media_type"] or "application/octet-stream"
            blob_store.check_selector(selector, entry["size"], entry["media_type"])
            entry["sources"] = [{"kind": "local", "mode": "hardlink", "path": entry["path"]}]
            entry["placement"] = f"{resolver.ASSET_DIR}/{resolver.BLOBS_DIR}/{entry['sha256']}"
        plan["content_sha256"] = resolver.content_sha256(plan["requirements_sha256"], plan["entries"], [])
        plan["plan_id"] = resolver.plan_id(plan["requirements_sha256"], plan["entries"], [])
        return resolver.validate_resolved(plan)
    except blob_store.BlobStoreError as exc:
        raise AssetError(exc.code, exc.message) from exc
    except (OSError, RuntimeError) as exc:
        raise AssetError("asset_source_missing", "cannot read local file") from exc


def link(data: Path, actor: str, requirements: dict, plan: dict) -> list[dict]:
    """Recheck the complete plan against current sources before linking any file."""
    try:
        workspace = _workspace(Path(data), actor)
        checked = resolver.validate_resolved(plan)
        sources = {item["sha256"]: Path(item["path"]).relative_to(workspace).as_posix()
                   for item in checked["entries"]}
        expected = link_plan(data, actor, requirements, sources, capsule_id=checked.get("capsule_id"))
        expected["created_at"] = checked["created_at"]
        if canonical_bytes(expected) != canonical_bytes(checked):
            raise AssetError("asset_plan_invalid", "local file plan differs from its requirements")
        records = []
        for entry in expected["entries"]:
            blob_store.link_asset(data, Path(entry["path"]), entry["media_type"],
                                  entry["sha256"], entry["size"])
            records.append({field: entry[field] for field in ("requirement_id", "sha256", "size", "media_type")})
        return records
    except blob_store.BlobStoreError as exc:
        raise AssetError(exc.code, exc.message) from exc
    except (KeyError, ValueError) as exc:
        raise AssetError("asset_path_denied", "expected a local workspace source") from exc
    except (OSError, RuntimeError) as exc:
        raise AssetError("asset_link_unavailable", "cannot link local file") from exc

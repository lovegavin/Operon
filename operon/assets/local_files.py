"""Local file acquisition for docs/protocol/{asset-plan,asset-library}.md."""

from __future__ import annotations

from pathlib import Path

from ..graphs.bindings import _filename, _identity, validate_declaration, validate_files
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


def link_plan(data: Path, actor: str, requirements: dict, sources: dict, *, capsule_id=None,
              created_at=None) -> dict:
    """Bind each digest to a selected local file, without modifying the library."""
    checked = _checked(requirements)
    expected = {item["selector"]["sha256"] for item in checked["requirements"]}
    if not isinstance(sources, dict) or sources.keys() != expected:
        raise AssetError("asset_plan_incomplete", "select one local file per required digest")
    try:
        workspace = resolver._workspace_root(data, actor, created_at=created_at)
        entries = [{"requirement_id": item["id"], "mount": item["mount"], "kind": item["kind"],
                    "path": str(_source(workspace, sources[item["selector"]["sha256"]]))}
                   for item in checked["requirements"]]
        raw = {"schema": resolver.SCHEMA_ID, "created_by": {"username": actor},
               "requirements_sha256": requirement_lib.sha256(checked), "entries": entries, "unresolved": []}
        if created_at is not None:
            raw["created_by"]["account_created_at"] = created_at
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
    return _apply_links(data, actor, requirements, plan)[0]


def _apply_links(data: Path, actor: str, requirements: dict, plan: dict) -> tuple[list[dict], set[str]]:
    """Recheck the complete plan against current sources before linking any file."""
    try:
        checked = resolver.validate_resolved(plan)
        created_at = checked["created_by"].get("account_created_at")
        workspace = resolver._workspace_root(data, actor, created_at=created_at)
        sources = {item["sha256"]: Path(item["path"]).relative_to(workspace).as_posix()
                   for item in checked["entries"]}
        expected = link_plan(data, actor, requirements, sources, capsule_id=checked.get("capsule_id"),
                             created_at=created_at)
        expected["created_at"] = checked["created_at"]
        if canonical_bytes(expected) != canonical_bytes(checked):
            raise AssetError("asset_plan_invalid", "local file plan differs from its requirements")
        added = blob_store.link_assets(data, expected["entries"])
        records = [{field: entry[field] for field in ("requirement_id", "sha256", "size", "media_type")}
                   for entry in expected["entries"]]
        return records, added
    except blob_store.BlobStoreError as exc:
        raise AssetError(exc.code, exc.message) from exc
    except (KeyError, ValueError) as exc:
        raise AssetError("asset_path_denied", "expected a local workspace source") from exc
    except (OSError, RuntimeError) as exc:
        raise AssetError("asset_link_unavailable", "cannot link local file") from exc


def _reference(item):
    return item["id"] + "@any@" + item["selector"]["sha256"]


def selection(operators, creator, *, capsule=None):
    """Project only the selected operators' file requirements into the asset plan."""
    from .plan import finalize_plan

    if len({name for name, _ in operators}) != len(operators):
        raise AssetError("asset_plan_invalid", "Select one implementation per operator name")
    files = requirements(operators)["requirements"]
    source = {"type": "library" if capsule is None else "capsule",
              "implementations": {name: version for name, version in sorted(operators)}, "files": files}
    if capsule is None:
        source["name"] = "tables"
    body = {"schema": "asset-plan/1", "source": source, "created_by": creator,
            "operators": {name: [_reference(item) for item in meta["assets"]]
                          for (name, _), (meta, _) in operators.items()},
            "entries": [_entry(item, item["mount"]) for item in files]}
    if capsule is not None:
        body["capsule_id"] = capsule
    return finalize_plan(body)


def _entry(item, path):
    selector = item["selector"]
    digest = selector["sha256"]
    entry = {"kind": "resource", "id": item["id"], "version": digest,
             "platform": "any", "unpack": "none", "sha256": digest,
             "placement": f"{resolver.ASSET_DIR}/{resolver.BLOBS_DIR}/{digest}",
             "sources": [{"kind": "local", "path": path, "mode": "hardlink"}]}
    if selector.get("min_bytes") == selector.get("max_bytes") and "min_bytes" in selector:
        entry["size"] = selector["min_bytes"]
    return entry


def validate_selection(document):
    from ..analysis import _CAPSULE

    source = document["source"]
    files = source["files"]
    allowed = {"schema", "plan_id", "created_at", "created_by", "content_sha256", "origin", "source",
               "operators", "entries", "bytes_total", "capsule_id"}
    fields = {"type", "implementations", "files"}
    if source["type"] == "capsule":
        identifier = document.get("capsule_id")
        if not isinstance(identifier, str) or not _CAPSULE.fullmatch(identifier):
            raise AssetError("asset_plan_invalid", "Expected a frozen capsule id")
    elif source["type"] == "library" and source.get("name") == "tables" and "capsule_id" not in document:
        fields.add("name")
    else:
        raise AssetError("asset_plan_invalid", "Expected a table library or frozen capsule")
    if source.keys() != fields or document.keys() - allowed:
        raise AssetError("asset_plan_invalid", "Unexpected file selection fields")
    versions, operators = source["implementations"], document.get("operators")
    if (not isinstance(versions, dict) or not versions or not isinstance(operators, dict)
            or versions.keys() != operators.keys()):
        raise AssetError("asset_plan_invalid", "Select concrete operator implementations")
    try:
        validate_files(files)
        for name, version in versions.items():
            _identity({"name": name, "version": version})
    except ValueError as error:
        raise AssetError("asset_plan_invalid", str(error)) from error
    if (any(len(refs) != len(set(refs)) for refs in operators.values())
            or {ref for refs in operators.values() for ref in refs} != {_reference(f) for f in files}
            or len(document["entries"]) != len(files)):
        raise AssetError("asset_plan_invalid", "File references must match the selected operators")
    for item, entry in zip(files, document["entries"], strict=True):
        sources = entry.get("sources")
        if not isinstance(sources, list) or len(sources) != 1:
            raise AssetError("asset_plan_invalid", "Select a single local file per artifact")
        path = sources[0].get("path")
        if not isinstance(path, str) or entry != _entry(item, path):
            raise AssetError("asset_plan_invalid", "Only the local source path can change")
        try:
            for part in path.split("/"):
                _filename(part, "local file")
        except ValueError as error:
            raise AssetError("asset_path_denied", "Choose a workspace-relative filename") from error


def deploy_selection(data, account, document, *, dry_run, max_bytes, budget_bytes):
    """Perform administrator-approved links under docs/protocol/asset-library.md."""
    from ..authorization import is_admin

    if not account or not is_admin(account) or account.get("status") != "active" or account.get("locked"):
        raise AssetError("permission_denied", "An active local administrator must supply shared files")
    if any(limit is not None and (type(limit) is not int or limit < 0) for limit in (max_bytes, budget_bytes)):
        raise AssetError("invalid_argument", "File limits must be non-negative byte counts")
    if not document["entries"]:
        raise AssetError("asset_plan_empty", "No external files are required")
    actor = account["username"]
    needed, paths, skipped = [], {}, []
    for item, entry in zip(document["source"]["files"], document["entries"], strict=True):
        selector = item["selector"]
        digest = selector["sha256"]
        try:
            size = blob_store.supply(data, selector, None)
        except blob_store.BlobStoreError as exc:
            if exc.code != "asset_not_found":
                raise AssetError(exc.code, exc.message) from exc
            path = entry["sources"][0]["path"]
            if paths.setdefault(digest, path) != path:
                raise AssetError("asset_plan_invalid", "Choose one source for each digest")
            needed.append(item)
        else:
            skipped.append({"id": item["id"], "mode": "existing", "sha256": digest, "size": size})
    request = {**requirement_lib.empty(), "requirements": needed}
    checked = link_plan(data, actor, request, paths, capsule_id=document.get("capsule_id"),
                        created_at=account["created_at"])
    sizes = {row["sha256"]: row["size"] for row in checked["entries"]}
    if ((max_bytes is not None and any(size > max_bytes for size in sizes.values()))
            or (budget_bytes is not None and sum(sizes.values()) > budget_bytes)):
        raise AssetError("asset_over_budget", "Selected files exceed the allowed bytes")
    result = {"plan_id": document["plan_id"], "network_downloads": 0, "mode": "hardlink",
              "dry_run": dry_run, "installed": [], "skipped": skipped,
              "entries": [{"id": row["requirement_id"], "size": row["size"], "sha256": row["sha256"],
                           "placement": row["placement"]} for row in checked["entries"]]}
    if dry_run and needed:
        try:
            blob_store.link_assets(data, checked["entries"], dry_run=True)
        except blob_store.BlobStoreError as exc:
            raise AssetError(exc.code, exc.message) from exc
    elif needed:
        receipts, added = _apply_links(data, actor, request, checked)
        for row in receipts:
            digest = row["sha256"]
            if digest in added:
                result["installed"].append({"id": row["requirement_id"], "mode": "hardlink", **row})
                added.remove(digest)
            else:
                skipped.append({"id": row["requirement_id"], "mode": "existing",
                                "sha256": digest, "size": row["size"]})
    return result


def verify_selection(store, document, *, measure=False):
    from .plan import STATUS_MISMATCH, STATUS_MISSING, STATUS_READY, STATUS_STALE

    checks = []
    for item in document["source"]["files"]:
        check = {"id": item["id"], "state": STATUS_READY}
        try:
            if store.name != resolver.ASSET_DIR:
                raise blob_store.BlobStoreError("asset_not_found", "Expected the root's installed file library")
            size = blob_store.supply(store.parent, item["selector"], None)
            if measure:
                check["observed"] = {"bytes": size, "sha256": item["selector"]["sha256"],
                                     "artifact_type": "file", "pinned": True}
        except blob_store.BlobStoreError as error:
            state = {"asset_not_found": STATUS_MISSING, "asset_mismatch": STATUS_MISMATCH}
            check.update(state=state.get(error.code, STATUS_STALE), reason=error.code)
        checks.append(check)
    return checks

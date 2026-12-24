"""Local file acquisition for docs/protocol/{asset-plan,asset-library}.md."""

from __future__ import annotations

from collections import Counter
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
    paths = {item["id"]: sources[item["selector"]["sha256"]] for item in checked["requirements"]}
    return _link_requirements(data, actor, checked, paths, capsule_id=capsule_id, created_at=created_at)


def _link_requirements(data, actor, checked, paths, *, capsule_id=None, created_at=None):
    """Check each declared path, including distinct filenames with identical bytes."""
    try:
        workspace = resolver._workspace_root(data, actor, created_at=created_at)
        entries = [{"requirement_id": item["id"], "mount": item["mount"], "kind": item["kind"],
                    "path": str(_source(workspace, paths[item["id"]]))}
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


def _apply_links(data: Path, actor: str, requirements: dict, plan: dict, *, downloaded=()) -> tuple[list[dict], set[str]]:
    """Recheck the complete plan against current sources before linking any file."""
    try:
        checked = resolver.validate_resolved(plan)
        created_at = checked["created_by"].get("account_created_at")
        workspace = resolver._workspace_root(data, actor, created_at=created_at)
        paths = {item["requirement_id"]: Path(item["path"]).relative_to(workspace).as_posix()
                 for item in checked["entries"]}
        expected = _link_requirements(data, actor, _checked(requirements), paths,
                                      capsule_id=checked.get("capsule_id"), created_at=created_at)
        expected["created_at"] = checked["created_at"]
        if canonical_bytes(expected) != canonical_bytes(checked):
            raise AssetError("asset_plan_invalid", "local file plan differs from its requirements")
        entries = [*expected["entries"], *downloaded]
        added = blob_store.link_assets(data, entries)
        records = [{field: entry[field] for field in ("requirement_id", "sha256", "size", "media_type")}
                   for entry in entries]
        return records, added
    except blob_store.BlobStoreError as exc:
        raise AssetError(exc.code, exc.message) from exc
    except (KeyError, ValueError) as exc:
        raise AssetError("asset_path_denied", "expected a local workspace source") from exc
    except (OSError, RuntimeError) as exc:
        raise AssetError("asset_link_unavailable", "cannot link local file") from exc


def _reference(item):
    return item["id"] + "@any@" + item["selector"]["sha256"]


def _operator_keys(identities, *, frozen):
    """Disambiguate coexisting versions in a single graph (docs/protocol/graph.md)."""
    counts = Counter(name for name, _ in identities)
    if not frozen and any(count > 1 for count in counts.values()):
        raise AssetError("asset_plan_invalid", "Select one implementation per operator name")
    return {(name if counts[name] == 1 else f"{name}@{version}"): (name, version)
            for name, version in sorted(identities)}


def selection(operators, creator, *, capsule=None, library=None, sources=None):
    """Project only the selected operators' file requirements into the asset plan."""
    from .plan import finalize_plan

    keys = _operator_keys(operators, frozen=capsule is not None)
    files = requirements(operators)["requirements"]
    source = {"type": "library" if capsule is None else "capsule",
              "implementations": {key: version for key, (_, version) in keys.items()}, "files": files}
    if capsule is None:
        source["name"] = library["name"] if library else "tables"
        if library:
            source["library_version"] = library["version"]
    body = {"schema": "asset-plan/1", "source": source,
            "operators": {key: [_reference(item) for item in operators[identity][0]["assets"]]
                          for key, identity in keys.items()},
            "entries": [_entry(item, item["mount"]) for item in files]}
    if creator is not None:
        body["created_by"] = creator
    for entry in body["entries"]:
        if sources and entry["id"] in sources:
            entry.update(sources[entry["id"]])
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


def validate_path(path):
    try:
        for part in path.split("/"):
            _filename(part, "local file")
    except ValueError as error:
        raise AssetError("asset_path_denied", "Choose a workspace-relative filename") from error


def validate_selection(document):
    from ..analysis import _CAPSULE

    source = document["source"]
    files = source["files"]
    allowed = {"schema", "plan_id", "created_at", "created_by", "content_sha256", "origin", "source",
               "operators", "entries", "bytes_total", "capsule_id"}
    fields = {"type", "implementations", "files"}
    packaged = "library_version" in source
    if source["type"] == "capsule":
        identifier = document.get("capsule_id")
        if not isinstance(identifier, str) or not _CAPSULE.fullmatch(identifier):
            raise AssetError("asset_plan_invalid", "Expected a frozen capsule id")
    elif source["type"] == "library" and source.get("name") == "tables" and "capsule_id" not in document:
        fields.add("name")
    elif source["type"] == "library" and packaged and "capsule_id" not in document:
        fields.update({"name", "library_version"})
    else:
        raise AssetError("asset_plan_invalid", "Expected a library or frozen capsule")
    if source.keys() != fields or document.keys() - allowed:
        raise AssetError("asset_plan_invalid", "Unexpected file selection fields")
    versions, operators = source["implementations"], document.get("operators")
    if (not isinstance(versions, dict) or not versions or not isinstance(operators, dict)
            or versions.keys() != operators.keys() or not all(isinstance(key, str) for key in versions)):
        raise AssetError("asset_plan_invalid", "Select concrete operator implementations")
    try:
        validate_files(files)
        identities = [_identity({"name": key.partition("@")[0], "version": version})
                      for key, version in versions.items()]
        keys = _operator_keys(identities, frozen=source["type"] == "capsule")
        if versions != {key: version for key, (_, version) in keys.items()}:
            raise AssetError("asset_plan_invalid", "Expected exact implementation references")
    except ValueError as error:
        raise AssetError("asset_plan_invalid", str(error)) from error
    if (any(len(refs) != len(set(refs)) for refs in operators.values())
            or {ref for refs in operators.values() for ref in refs} != {_reference(f) for f in files}
            or len(document["entries"]) != len(files)):
        raise AssetError("asset_plan_invalid", "File references must match the selected operators")
    if packaged:
        from . import library_files

        library_files.validate_origin(source)
    for item, entry in zip(files, document["entries"], strict=True):
        if packaged:
            library_files.validate_sources(item, entry)
            continue
        sources = entry.get("sources")
        if not isinstance(sources, list) or len(sources) != 1:
            raise AssetError("asset_plan_invalid", "Select a single local file per artifact")
        path = sources[0].get("path")
        if not isinstance(path, str) or entry != _entry(item, path):
            raise AssetError("asset_plan_invalid", "Only the local source path can change")
        validate_path(path)


def _fetched_paths(workspace, directory, entries):
    from .fetch import _plan_files

    try:
        folder = Path(directory).absolute()
        if folder.resolve() != folder or not folder.is_relative_to(workspace):
            raise ValueError
        downloads, _ = _plan_files(entries, folder)
        if not downloads:
            raise AssetError("invalid_argument", "This library only requires workspace links")
        return {item["entry"]: Path(item["target"]).relative_to(workspace).as_posix() for item in downloads}
    except (OSError, RuntimeError, ValueError) as exc:
        raise AssetError("asset_path_denied", "Choose a download directory in your own workspace") from exc


def _planned_files(document):
    """Check narrower packaged sizes without changing the operator declaration."""
    for item, entry in zip(document["source"]["files"], document["entries"], strict=True):
        if "size" in entry:
            selector = {**item["selector"], "min_bytes": entry["size"], "max_bytes": entry["size"]}
            item = {**item, "selector": selector}
        yield item, entry


def deploy_selection(data, account, document, *, dry_run, max_bytes, budget_bytes, approved=False,
                     fetched_dir=None):
    """Perform administrator-approved links under docs/protocol/asset-library.md."""
    from contextlib import nullcontext
    from tempfile import TemporaryDirectory

    from ..authorization import is_admin
    from . import library_files

    if (not is_admin(account) or account.get("status") != "active" or account.get("locked")
            or not account.get("username") or not account.get("created_at")):
        raise AssetError("permission_denied", "An active local administrator must supply shared files")
    if any(limit is not None and (type(limit) is not int or limit < 0) for limit in (max_bytes, budget_bytes)):
        raise AssetError("invalid_argument", "File limits must be non-negative byte counts")
    if not document["entries"]:
        raise AssetError("asset_plan_empty", "No external files are required")
    actor = account["username"]
    if document["source"].get("library_version"):
        library_files.check_provenance(data, document)
    workspace = resolver._workspace_root(data, actor, created_at=account["created_at"])
    fetched = {} if fetched_dir is None else _fetched_paths(workspace, fetched_dir, document["entries"])
    needed, paths, skipped, remote = [], {}, [], []
    for item, entry in _planned_files(document):
        selector = item["selector"]
        digest = selector["sha256"]
        try:
            size = blob_store.supply(data, selector, None)
        except blob_store.BlobStoreError as exc:
            if exc.code != "asset_not_found":
                raise AssetError(exc.code, exc.message) from exc
            path = next((s["path"] for s in entry["sources"] if s["kind"] == "local"), None)
            if item["id"] in fetched:
                path = fetched[item["id"]]
            elif (any(s["kind"] == "https" for s in entry["sources"])
                  and (not path or not _source(workspace, path).is_file())):
                remote.append((item, entry))
                continue
            paths[item["id"]] = path
            needed.append(item)
        else:
            skipped.append({"id": item["id"], "mode": "existing", "sha256": digest, "size": size})
    request = _checked({**requirement_lib.empty(), "requirements": needed})
    checked = _link_requirements(data, actor, request, paths, capsule_id=document.get("capsule_id"),
                                 created_at=account["created_at"])
    local = {row["sha256"]: row for row in checked["entries"]}
    transfers = {entry["sha256"] for _, entry in remote} - local.keys()
    if transfers and not (approved or dry_run):
        raise AssetError("permission_denied", "Save the selected files with asset resolve --save and "
                         "approve that exact plan before downloading")
    directory = TemporaryDirectory(prefix=".acquire-", dir=data) if transfers and not dry_run else nullcontext()
    result = {"plan_id": document["plan_id"], "network_downloads": len(transfers),
              "mode": "hardlink", "dry_run": dry_run, "installed": [], "skipped": skipped}
    try:
        with directory as folder:
            downloaded = library_files.stage_downloads(remote, Path(folder) if folder else None,
                                                       local, max_bytes, budget_bytes)
            result["entries"] = [{"id": row["requirement_id"], "size": row["size"], "sha256": row["sha256"],
                                  "placement": row["placement"]} for row in [*checked["entries"], *downloaded]]
            if dry_run:
                blob_store.link_assets(data, checked["entries"], dry_run=True)
            elif needed or remote:
                receipts, added = _apply_links(data, actor, request, checked, downloaded=downloaded)
                remote_ids = {row["requirement_id"] for row in downloaded}
                for row in receipts:
                    digest = row["sha256"]
                    if digest in added:
                        mode = "download" if row["requirement_id"] in remote_ids else "hardlink"
                        result["installed"].append({"id": row["requirement_id"], "mode": mode, **row})
                        added.remove(digest)
                    else:
                        skipped.append({"id": row["requirement_id"], "mode": "existing",
                                        "sha256": digest, "size": row["size"]})
    except blob_store.BlobStoreError as exc:
        raise AssetError(exc.code, exc.message) from exc
    except OSError:
        raise AssetError("asset_unavailable", "Cannot prepare the selected files") from None
    return result


def verify_selection(store, document, *, measure=False):
    from .plan import STATUS_MISMATCH, STATUS_MISSING, STATUS_READY, STATUS_STALE

    checks = []
    for item, _ in _planned_files(document):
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

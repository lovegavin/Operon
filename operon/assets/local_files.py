"""Local file acquisition for docs/protocol/{asset-plan,asset-library}.md."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import stat

from ..graphs.bindings import _filename, _identity, operator_ref, reference_key, validate_declaration, validate_files
from . import blob_store, requirements as requirement_lib, resolver
from .canonical import canonical_bytes
from .errors import AssetError
from .manifest import acquisition_entries, has_historical_placement


def _checked(document: dict) -> dict:
    try:
        validate_files(document.get("requirements") if isinstance(document, dict) else None)
        return requirement_lib.validate(document)
    except ValueError as exc:
        raise AssetError("asset_requirements_invalid", str(exc)) from exc


def requirements(operators: dict) -> dict:
    """Collect declarations from the approved catalog or verified frozen operators."""
    entries = {}
    for key, (metadata, _) in operators.items():
        validate_declaration(metadata)
        if _identity(metadata) != key:
            raise AssetError("asset_requirements_invalid", "Operator identity differs from its file declaration")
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


def _local_entry(data, workspace, item, hint):
    """Read the selected file on a single handle, before publishing any links."""
    from .. import analysis_files
    from ..analysis import AnalysisError
    from .media import guess_media_type

    source = _source(workspace, hint)
    try:
        data = Path(data).resolve()
        parts = source.parent.relative_to(data).parts
        with analysis_files._pinned_directory(data, parts) as (_, parent, _):
            info = analysis_files._lstat(source, parent)
            if not analysis_files._plain(info) or not stat.S_ISREG(info.st_mode):
                raise AssetError("asset_kind_mismatch", "Expected a regular workspace file")
            media = guess_media_type(source.name) or "application/octet-stream"
            selector = item["selector"]
            blob_store.check_selector(selector, info.st_size, media)
            with os.fdopen(analysis_files._open(source, parent, folder=False), "rb") as handle:
                opened = os.fstat(handle.fileno())
                if not os.path.samestat(info, opened) or not stat.S_ISREG(opened.st_mode):
                    raise AssetError("asset_mismatch", "Workspace file changed")
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
                after = os.fstat(handle.fileno())
                current = analysis_files._lstat(source, parent)
                if (digest != selector["sha256"] or not os.path.samestat(opened, current)
                        or after.st_size != info.st_size or after.st_mtime_ns != info.st_mtime_ns):
                    raise AssetError("asset_mismatch", "Workspace file differs from " + item["id"])
    except (AnalysisError, ValueError) as exc:
        raise AssetError("asset_path_denied", "Expected a workspace file") from exc
    return {"requirement_id": item["id"], "path": str(source), "size": info.st_size,
            "media_type": media, "sha256": digest,
            "sources": [{"kind": "local", "mode": "hardlink", "path": str(source)}]}


def _validate_origin(capsule_id, created_at):
    from ..analysis import _CAPSULE

    if capsule_id is not None and (not isinstance(capsule_id, str) or not _CAPSULE.fullmatch(capsule_id)):
        raise AssetError("asset_plan_invalid", "Expected a frozen capsule id")
    if created_at is not None and (not isinstance(created_at, str) or not created_at.strip()):
        raise AssetError("asset_plan_invalid", "Expected an account creation time")


def _link_requirements(data, actor, checked, paths, *, capsule_id=None, created_at=None):
    """Bind selected bytes in memory for docs/protocol/asset-library.md."""
    _validate_origin(capsule_id, created_at)
    try:
        workspace = resolver._workspace_root(data, actor, created_at=created_at)
        entries = [_local_entry(data, workspace, item, paths[item["id"]]) for item in checked["requirements"]]
        owner = {"username": actor}
        if created_at is not None:
            owner["account_created_at"] = created_at
        binding = {"created_by": owner, "requirements": checked["requirements"], "entries": entries}
        if capsule_id is not None:
            binding["capsule_id"] = capsule_id
        return binding
    except blob_store.BlobStoreError as exc:
        raise AssetError(exc.code, exc.message) from exc
    except (OSError, RuntimeError) as exc:
        raise AssetError("asset_source_missing", "cannot read local file") from exc


def link(data: Path, actor: str, requirements: dict, plan: dict) -> list[dict]:
    return _apply_links(data, actor, requirements, plan)[0]


def _apply_links(data: Path, actor: str, requirements: dict, plan: dict, *, downloaded=()) -> tuple[list[dict], set[str]]:
    """Recheck the complete plan against current sources before linking any file."""
    try:
        if (not isinstance(plan, dict) or not isinstance(plan.get("created_by"), dict)
                or plan["created_by"].get("username") != actor or not isinstance(plan.get("entries"), list)):
            raise AssetError("asset_plan_invalid", "Invalid workspace selection")
        created_at = plan["created_by"].get("account_created_at")
        _validate_origin(plan.get("capsule_id"), created_at)
        workspace = resolver._workspace_root(data, actor, created_at=created_at)
        paths = {item["requirement_id"]: Path(item["path"]).relative_to(workspace).as_posix()
                 for item in plan["entries"]}
        expected = _link_requirements(data, actor, _checked(requirements), paths,
                                      capsule_id=plan.get("capsule_id"), created_at=created_at)
        if canonical_bytes(expected) != canonical_bytes(plan):
            raise AssetError("asset_plan_invalid", "Local file selection differs from its requirements")
        entries = [*expected["entries"], *downloaded]
        added = blob_store.link_assets(data, entries)
        records = [{field: entry[field] for field in ("requirement_id", "sha256", "size", "media_type")}
                   for entry in entries]
        return records, added
    except blob_store.BlobStoreError as exc:
        raise AssetError(exc.code, exc.message) from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise AssetError("asset_path_denied", "expected a local workspace source") from exc
    except (OSError, RuntimeError) as exc:
        raise AssetError("asset_link_unavailable", "cannot link local file") from exc


def _reference(item):
    return item["id"] + "@any@" + item["selector"]["sha256"]


def _operator_keys(identities, *, frozen):
    """Keep keys stable even when a second library is added to a frozen graph."""
    keys = {}
    for identity in identities:
        try:
            operator_ref(identity)
        except ValueError as exc:
            raise AssetError("asset_plan_invalid", str(exc)) from exc
        library, version, operator = identity
        label = f"{library}@{version}:{operator}"
        if label in keys:
            raise AssetError("asset_plan_invalid", "Duplicate operator reference")
        keys[label] = identity
    if not keys or (not frozen and len({identity[:2] for identity in keys.values()}) != 1):
        raise AssetError("asset_plan_invalid", "Select operators from a single library release")
    return dict(sorted(keys.items()))


def selection_body(operators, *, frozen, library=None, sources=None):
    """Project the selected operators' acquisition instructions without any local identity."""
    from .plan import SCHEMA_ID, _entry_bytes

    keys = _operator_keys(operators, frozen=frozen)
    files = requirements(operators)["requirements"]
    source = {"type": "capsule" if frozen else "library",
              "implementations": {key: operator_ref(identity) for key, identity in keys.items()}, "files": files}
    if not frozen:
        library_id, version, _ = next(iter(keys.values()))
        source.update(library_id=library_id, library_version=version)
        if library is not None:
            if (library.get("name"), library.get("version")) != (library_id, version):
                raise AssetError("asset_plan_invalid", "Operator does not belong to the selected library release")
            source["packaged"] = True
        elif library_id != "tables":
            raise AssetError("asset_plan_invalid", "Expected the table library")
    body = {"schema": SCHEMA_ID, "source": source,
            "operators": {key: [_reference(item) for item in operators[identity][0]["assets"]]
                          for key, identity in keys.items()},
            "entries": [_entry(item, item["mount"]) for item in files]}
    for item, entry in zip(files, body["entries"], strict=True):
        if sources and entry["id"] in sources:
            selected = sources[entry["id"]]
            if not isinstance(selected, dict) or selected.keys() - {"sources", "size"}:
                raise AssetError("asset_plan_invalid", "Unexpected acquisition fields")
            entry.update(selected)
        if frozen:
            from .library_files import validate_sources

            validate_sources(item, entry, frozen=True)
    body["bytes_total"] = _entry_bytes(body["entries"])
    return body


def selection(operators, creator, *, capsule=None, library=None, sources=None):
    from .plan import finalize_plan

    body = selection_body(operators, frozen=capsule is not None, library=library, sources=sources)
    if creator is not None:
        body["created_by"] = creator
    if capsule is not None:
        body["capsule_id"] = capsule
    return finalize_plan(body)


def _entry(item, path):
    selector = item["selector"]
    digest = selector["sha256"]
    entry = {"kind": "resource", "id": item["id"], "version": digest,
             "platform": "any", "unpack": "none", "sha256": digest,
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
               "operators", "entries", "bytes_total", "capsule_id", "asset_request_id"}
    fields = {"type", "implementations", "files"}
    packaged = source.get("packaged") is True
    if source["type"] == "capsule":
        identifier = document.get("capsule_id")
        if not isinstance(identifier, str) or not _CAPSULE.fullmatch(identifier):
            raise AssetError("asset_plan_invalid", "Expected a frozen capsule id")
    elif source["type"] == "library" and "capsule_id" not in document:
        fields.update({"library_id", "library_version"})
        if packaged:
            fields.add("packaged")
        elif source.get("library_id") != "tables":
            raise AssetError("asset_plan_invalid", "Expected the table library")
    else:
        raise AssetError("asset_plan_invalid", "Expected a library or frozen capsule")
    if source.keys() != fields or document.keys() - allowed:
        raise AssetError("asset_plan_invalid", "Unexpected file selection fields")
    references, operators = source["implementations"], document.get("operators")
    if (not isinstance(references, dict) or not references or not isinstance(operators, dict)
            or references.keys() != operators.keys() or not all(isinstance(key, str) for key in references)):
        raise AssetError("asset_plan_invalid", "Select concrete operator implementations")
    try:
        validate_files(files)
        identities = {key: reference_key(ref) for key, ref in references.items()}
        if identities != _operator_keys(identities.values(), frozen=source["type"] == "capsule"):
            raise AssetError("asset_plan_invalid", "Expected exact implementation references")
        if source["type"] == "library" and any(
                key[:2] != (source["library_id"], source["library_version"]) for key in identities.values()):
            raise AssetError("asset_plan_invalid", "Operator does not belong to the selected library release")
    except ValueError as error:
        raise AssetError("asset_plan_invalid", str(error)) from error
    if (any(len(refs) != len(set(refs)) for refs in operators.values())
            or {ref for refs in operators.values() for ref in refs} != {_reference(f) for f in files}
            or len(document["entries"]) != len(files)):
        raise AssetError("asset_plan_invalid", "File references must match the selected operators")
    from . import library_files

    if packaged:
        library_files.validate_origin(source)
    for item, entry in zip(files, acquisition_entries(document["entries"]), strict=True):
        if packaged or source["type"] == "capsule":
            library_files.validate_sources(item, entry, frozen=source["type"] == "capsule")
            continue
        sources = entry.get("sources")
        if not isinstance(sources, list) or len(sources) != 1:
            raise AssetError("asset_plan_invalid", "Select a single local file per artifact")
        path = sources[0].get("path")
        if not isinstance(path, str) or entry != _entry(item, path):
            raise AssetError("asset_plan_invalid", "Only the local source path can change")
        validate_path(path)


def _fetched_paths(workspace, directory, document):
    from .fetch import _file_limits, _plan_files

    try:
        folder = Path(directory).absolute()
        if folder.resolve() != folder or not folder.is_relative_to(workspace):
            raise ValueError
        downloads, _ = _plan_files(document["entries"], folder, limits=_file_limits(document))
        if not downloads:
            raise AssetError("invalid_argument", "This library only requires workspace links")
        return {item["entry"]: Path(item["target"]).relative_to(workspace).as_posix() for item in downloads}
    except (OSError, RuntimeError, ValueError) as exc:
        raise AssetError("asset_path_denied", "Choose a download directory in your own workspace") from exc


def _planned_files(document):
    """Check narrower packaged sizes without changing the operator declaration."""
    entries = acquisition_entries(document["entries"])
    for item, entry in zip(document["source"]["files"], entries, strict=True):
        if "size" in entry:
            selector = {**item["selector"], "min_bytes": entry["size"], "max_bytes": entry["size"]}
            item = {**item, "selector": selector}
        yield item, entry


def check_capsule_copy(document, original):
    """Only workspace link paths may differ from the verified original."""
    from .library_files import source_choices

    if (any(document.get(key) != original[key] for key in ("capsule_id", "source", "operators", "bytes_total"))
            or has_historical_placement(document["entries"]) != has_historical_placement(original["entries"])
            or source_choices(document) != source_choices(original)):
        raise AssetError("asset_plan_changed", "Saved selection differs from the frozen asset plan")
    return document["entries"] != original["entries"]


def check_capsule_origin(data, document, *, accounts=None, install_root=None, actor=None):
    """Bind the selection to its verified local capsule or the administrator's incoming request."""
    from ..accounts import Accounts, AccountsError
    from ..analysis import AnalysisError, Workspace
    from ..paths import secrets_dir
    from ..root_state import runtime_fingerprint

    creator = document.get("created_by")
    root = data.parent if install_root is None else install_root
    try:
        if (not isinstance(creator, dict) or creator.keys() != {"username", "root_id", "account_created_at"}
                or not isinstance(creator["username"], str) or not creator["username"]
                or not creator["root_id"] or creator["root_id"] != runtime_fingerprint(root, data)):
            raise ValueError
        if accounts is None:
            accounts = Accounts(data, secrets_dir(root))
        if accounts.data_root.resolve() != data.resolve():
            raise ValueError
        account, = accounts.list(only=creator["username"])
        if (account["created_at"] != creator["account_created_at"] or account["status"] != "active"
                or account["locked"]):
            raise ValueError
        if "asset_request_id" in document:
            from ..analysis_asset_requests import original_copy
            from .inspection import saved_match

            if not actor or any(account[key] != actor.get(key) for key in ("username", "created_at", "role")):
                raise ValueError
            match = saved_match(data, document["plan_id"])
            if not match or match[1] != document:
                raise AssetError("asset_plan_changed", "Reload the administrator's saved copy")
            original = original_copy(root, accounts, creator["root_id"], account, document)
        else:
            original, _ = Workspace(data, account).capsule_asset_plan(creator, document["capsule_id"])
    except (AccountsError, AnalysisError, OSError, ValueError) as exc:
        raise AssetError("permission_denied", "Cannot verify the creator's frozen capsule") from exc
    check_capsule_copy(document, original)


def deploy_selection(data, account, document, *, dry_run, max_bytes, budget_bytes, approved=False,
                     fetched_dir=None, accounts=None, install_root=None):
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
    if document["source"]["type"] == "capsule":
        if "asset_request_id" in document and not (approved or dry_run):
            raise AssetError("permission_denied", "Approve this exact saved request before deployment")
        check_capsule_origin(data, document, accounts=accounts, install_root=install_root, actor=account)
    elif document["source"].get("packaged"):
        library_files.check_provenance(data, document)
    workspace = resolver._workspace_root(data, actor, created_at=account["created_at"])
    fetched = {} if fetched_dir is None else _fetched_paths(workspace, fetched_dir, document)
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
    if transfers and fetched_dir is not None:
        raise AssetError("asset_source_missing", "Offline deployment requires every selected download")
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
            result["entries"] = [{"id": row["requirement_id"], "size": row["size"], "sha256": row["sha256"]}
                                 for row in [*checked["entries"], *downloaded]]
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

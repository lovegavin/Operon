"""Local file acquisition for docs/protocol/{asset-plan,asset-library}.md."""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
import hashlib
import os
from pathlib import Path
import stat

from ..graphs.bindings import _filename, _identity, operator_ref, reference_key, validate_structure, validate_files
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
        validate_structure(metadata)
        if _identity(metadata) != key:
            raise AssetError("asset_requirements_invalid", "Operator identity differs from its file declaration")
        for entry in metadata["assets"]:
            if entries.setdefault(entry["id"], entry) != entry:
                raise AssetError("asset_requirements_invalid", "conflicting local file requirements")
    document = requirement_lib.empty()
    document["requirements"] = [entries[key] for key in sorted(entries)]
    return _checked(document)


def _check_host_links(data, info, digest):
    """Only a previous link into this library may account for a second name."""
    if info.st_nlink == 1:
        return
    if info.st_nlink == 2:
        blob_store._check_paths(data)
        try:
            if os.path.samestat(info, blob_store._blob_path(data, digest).lstat()):
                return
        except FileNotFoundError:
            pass
    raise AssetError("asset_path_denied", "Choose a single file visible to this account")


@contextmanager
def _selected_source(data, base, hint, workspace, digest):
    """Resolve a user selection on the serving root. See docs/protocol/identity.md."""
    from .. import analysis_files
    from ..analysis import AnalysisError

    validate_path(hint, allow_absolute=workspace is not None)
    try:
        if workspace is not None:
            from ..file_browse import pinned_file_parent, workspace_path

            source = workspace_path(workspace, hint)
            holding = pinned_file_parent(workspace, str(source))
        else:
            source = base / hint
            if source.resolve() != source:
                raise AssetError("asset_path_denied", "unexpected workspace link")
            root = Path(data).resolve()
            holding = analysis_files._pinned_directory(root, source.parent.relative_to(root).parts)
        with holding as (folder, parent, verify):
            if folder != source.parent:
                raise AssetError("asset_path_denied", "Unexpected source folder")
            verify()
            _check_host_links(data, analysis_files._lstat(source, parent), digest)
            yield source, parent
            verify()
            _check_host_links(data, analysis_files._lstat(source, parent), digest)
    except (AnalysisError, ValueError) as exc:
        raise AssetError("asset_path_denied", "Choose a file visible to this account") from exc


def _pin_selected(data, base, workspace, entries):
    """Pin selected parents again at publication, excluding downloads staged by OperonSI."""
    selected = {Path(row["path"]): row["sha256"] for row in entries}
    if workspace is None or not selected:
        return None

    @contextmanager
    def pin(path):
        if path not in selected:
            yield None
            return
        hint = path.relative_to(base).as_posix() if path.is_relative_to(base) else str(path)
        with _selected_source(data, base, hint, workspace, selected[path]) as (source, parent):
            if source != path:
                raise AssetError("asset_path_denied", "Selected source changed")
            yield parent

    return pin


def link_plan(*args, **kwargs):
    raise AssetError("permission_denied", "Workspace resource links are disabled")


link = link_plan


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
        if frozen or library is not None:
            from .library_files import validate_sources

            validate_sources(item, entry, frozen=frozen)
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


def validate_path(path, *, allow_absolute=False):
    try:
        if not isinstance(path, str) or not path:
            raise ValueError
        if not allow_absolute and path.startswith(("~/", "@root/")):
            raise ValueError
        if allow_absolute and Path(path).is_absolute():
            from ..analysis import AnalysisError
            from ..analysis_files import _binding_path

            if any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in path):
                raise ValueError
            try:
                _binding_path(path)
            except AnalysisError as error:
                raise ValueError from error
            return
        for part in path.split("/"):
            _filename(part, "local file")
    except ValueError as error:
        raise AssetError("asset_path_denied", "Choose a valid local filename") from error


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
            library_files.validate_sources(item, entry, frozen=source["type"] == "capsule",
                                           allow_absolute=True)
            continue
        sources = entry.get("sources")
        if not isinstance(sources, list) or len(sources) != 1:
            raise AssetError("asset_plan_invalid", "Select a single local file per artifact")
        path = sources[0].get("path")
        if not isinstance(path, str) or entry != _entry(item, path):
            raise AssetError("asset_plan_invalid", "Only the local source path can change")
        validate_path(path, allow_absolute=True)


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
    """Only selected local link paths may differ from the verified original."""
    from .library_files import source_choices

    if (any(document.get(key) != original.get(key) for key in ("capsule_id", "source", "operators", "bytes_total"))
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
        raise AssetError("permission_denied", "Cannot verify the original capsule or asset request") from exc
    check_capsule_copy(document, original)


def deploy_selection(data, account, document, *, dry_run, max_bytes, budget_bytes, approved=False,
                     fetched_dir=None, accounts=None, install_root=None, authorize=None):
    """Only publish verified temporary downloads from a current root-issued selection."""
    from tempfile import TemporaryDirectory
    from . import library_files, managed
    from .inspection import reference

    if (accounts is None or install_root is None or Path(data).resolve() != accounts.data_root.resolve()
            or fetched_dir is not None or not (dry_run or approved)):
        raise AssetError("permission_denied", "Confirm a root-managed plan")
    if any(limit is not None and (type(limit) is not int or limit < 0) for limit in (max_bytes, budget_bytes)):
        raise AssetError("invalid_argument", "File limits must be non-negative byte counts")

    def recheck():
        if authorize:
            authorize()
        if managed.resolve(install_root, accounts, account, **reference(document))[1] != document:
            raise AssetError("asset_plan_changed", "Reload the current shared selection")

    recheck()
    remote, skipped = [], []
    for item, entry in _planned_files(document):
        selector = item["selector"]
        try:
            size = blob_store.supply(data, selector, None)
        except blob_store.BlobStoreError as exc:
            if exc.code != "asset_not_found":
                raise AssetError(exc.code, exc.message) from exc
            remote.append((item, entry))
        else:
            skipped.append({"id": item["id"], "mode": "existing", "sha256": selector["sha256"], "size": size})
    transfers = {entry["sha256"] for _, entry in remote}
    directory = TemporaryDirectory(prefix=".acquire-", dir=data) if transfers and not dry_run else nullcontext()
    result = {"plan_id": document["plan_id"], "network_downloads": len(transfers),
              "mode": "download", "dry_run": dry_run, "installed": [], "skipped": skipped}
    try:
        with directory as folder:
            downloaded = library_files.stage_downloads(remote, Path(folder) if folder else None, {}, max_bytes, budget_bytes)
            result["entries"] = [{"id": row["requirement_id"], "size": row["size"], "sha256": row["sha256"]}
                                 for row in downloaded]
            if not dry_run and downloaded:
                recheck()
                added = blob_store.link_assets(data, downloaded)
                for row in downloaded:
                    digest = row["sha256"]
                    fresh = digest in added
                    added.discard(digest)
                    result["installed" if fresh else "skipped"].append({
                        "id": row["requirement_id"], "mode": "download" if fresh else "existing",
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

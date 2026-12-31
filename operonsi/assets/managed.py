"""Root-local issuance and deployment for docs/protocol/asset-plan.md."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re
import os
import json

from ..analysis import AnalysisError, Workspace, _available, _catalog
from ..analysis_files import _pinned_directory, _publish_csv
from ..authorization import is_admin
from ..capsules import validation
from ..file_browse import maintenance_root, provision
from ..root_state import runtime_fingerprint
from . import local_files, official, plan
from .errors import AssetError
from .inspection import _read, reference, saved_match, saved_records
from .saved import PlanAccess, local_identity


def _require(account):
    if not account or not is_admin(account) or account.get("status") != "active" or account.get("locked"):
        raise AssetError("permission_denied", "An active administrator is required")


def _current(accounts, account):
    _require(account)
    rows = accounts.list(only=account["username"])
    if len(rows) != 1 or rows[0]["created_at"] != account["created_at"]:
        raise AssetError("permission_denied", "Administrator identity changed")
    _require(rows[0])
    return rows[0]


def _selection(data, library, version, names, creator):
    """Acquire locations only from the serving root's pinned catalogue."""
    if (not all(isinstance(v, str) and v for v in (library, version)) or not isinstance(names, list)
            or not names or any(not isinstance(k, str) or not k for k in names) or len(set(names)) != len(names)):
        raise AssetError("invalid_argument", "Select installed operators by exact library and version")
    requested = {(library, version, name) for name in names}
    try:
        catalog, _, conflicts = _available(data, _catalog(), requested=requested, building=True)
        if requested & conflicts or not requested <= catalog.keys():
            raise AssetError("operator_not_found", "Missing or ambiguous installed operators")
        selected = {key: catalog[key] for key in sorted(requested)}
        definitions = {}
        for key, pair in selected.items():
            validation.check_files(key, pair, catalog.companions.get(key, {}), definitions=definitions)
    except (ValueError, AnalysisError) as error:
        raise AssetError("operator_not_found", "Incomplete installed operator material") from error
    sources = {}
    for item in local_files.requirements(selected)["requirements"]:
        selector = item["selector"]
        size = selector.get("max_bytes")
        if not size or size != selector.get("min_bytes"):
            raise AssetError("asset_source_missing", "This root has no approved exact size for an asset")
        try:
            locations = official.sources(selector["sha256"], size)
        except ValueError as exc:
            raise AssetError("asset_source_missing", "This root has no approved source for an asset") from exc
        sources[item["id"]] = {"size": size, "sources": locations}
    return local_files.selection(selected, creator, library={"name": library, "version": version}, sources=sources)


def _issuance(data, identifier, *, create=False):
    if not isinstance(identifier, str) or not re.fullmatch("[0-9a-f]{64}", identifier):
        raise AssetError("asset_plan_invalid", "Invalid asset plan identity")
    return _pinned_directory(Path(data), ("accounts", "asset-issuance"), create=create)


def check_record(data, path, document, raw):
    """The issuance record is outside all exposed folders. It contains no plan or sources."""
    key = document["plan_id"]
    if (path.name != key + ".json" or document["source"].get("type") != "library"
            or document["source"].get("packaged") is not True or document.get("capsule_id")
            or document.get("asset_request_id") or document.get("content_sha256", key) != key):
        raise ValueError("Unmanaged asset plan")
    with _issuance(data, key) as (folder, fd, _):
        if _read(folder / key, fd) != sha256(raw).hexdigest().encode("ascii"):
            raise ValueError("Unrecognized publication")


def summary(path, document):
    source = document["source"]
    return {**reference(document), "path": "@root/asset-plans/" + path.name,
            "library": source["library_id"], "version": source["library_version"],
            "operators": sorted(ref["operator_id"] for ref in source["implementations"].values()),
            "entries": [{k: row[k] for k in ("id", "size", "sha256", "platform")} for row in document["entries"]],
            "bytes_total": document["bytes_total"], "created_at": document["created_at"],
            "owner": document["created_by"]["username"]}


def generate(root, accounts, account, library, version, operators, *, authorize=None):
    active = _current(accounts, account)
    data = accounts.data_root.resolve()
    ws = Workspace(data, active, root=root)
    provision(ws, shared=True)
    access = PlanAccess(accounts, active, local_identity(root, data), root=root)
    document = _selection(data, library, version, operators, access.creator())
    identifier = document["plan_id"]
    filename = identifier + ".json"
    with plan._exclusive(data):
        if authorize:
            authorize()
        _current(accounts, active)
        target = maintenance_root(ws) / "asset-plans" / filename
        if existing := saved_match(data, identifier):
            return summary(*existing)
        with _pinned_directory(data, target.parent.relative_to(data).parts) as (folder, fd, verify):
            with _issuance(data, identifier, create=True) as (internal, private, check):
                if os.path.lexists(target):
                    raise AssetError("asset_plan_exists", "Conflicting publication")
                raw = json.dumps(document, sort_keys=True, ensure_ascii=False, indent=2).encode() + b"\n"
                pin = sha256(raw).hexdigest().encode("ascii")
                # A valid reader requires both files. The plan is published last.
                if os.path.lexists(internal / identifier):
                    check()
                    (internal / identifier).unlink()
                _publish_csv(internal, private, check, identifier, pin)
                _publish_csv(folder, fd, verify, filename, raw)
    accounts.record_audit("asset.generate", account=active["username"], details={"plan_id": identifier})
    return summary(target, document)


def inventory(root, accounts, account):
    _current(accounts, account)
    records, incomplete = saved_records(accounts.data_root)
    identity = runtime_fingerprint(root, accounts.data_root)
    return {"plans": [summary(path, doc) for path, doc in records.values()
                      if identity and doc["created_by"]["root_id"] == identity], "plans_incomplete": incomplete}


def verify_source(data, document):
    source = document["source"]
    operators = [v["operator_id"] for v in source["implementations"].values()]
    expected = _selection(data, source["library_id"], source["library_version"], operators, document["created_by"])
    if any(document.get(k) != expected.get(k) for k in ("source", "entries", "operators", "plan_id")):
        raise AssetError("asset_plan_changed", "Installed requirements or approved sources have changed")


def resolve(root, accounts, account, plan_id, content_sha256, *, material=None):
    _current(accounts, account)
    data = accounts.data_root
    record = saved_match(data, plan_id)
    if not record:
        raise AssetError("asset_plan_not_found", "Select a plan issued by this root")
    path, doc = record
    if (material is not None and material not in ("@root/asset-plans/" + path.name, str(path))
            or doc["created_by"]["root_id"] != runtime_fingerprint(root, data)
            or reference(doc)["content_sha256"] != content_sha256):
        raise AssetError("asset_plan_changed", "Review the selected root-managed plan again")
    verify_source(data, doc)
    return path, doc


def deploy(root, accounts, account, plan_id, content_sha256, *, confirm=False, authorize=None,
           material=None, max_bytes=None, budget_bytes=None):
    if type(confirm) is not bool:
        raise AssetError("invalid_argument", "Expected an explicit confirmation")
    path, doc = resolve(root, accounts, account, plan_id, content_sha256, material=material)

    def recheck():
        if authorize:
            authorize()
        if resolve(root, accounts, account, plan_id, content_sha256, material=material) != (path, doc):
            raise AssetError("asset_plan_changed", "The selected plan changed during deployment")

    result = local_files.deploy_selection(accounts.data_root, _current(accounts, account), doc,
                                         dry_run=not confirm, max_bytes=max_bytes, budget_bytes=budget_bytes,
                                         approved=confirm, accounts=accounts, install_root=root, authorize=recheck)
    if confirm:
        accounts.record_audit("asset.deploy", account=account["username"], details=reference(doc))
    return {**result, **reference(doc), "plan_path": "@root/asset-plans/" + path.name,
            "store_kind": "root_files", "mode": "download"}

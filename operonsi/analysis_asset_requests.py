"""Read requested originals and save private local copies per docs/protocol/asset-plan.md."""

from __future__ import annotations

import json
import stat

from .accounts import AccountsError
from .analysis import AnalysisError, Workspace, _REVISION, _RUN, _create, _digest, _encode, _id, _local_paths, _read
from .analysis_delegation import read_asset_request
from .assets import AssetError, inspection, library_files, local_files, plan, saved
from .authorization import is_admin
from .root_state import runtime_fingerprint


def _directory(path):
    _local_paths(path)
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise AnalysisError("integrity_error", "Unexpected entry in incoming run storage")


def _locations(data, root_id, issues):
    def entries(folder):
        try:
            _directory(folder)
            return sorted(folder.iterdir())
        except FileNotFoundError:
            return ()
        except (AnalysisError, OSError):
            issues.append(True)
            return ()

    for base in entries(data / "incoming"):
        if not _REVISION.fullmatch(base.name):
            issues.append(True)
            continue
        try:
            _directory(base)
        except (AnalysisError, OSError):
            issues.append(True)
            continue
        for job in entries(base / "jobs"):
            if not _RUN.fullmatch(job.name):
                issues.append(True)
                continue
            identifier = _digest([root_id, base.name, job.name])
            yield identifier, base.name, job.name, job


_INBOX = "asset-requests"


def _local_details(record, root_id, identifier):
    creator = record.get("creator") if isinstance(record, dict) else None
    if (not isinstance(creator, dict) or set(record) != {"creator", "body", "capsule_id"}
            or set(creator) != {"root_id", "username", "account_created_at"}
            or not all(isinstance(value, str) and value for value in creator.values())
            or creator["root_id"] != root_id or _digest(record) != identifier):
        raise AnalysisError("integrity_error", "Cannot verify this local asset request")
    body = record["body"]
    if not isinstance(body, dict) or set(body) != {"schema", "source", "entries", "operators", "bytes_total"}:
        raise AnalysisError("integrity_error", "Unexpected asset request contents")
    capsule = record["capsule_id"]
    plan.finalize_plan({**body, "created_by": creator, "asset_request_id": identifier,
                        **({"capsule_id": capsule} if capsule is not None else {})})
    if not body["entries"] or any(src["kind"] != "https" or "?" in src["url"] or "#" in src["url"]
                                  for entry in body["entries"] for src in entry["sources"]):
        raise AnalysisError("asset_plan_invalid", "Use a plan with public download sources")
    row = {"request_id": identifier, "account": record["creator"]["username"],
           "source": body["source"]["type"], "asset_plan_sha256": _digest(body)}
    if capsule is not None:
        row["capsule_id"] = capsule
    else:
        row.update(library_id=body["source"]["library_id"], library_version=body["source"]["library_version"])
    return {"request": row, "frozen_asset_plan": {"content": _encode(body).decode(), "sha256": row["asset_plan_sha256"]}}


def _public_body(document):
    body = {key: document[key] for key in ("schema", "source", "operators", "entries", "bytes_total")}
    body["entries"] = [{**entry, "sources": [s for s in entry["sources"] if s["kind"] == "https"]}
                       for entry in body["entries"]]
    return body


def submitted_requests(data, access, plans):
    """Look up only the signed-in creator's exact public plans, without listing the inbox."""
    sent = {}
    for item in plans:
        if not access.active or not item.get("created_by") or "asset_request_id" in item:
            continue
        try:
            creator = access.creator()
            if item["created_by"] != creator or "files" not in item["source"]:
                continue
            record = {"creator": creator, "capsule_id": item.get("capsule_id"), "body": _public_body(item)}
            identifier = _digest(record)
            marker = data / _INBOX / (identifier + ".json")
            _local_paths(marker.parent, marker)
            if _read(marker) == record:
                _local_details(record, access.root_id, identifier)
                sent[item["plan_id"]] = identifier
        except (AnalysisError, AssetError, OSError, KeyError, TypeError, ValueError):
            continue
    return sent


def submit(data, authorize, *, plan_id, content_sha256):
    """Publish only acquisition instructions, never a pointer into a personal workspace."""
    reference = {"plan_id": _id(_REVISION, plan_id), "content_sha256": _id(_REVISION, content_sha256)}
    access = authorize()
    try:
        creator = access.creator()
        document = inspection._selection(data, reference, access)
        if (not access.active or document.get("created_by") != creator or "asset_request_id" in document
                or "files" not in document["source"]):
            raise AnalysisError("permission_denied", "Select your own saved library or capsule plan")
        capsule = document.get("capsule_id")
        if capsule:
            workspace = Workspace(data, {"username": access.username, "created_at": access.created_at,
                                         "role": access.role}, root=access.root)
            original, _ = workspace.capsule_asset_plan(creator, capsule)
            local_files.check_capsule_copy(document, original)
        else:
            original = library_files.check_provenance(data, document)
        body = _public_body(original)
        record = {"creator": creator, "capsule_id": capsule, "body": body}
        identifier = _digest(record)
        result = _local_details(record, access.root_id, identifier)
        marker = data / _INBOX / (identifier + ".json")
        with plan._exclusive(data):
            current = authorize()
            if not current.active or current.creator() != creator or current.role != access.role:
                raise AnalysisError("permission_denied", "Account changed during submission")
            if inspection._selection(data, reference, current) != document:
                raise AnalysisError("asset_plan_changed", "Review the saved plan again")
            _local_paths(marker.parent, marker)
            if not _create(marker, record) and _read(marker) != record:
                raise AnalysisError("integrity_error", "Cannot verify this asset request")
        return {**reference, **result["request"], "submitted": True}
    except (AssetError, AccountsError) as exc:
        raise AnalysisError(exc.code, "Cannot verify the source of this saved plan") from exc


def _posted(data, root_id, selected, issues):
    folder = data / _INBOX
    try:
        _directory(folder)
        paths = [folder / (selected + ".json")] if selected else sorted(folder.glob("*.json"))
    except FileNotFoundError:
        return
    except (AnalysisError, OSError):
        issues.append(True)
        return
    for path in paths:
        try:
            _local_paths(folder, path)
            yield _local_details(_read(path), root_id, _id(_REVISION, path.stem))
        except (AnalysisError, AssetError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            if selected is not None:
                if isinstance(exc, AnalysisError) and exc.code == "not_found":
                    return
                raise AnalysisError("integrity_error", "Cannot verify this asset request") from exc
            issues.append(True)


def _requests(root, accounts, root_id, admin, selected):
    """Discover only explicitly posted markers. Never claim or recover jobs while listing."""
    if selected is not None:
        _id(_REVISION, selected)
    issues, rows = [], []
    for detail in _posted(accounts.data_root, root_id, selected, issues):
        if selected is not None:
            return detail
        rows.append(detail["request"])
    for identifier, binding, run, job in _locations(accounts.data_root, root_id, issues):
        if selected is not None and identifier != selected:
            continue
        try:
            _directory(job)
            try:
                (job / "asset-request.json").lstat()
            except FileNotFoundError:
                continue
            details = read_asset_request(accounts, root_id, binding, run, admin=admin, root=root)
        except (AnalysisError, OSError) as exc:
            if isinstance(exc, AnalysisError) and exc.code == "permission_denied":
                raise
            if selected is not None:
                raise AnalysisError("integrity_error", "Cannot verify this asset request") from exc
            issues.append(True)
            continue
        original = details["frozen_asset_plan"]
        row = {key: details[key] for key in ("account", "run_id", "capsule_id")}
        row.update(request_id=identifier, asset_plan_sha256=original["sha256"])
        if selected is not None:
            return {"request": row, "frozen_asset_plan": original}
        rows.append(row)
    if selected is not None:
        raise AnalysisError("not_found", "No such asset request on this root")
    return {"requests": rows, "incomplete": bool(issues)}


def _copy(details, creator):
    row = details["request"]
    body = json.loads(details["frozen_asset_plan"]["content"])
    if "capsule_id" in row:
        body["capsule_id"] = row["capsule_id"]
    return plan.finalize_plan({**body,
                               "created_by": creator, "asset_request_id": row["request_id"]})


def original_copy(root, accounts, root_id, admin, document):
    """Reopen the original local or delegated request outside the admin workspace."""
    identifier = _id(_REVISION, document["asset_request_id"])
    details = _requests(root, accounts, root_id, admin, identifier)
    original = _copy(details, saved.PlanAccess(accounts, admin, root_id).creator())
    if document["plan_id"] != original["plan_id"]:
        raise AssetError("asset_plan_changed", "Saved copy belongs to a different request")
    return original


def manage(root, accounts, authorize, *, save, asset_request=None, asset_plan_sha256=None):
    admin = authorize()
    if not is_admin(admin) or admin.get("locked") or admin.get("status") != "active":
        raise AnalysisError("permission_denied", "An active local administrator is required")
    data = accounts.data_root
    root_id = runtime_fingerprint(root, data)

    def recheck():
        if authorize() != admin or runtime_fingerprint(root, data) != root_id:
            raise AnalysisError("permission_denied", "Administrator or root changed")

    if save:
        _id(_REVISION, asset_request)
        _id(_REVISION, asset_plan_sha256)
    try:
        result = _requests(root, accounts, root_id, admin, asset_request)
        if save:
            row = result["request"]
            if row["asset_plan_sha256"] != asset_plan_sha256:
                raise AnalysisError("asset_plan_changed", "Review the requested plan again")
            creator = saved.PlanAccess(accounts, admin, root_id).creator()
            doc = _copy(result, creator)
            recheck()
            origin = ({"kind": "capsule", "name": row["capsule_id"]} if "capsule_id" in row else
                      {"kind": "library", "name": row["library_id"], "library_version": row["library_version"]})
            location = plan.publish_plan(data, doc, publisher=admin["username"], origin=origin)
            match = inspection.saved_match(data, doc["plan_id"])
            if (not match or match[0] != location or match[1].get("created_by") != creator
                    or match[1].get("asset_request_id") != asset_request):
                raise AnalysisError("asset_plan_changed", "Saved selection changed during extraction")
            result = {"request": row, "plan": match[1], "plan_id": doc["plan_id"],
                      "local_edits": local_files.check_capsule_copy(match[1], doc)}
        recheck()
        return result
    except AccountsError as exc:
        raise AnalysisError("permission_denied", "Cannot verify administrator access") from exc
    except AssetError as exc:
        raise AnalysisError(exc.code, "Cannot save this asset request") from exc

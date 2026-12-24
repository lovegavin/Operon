"""Read requested originals and save private local copies per docs/protocol/asset-plan.md."""

from __future__ import annotations

import json
import stat

from .accounts import AccountsError
from .analysis import AnalysisError, _REVISION, _RUN, _digest, _id, _local_paths
from .analysis_delegation import read_asset_request
from .assets import AssetError, inspection, local_files, plan, saved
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


def _requests(root, accounts, root_id, admin, selected):
    """Discover only explicitly posted markers. Never claim or recover jobs while listing."""
    if selected is not None:
        _id(_REVISION, selected)
    issues, rows = [], []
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
    return plan.finalize_plan({**body, "capsule_id": row["capsule_id"],
                               "created_by": creator, "asset_request_id": row["request_id"]})


def original_copy(root, accounts, root_id, admin, document):
    """Reopen the original through its verified incoming run, outside the admin workspace."""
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
            location = plan.publish_plan(data, doc, publisher=admin["username"],
                                         origin={"kind": "capsule", "name": row["capsule_id"]})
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

"""Persist account-owned selections under docs/protocol/asset-plan.md."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from . import plan, resolver
from .canonical import canonical_bytes
from .errors import AssetError
from .manifest import check_artifact_fields


def visible_to(document, username, role, root_id=None, *, created_at=None, reused=False):
    if role in ("owner", "admin"):
        return True
    owner = document.get("created_by") if isinstance(document, dict) else None
    if isinstance(owner, str):
        owner = {"username": owner}
    if not isinstance(owner, dict) or not username or (owner.get("username") or owner.get("account")) != username:
        return False
    if root_id is not None and owner.get("root_id") not in (None, "", root_id):
        return False
    if "account_created_at" in owner:
        return bool(created_at) and created_at == owner["account_created_at"]
    return not reused


def local_identity(root, data):
    from .. import tree_registry

    with plan._exclusive(data):
        return tree_registry.root_fingerprint(root)


class PlanAccess:
    def __init__(self, accounts, account, root_id):
        self.username = account["username"]
        self.role = account["role"]
        self.created_at = account.get("created_at")
        self.root_id = root_id
        self.reused = self.role not in ("owner", "admin") and accounts.name_reused(self.username)

    def allows(self, document):
        return visible_to(document, self.username, self.role, root_id=self.root_id,
                          created_at=self.created_at, reused=self.reused)

    def creator(self):
        if not self.created_at or not self.root_id:
            raise AssetError("permission_denied", "Missing local account or root identity")
        return {"username": self.username, "root_id": self.root_id, "account_created_at": self.created_at}


def _write(path, document, *, create):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".asset-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(document, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        mode = stat.S_IREAD if create else stat.S_IMODE(path.stat().st_mode)
        os.chmod(temporary, mode)
        if create and path.exists():
            raise AssetError("asset_plan_exists", "This plan is already saved")
        unlock = not create and os.name == "nt"
        if unlock:
            path.chmod(stat.S_IREAD | stat.S_IWRITE)
        try:
            os.replace(temporary, path)
        finally:
            if unlock and path.exists():
                path.chmod(mode)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.chmod(temporary, stat.S_IREAD | stat.S_IWRITE)
            os.unlink(temporary)


def persist_resolved(data, document):
    checked = resolver.validate_resolved(document)
    path = Path(data) / plan.PLAN_DIR / (checked["plan_id"] + ".json")
    with plan._exclusive(data):
        if path.exists():
            current = plan.load_any_plan(path)
            if any(current.get(key) != checked.get(key)
                   for key in ("created_by", "capsule_id", "plan_id", "content_sha256", "entries", "unresolved")):
                raise AssetError("asset_plan_exists", "A different selection already uses this plan id")
            return path
        _write(path, checked, create=True)
    return path


def bind_resolved(document, creator):
    # Different accounts can have exactly the same unresolved requirements.
    identity = {"created_by": creator, "digest": document["content_sha256"],
                "capsule_id": document.get("capsule_id")}
    identifier = "asp1_" + hashlib.sha256(canonical_bytes(identity)).hexdigest()[:32]
    return resolver.validate_resolved({**document, "created_by": creator, "plan_id": identifier})


def _matches(data, identifier):
    for path in plan._plan_files(data):
        try:
            document = plan.load_any_plan(path)
        except (AssetError, FileNotFoundError, UnicodeError):
            continue
        if document["plan_id"] == identifier:
            yield path, document


def save_plan(data, document, access, *, upload=False, allow_new=False):
    data = Path(data)
    identifier = document.get("plan_id")
    if not isinstance(identifier, str) or not identifier:
        raise AssetError("asset_plan_invalid", "A plan must carry its plan_id")
    target, existing = next(_matches(data, identifier), (None, None))
    if existing is None:
        if upload or allow_new:
            return import_plan(data, document, access)
        raise AssetError("asset_plan_not_found", "No saved asset plan with that id")
    if not access.allows(existing):
        raise AssetError("permission_denied", "You may only edit your own asset plans")
    if upload:
        validate_upload(document)
    elif document.get("content_sha256") != existing.get("content_sha256"):
        raise AssetError("asset_plan_changed", "Reload the plan before saving")
    return edit_plan(data, target, document, existing)


def delete_plan(data, identifier, access):
    from .install import forget_readiness

    with plan._exclusive(data):
        matches = list(_matches(data, identifier))
        if any(not access.allows(doc) for _, doc in matches):
            raise AssetError("permission_denied", "You may only delete your own asset plans")
        for path, _ in matches:
            if os.name == "nt":
                mode = stat.S_IMODE(path.stat().st_mode)
                path.chmod(mode | stat.S_IWRITE)
            try:
                path.unlink()
            finally:
                if os.name == "nt" and path.exists():
                    path.chmod(mode)
        if matches:
            forget_readiness(data, identifier)
    return len(matches)


def validate_upload(document):
    if resolver.is_resolver_plan(document):
        resolver.validate_resolved(document)
    else:
        plan.validate_plan(document)


def import_plan(data, document, access):
    """Import as a new local plan, never an implicit edit of another selection."""
    data = Path(data)
    resolved = resolver.is_resolver_plan(document)
    validate_upload(document)
    candidate = dict(document)
    for key in ("created_at", "plan_id", "origin", "content_sha256"):
        candidate.pop(key, None)
    candidate["created_by"] = access.creator()
    checked = plan.finalize_plan(candidate, data_root=data, actor=access.username)
    if resolved:
        checked = bind_resolved(checked, candidate["created_by"])
    directory = plan.PLAN_DIR if resolved else plan.ASSET_PLAN_DIR
    target = data / directory / (checked["plan_id"] + ".json")
    with plan._exclusive(data):
        if any(_matches(data, checked["plan_id"])):
            raise AssetError("asset_plan_exists", "This plan is already saved")
        _write(target, checked, create=True)
    return checked


def edit_plan(data, target, document, existing):
    from .install import forget_readiness

    check_artifact_fields(document)
    candidate = dict(document)
    for key in ("created_by", "capsule_id", "origin", "created_at"):
        if key in existing:
            candidate[key] = existing[key]
        else:
            candidate.pop(key, None)
    checked = plan.finalize_plan_edit(candidate, existing, data_root=data)
    if "origin" in existing:
        checked["origin"] = existing["origin"]
    with plan._exclusive(data):
        if not target.is_file() or plan.load_any_plan(target) != existing:
            raise AssetError("asset_plan_changed", "Reload the plan before saving")
        _write(target, checked, create=False)
        forget_readiness(data, checked["plan_id"])
    return checked

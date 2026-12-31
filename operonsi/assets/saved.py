"""Persist account-owned selections under docs/protocol/asset-plan.md."""

from __future__ import annotations

import os
import stat

from . import plan
from .errors import AssetError


def visible_to(document, username, role, root_id=None, *, created_at=None, reused=False):
    creator = document.get("created_by") if isinstance(document, dict) else None
    return bool(role == "admin" and username and root_id and created_at and isinstance(creator, dict)
                and creator.get("root_id") == root_id and document.get("source", {}).get("type") == "library"
                and document.get("source", {}).get("packaged") is True)


def local_identity(root, data):
    from .. import tree_registry

    with plan._exclusive(data):
        return tree_registry.root_fingerprint(root)


class PlanAccess:
    def __init__(self, accounts, account, root_id, *, root=None):
        self.accounts = accounts
        self.root = root
        self.username = account["username"]
        self.role = account["role"]
        self.active = account.get("status") == "active" and not account.get("locked")
        self.created_at = account.get("created_at")
        self.root_id = root_id
        self.reused = accounts.name_reused(self.username)

    def allows(self, document):
        if not self.active:
            return False
        current = self.accounts.list(only=self.username)
        if (len(current) != 1 or current[0]["created_at"] != self.created_at
                or current[0]['role'] != "admin" or current[0]["status"] != "active"
                or current[0].get("locked")):
            return False
        return visible_to(document, self.username, self.role, root_id=self.root_id,
                          created_at=self.created_at, reused=self.reused)

    def creator(self):
        if not self.created_at or not self.root_id:
            raise AssetError("permission_denied", "Missing local account or root identity")
        return {"username": self.username, "root_id": self.root_id, "account_created_at": self.created_at}


def _disabled(*args, **kwargs):
    raise AssetError("permission_denied", "Only this root can generate read-only asset plans")


save_plan = validate_upload = edit_plan = import_plan = _disabled


def _remove(data, path, identifier):
    from .install import forget_readiness

    if os.name == "nt":
        mode = stat.S_IMODE(path.stat().st_mode)
        path.chmod(mode | stat.S_IWRITE)
    try:
        path.unlink()
    finally:
        if os.name == "nt" and path.exists():
            path.chmod(mode)
    forget_readiness(data, identifier)


def delete_plan(data, identifier, access):
    from .inspection import saved_match

    with plan._exclusive(data):
        record = saved_match(data, identifier)
        if not record:
            return 0
        path, document = record
        if not access.allows(document):
            raise AssetError("permission_denied", "Only a current administrator may delete a managed plan")
        plan.require_current_plan(document)
        _remove(data, path, identifier)
    return 1

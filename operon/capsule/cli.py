"""Historical capsule metadata only. Current computation follows docs/protocol/capsule.md."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import stat

from .errors import CapsuleError
from .identity import load_identity
from .service import CAPSULE_ID_PATTERN


def _store(args) -> Path:
    if getattr(args, "store", None):
        return Path(args.store).expanduser()
    from ..client import data_directory

    return Path(data_directory(getattr(args, "profile_dir", None), getattr(args, "workspace", None),
                               getattr(args, "data_dir", None))) / "capsules"


def _plain(path, *, file=False):
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1) if file else stat.S_ISDIR(info.st_mode)


def _unavailable():
    return CapsuleError("capsule_not_found", "Historical capsule information unavailable")


def _summary(store, capsule):
    if not isinstance(capsule, str) or not CAPSULE_ID_PATTERN.fullmatch(capsule):
        raise CapsuleError("capsule_id_invalid", "Expected a stored historical capsule ID")
    directory = store / capsule
    identity = directory / "identity.json"
    if not _plain(directory) or not _plain(identity, file=True):
        raise _unavailable()
    record = load_identity(identity)
    if record["capsule_id"] != capsule:
        raise _unavailable()
    return {key: record[key] for key in ("capsule_id", "plan_sha256", "size", "trust")}


def history(store, action, capsule=None):
    """Never open an archive, import a file or initialize a store on a history read."""
    try:
        if action == "list" and not store.exists():
            return []
        if not _plain(store):
            raise _unavailable()
        if action == "list":
            rows = []
            for entry in sorted(store.iterdir()):
                if CAPSULE_ID_PATTERN.fullmatch(entry.name):
                    try:
                        rows.append(_summary(store, entry.name))
                    except (CapsuleError, OSError, ValueError, TypeError, RecursionError):
                        continue
            return rows
        identity = _summary(store, capsule)
        if action in ("show", "identity", "open"):
            return {"capsule_id": capsule, "plan_sha256": identity["plan_sha256"],
                    "identity": identity, "runnable": False}
        if action not in ("asset-plan", "library"):
            raise _unavailable()
        plan = store / capsule / "plan"
        path = plan / ("asset-plan.json" if action == "asset-plan" else "manifest.json")
        if not _plain(plan) or not _plain(path, file=True):
            raise _unavailable()
        data = path.read_bytes()
        payload = json.loads(data)
        if not isinstance(payload, dict):
            raise _unavailable()
        if action == "asset-plan":
            return {"capsule_id": capsule, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        operators = {step["operator"] for step in payload["steps"]}
        if not all(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name)
                   for name in operators):
            raise _unavailable()
        return sorted(operators)
    except CapsuleError as exc:
        if exc.code == "capsule_id_invalid":
            raise
        raise _unavailable() from None
    except (KeyError, OSError, ValueError, TypeError, RecursionError):
        raise _unavailable() from None


_READS = ("list", "show", "open", "asset-plan")


def execute_capsule(args):
    action = getattr(args, "capsule_action", None)
    if action not in _READS:
        raise SystemExit("Historical capsules are read-only")
    return history(_store(args), action, getattr(args, "capsule_id", None))


def capsule_parser(subparsers):
    capsule = subparsers.add_parser("capsule", help="Read stored historical capsule metadata")
    commands = capsule.add_subparsers(dest="capsule_action", required=True)
    for action in _READS:
        parser = commands.add_parser(action)
        if action != "list":
            parser.add_argument("capsule_id")
        parser.add_argument("--store", help="Existing historical capsule store")
    return capsule

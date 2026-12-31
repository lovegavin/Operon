"""Local installation lifecycle under docs/protocol/identity.md. No URL operations."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import time

from . import removal_payload as payload
from .engine.fs import atomic_json, try_file_lease
from .studio_bootstrap import installation

if os.name == "nt":
    from . import removal_windows as scheduler
else:
    from . import removal_linux as scheduler

PLAN = ".operonsi-removal.json"
LOCK = ".operonsi-removal.lock"
NOTICE = 60 * 86400
ANCHORS = (".", "python", "workspace", "workspace/data", "workspace/secrets")
ID = re.compile("[a-f0-9]{32}")


def _now():
    return time.time()


def _unique(items):
    record = dict(items)
    if len(record) != len(items):
        raise ValueError("Ambiguous removal record")
    return record


def _identities(folder):
    identities = {}
    for key in ANCHORS:
        info = payload.checked(folder / key, directory=True)
        if not info.st_ino or info.st_dev != identities.get(".", [info.st_dev])[0]:
            raise ValueError("Invalid local installation volume")
        identities[key] = [info.st_dev, info.st_ino]
    return identities


def _root_digest(folder):
    return hashlib.sha256(payload.read_small(folder / "workspace/data/root_id")).hexdigest()


def _local(folder, scheduled=None):
    if not folder.is_absolute() or not folder.name or folder.resolve(strict=True) != folder:
        raise ValueError("Expected a local, unlinked installation")
    for key in ("OPERONSI_DATA", "OPERONSI_SECRETS"):
        if os.environ.get(key):
            raise ValueError("External workspaces cannot be removed")
    return scheduler.principal(folder, scheduled=scheduled)


def _request_id(plan):
    # Bind the timer's argument to the original deadline, root and installer.
    fields = {key: plan[key] for key in ("nonce", "created", "deadline", "path", "principal",
                                          "root", "payload", "identities")}
    raw = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(raw).hexdigest()[:32]


def _load(folder):
    path = folder / PLAN
    if not os.path.lexists(path):
        return None
    info = payload.checked(path)
    plan = json.loads(payload.read_small(path, 8192), object_pairs_hook=_unique)
    if (not isinstance(plan, dict) or plan.get("path") != str(folder)
            or not isinstance(plan.get("id"), str) or not ID.fullmatch(plan["id"])
            or not isinstance(plan.get("principal"), str) or not plan["principal"]
            or not isinstance(plan.get("nonce"), str) or not ID.fullmatch(plan["nonce"])
            or type(plan.get("created")) is not int or not 0 < plan["created"] < 253402300799 - NOTICE
            or type(plan.get("deadline")) is not int or plan["deadline"] != plan["created"] + NOTICE
            or plan.get("state") not in ("pending", "cancelled", "removing")
            or not isinstance(plan.get("payload"), str) or not re.fullmatch("[a-f0-9]{64}", plan["payload"])
            or not isinstance(plan.get("identities"), dict)
            or plan["identities"] != _identities(folder)
            or any(type(n) is not int for pair in plan["identities"].values() for n in pair)
            or plan.get("root") != _root_digest(folder) or plan["id"] != _request_id(plan)):
        raise ValueError("The request does not match this installation")
    if os.name != "nt" and (str(info.st_uid) != plan["principal"] or info.st_mode & 0o077
                            or info.st_uid != folder.stat().st_uid):
        raise PermissionError("Unverified removal record owner")
    return plan


def public_state(root):
    """Expose the deadline, never the local path, request id or system identity."""
    root = Path(root)
    if root.name != "workspace" or not os.path.lexists(root.parent / PLAN):
        return None
    plan = _load(root.parent)
    if not plan or plan["state"] == "cancelled":
        return None
    return {"deadline": plan["deadline"], "due": plan["state"] == "removing" or _now() >= plan["deadline"]}


def _notice(folder, plan):
    from .removal_notices import broadcast
    try:
        count = broadcast(folder / "workspace", plan, cancelled=plan["state"] == "cancelled")
        return count
    except (ValueError, OSError, RuntimeError, KeyError, TypeError):
        print("Mailbox delivery incomplete. The saved decision is unchanged.", file=sys.stderr)
        return None


def retry_notices(root):
    if root.name != "workspace" or not os.path.lexists(root.parent / PLAN):
        return
    folder = root.parent
    lock = folder / LOCK
    if payload.checked(lock).st_size > 1:
        raise ValueError("Invalid local lock")
    with try_file_lease(lock, create=False) as acquired:
        if acquired:
            plan = _load(folder)
            if plan and (plan["state"] == "cancelled" or plan["state"] == "pending" and _now() < plan["deadline"]):
                _notice(folder, plan)


def _date(plan):
    return datetime.fromtimestamp(plan["deadline"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _confirm(folder, plan):
    print(f"OperonSI  {folder}\nRoot ID  {plan['root'][:12]}\n"
          f"60 天后将永久删除该根、全部账户、工作区、邮件、算子库、资产和运行结果。\n"
          f"All accounts, workspaces, libraries, assets and results will be permanently deleted.\n"
          f"预计时间 / Scheduled for  {_date(plan)}")
    phrase = "DELETE " + plan["nonce"][:8]
    if not sys.stdin.isatty() or input(f"输入 / Type {phrase}  > ").strip() != phrase:
        raise ValueError("Removal not scheduled")


def _schedule(folder, user, previous):
    from .tree_registry import root_id
    if previous and previous["state"] != "cancelled":
        if previous["state"] != "pending":
            raise ValueError("Removal already started")
        scheduler.register(folder, previous)
        _notice(folder, previous)
        return previous
    fingerprint = payload.verify(folder)
    for key in ANCHORS[2:]:
        directory = folder / key
        directory.mkdir(exist_ok=True, mode=0o700)
        payload.checked(directory, directory=True)
    root = folder / "workspace"
    for name in ("root_id", "root_id.lock", "machine_id"):
        if os.path.lexists(root / "data" / name):
            payload.checked(root / "data" / name)
    root_id(root)
    created = math.ceil(_now())
    plan = dict(nonce=secrets.token_hex(16), principal=user, path=str(folder), state="pending",
                created=created, deadline=created + NOTICE, identities=_identities(folder),
                root=_root_digest(folder), payload=fingerprint)
    plan["id"] = _request_id(plan)
    _confirm(folder, plan)
    if (_identities(folder) != plan["identities"] or _root_digest(folder) != plan["root"]
            or _local(folder, user) != user or _load(folder) != previous):
        raise ValueError("Installation changed while awaiting confirmation")
    # The timer alone has no authority. A failed registration never publishes a deadline.
    plan["created"] = math.ceil(_now())
    plan["deadline"] = plan["created"] + NOTICE
    plan["id"] = _request_id(plan)
    scheduler.register(folder, plan)
    try:
        atomic_json(folder / PLAN, plan)
    except BaseException:
        scheduler.unregister(folder, plan)
        raise
    _notice(folder, plan)
    return plan


def _cancel(folder, plan):
    if not plan:
        return None
    if plan["state"] == "removing":
        raise ValueError("Removal has already started")
    if plan["state"] == "pending":
        plan = dict(plan, state="cancelled", cancelled_at=math.ceil(_now()))
        atomic_json(folder / PLAN, plan)
    try:
        scheduler.unregister(folder, plan)
    finally:
        _notice(folder, plan)
    return plan


def _drain(folder):
    from .studio_bootstrap import active, python_for
    selected = active(folder)
    if selected == folder:
        from .removal_drain import drain
        return drain(folder / "workspace")
    import subprocess
    # Run only the verified, currently selected distribution, with no listener.
    code = ("from operonsi.removal_drain import drain; from pathlib import Path; "
            "raise SystemExit(0 if drain(Path.cwd() / 'workspace') else 1)")
    return subprocess.run([str(python_for(selected)), "-I", "-B", "-X", "utf8", "-c", code],
                          cwd=folder, stdin=subprocess.DEVNULL).returncode == 0


def _same_tree(first, second):
    before, left = first
    after, right = second
    if (not os.path.samestat(before, after) or before.st_mode != after.st_mode
            or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns
            or before.st_nlink != after.st_nlink):
        return False
    if left is None or right is None:
        return left is right
    return left.keys() == right.keys() and all(_same_tree(left[k], right[k]) for k in left)


def _check(folder, plan, ident):
    if not plan or plan["id"] != ident or plan["state"] == "cancelled":
        return
    if _now() < plan["deadline"]:
        if plan["state"] == "pending":
            _notice(folder, plan)
        return
    from .removal_cleanup import preflight, remove
    from .host_service import service_lock
    root = folder / "workspace"
    lock = root / "data/service.lock"
    if os.path.lexists(lock):
        payload.checked(lock)
    with service_lock(root) as free:
        if not free:
            return  # The gateway drains at the deadline. The timer will retry.
        trees = preflight(folder, plan)
        if plan["state"] == "pending":
            if not _drain(folder):
                return
            # Draining can change the workspace, never the verified program files.
            refreshed = preflight(folder, plan)
            for key in (*payload.FILES, *payload.TREES):
                path = folder / key
                if not _same_tree(trees[path], refreshed[path]):
                    raise ValueError("Installation changed while draining")
                refreshed[path] = trees[path]
            trees = refreshed
        if (_load(folder) != plan or _local(folder, plan["principal"]) != plan["principal"]
                or _now() < plan["deadline"]):
            raise ValueError("Removal request changed")
        plan = dict(plan, state="removing")
        atomic_json(folder / PLAN, plan)
        if _load(folder) != plan:
            raise ValueError("Removal request changed")
        if os.name != "nt":
            remove(folder, plan, trees)
            return
    # On Windows the open service.lock prevents deletion of its own directory.
    # The durable removing state blocks starts after the service lease is closed.
    remove(folder, plan, trees)


def control(folder, action, ident=None):
    existing = _load(folder)
    user = _local(folder, existing["principal"] if existing else None)
    if action == "status":
        return existing
    if action not in ("check", "schedule", "cancel") or (action == "check" and not ID.fullmatch(ident or "")):
        raise ValueError("Invalid local action")
    if action == "check" and not os.path.lexists(folder / PLAN):
        return None
    lock = folder / LOCK
    if os.path.lexists(lock) and payload.checked(lock).st_size > 1:
        raise ValueError("Invalid local lock")
    with try_file_lease(lock) as acquired:
        if not acquired:
            raise ValueError("Another local removal operation is in progress")
        plan = _load(folder)
        if _local(folder, plan["principal"] if plan else None) != user:
            raise PermissionError("The local installation owner changed")
        if action == "schedule":
            return _schedule(folder, user, plan)
        if action == "cancel":
            return _cancel(folder, plan)
        _check(folder, plan, ident)
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(prog="uninstall", allow_abbrev=False)
    parser.add_argument("action", nargs="?", choices=["schedule", "status", "cancel", "check"])
    parser.add_argument("id", nargs="?")
    args = parser.parse_args(argv)
    if (args.action == "check") != bool(args.id):
        parser.error("check requires one schedule identity")
    try:
        folder = installation()
        if folder is None or folder / "python" != Path(sys.prefix).resolve():
            raise ValueError("Run uninstall.sh or uninstall.cmd from the portable installation")
        for key in ("OPERONSI_DATA", "OPERONSI_ROOT", "OPERONSI_SECRETS"):
            os.environ.pop(key, None)
        action = args.action
        if action is None:
            existing = control(folder, "status")
            print(f"OperonSI  {folder}")
            if existing and existing["state"] != "cancelled":
                print("计划卸载 / Scheduled  " + _date(existing))
            action = input("1 查看 / Status   2 预约卸载 / Schedule   3 取消卸载 / Cancel   Enter 退出 / Exit\n> ").strip()
            if not action:
                return 0
            action = {"1": "status", "2": "schedule", "3": "cancel"}.get(action)
        plan = control(folder, action, args.id)
        if action != "check":
            if plan and plan["state"] != "cancelled":
                print(f"{folder}  {plan['state']}  {_date(plan)}")
            else:
                print("没有待执行的卸载计划 / No scheduled removal")
        return 0
    except (EOFError, OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
        print(f"OperonSI: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())

"""Read-only access to old local pool records. See docs/protocol/asset-plan.md."""

from __future__ import annotations

import hmac
import os
from pathlib import Path
import re
import socket

from .instruction import InstructionService
from .plan_store import PlanError, PlanStore, read_local, strict_object


def admission_root(settings=None) -> Path:
    explicit = getattr(settings, "admission_dir", None) or os.environ.get("OPERONSI_ADMISSION_DIR")
    if explicit:
        return Path(explicit).expanduser().absolute()
    return Path.home() / ".operonsi" / "admission" / socket.gethostname()


def pool_root(settings=None) -> Path:
    return admission_root(settings) / "managed-pool"


def history_root(directory: Path) -> Path:
    # Only the standard managed-pool directory shares its parent's history.
    return directory.parent if directory.name == "managed-pool" else directory


def read_pool_token(settings=None, *, directory=None) -> str:
    directory = pool_root(settings) if directory is None else directory
    try:
        raw = read_local(history_root(directory), directory / "token", 512)
    except PlanError:
        return ""
    if raw is None or not re.fullmatch(r"[a-zA-Z0-9_-]+(?:\r?\n)?", raw):
        return ""
    return raw.rstrip("\r\n")


def check_pool_token(presented: str | None, settings=None, *, directory=None) -> bool:
    if not isinstance(presented, str) or not presented or not presented.isascii():
        return False
    expected = read_pool_token(settings, directory=directory)
    return bool(expected) and hmac.compare_digest(presented, expected)


def read_history(args):
    directory = pool_root()
    token = args.token if args.token is not None else os.environ.get("OPERONSI_POOL_TOKEN")
    if not check_pool_token(token, directory=directory):
        raise PlanError("forbidden", "Pool access denied")
    unsupported = ("address", "principal", "gateway_command", "gateway_idle_seconds",
                   "gateway_host", "gateway_port", "config", "workspace", "file", "run_id",
                   "request_id", "session", "instance", "profile_dir", "data_dir")
    if args.port is not None or any(getattr(args, key, None) is not None for key in unsupported):
        raise ValueError("Pool history queries are local only")
    root = history_root(directory)
    action = args.gateway_action
    if args.action == "plans":
        if any(v is not None for v in (args.op, args.payload, args.payload_file,
                                       args.plan_id, args.plan_sha256, args.gateway)):
            raise ValueError("Unexpected history query options")
        plans = PlanStore(root)
        if action in (None, "list") and args.sha is None:
            return plans.inventory(args.tree, args.scope, include_stale=args.include_stale)
        if action == "get" and args.tree and args.scope and args.sha:
            return plans.get(args.tree, args.scope, args.sha, include_stale=args.include_stale)
        raise ValueError("Expected a history list or a pinned get")
    if (args.action != "instruction" or action not in (None, "issue") or args.include_stale
            or any(v is not None for v in (args.tree, args.scope, args.sha))
            or (args.payload_file is not None and args.payload is not None)):
        raise ValueError("Unexpected local asset query options")
    request = {"op": args.op, "plan_id": args.plan_id}
    if args.gateway is not None:
        request["gateway"] = args.gateway
    if args.plan_sha256 is not None:
        request["plan_sha256"] = args.plan_sha256
    if args.payload_file is not None or args.payload is not None:
        try:
            if args.payload_file is not None:
                path = args.payload_file.expanduser().absolute()
                raw = read_local(path.parent, path, 16384)
            else:
                raw = args.payload
            if raw is None or len(raw.encode("utf-8")) > 16384:
                raise ValueError
            request["payload"] = strict_object(raw)
        except (OSError, ValueError, RecursionError, PlanError):
            raise ValueError("Invalid local asset selector") from None
    return InstructionService(root).query(request)

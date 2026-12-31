"""Purpose-specific Studio imports. No general file-content or remote-target endpoint."""
from __future__ import annotations

import asyncio
import base64
from contextlib import contextmanager
import json
from pathlib import Path

from operonsi.accounts import AccountsError, _distinct_json_object
from operonsi.analysis import AnalysisError, Workspace, _MAX_EXCHANGE_RECORD
from operonsi.capsules import exchange
from operonsi.file_browse import IMPORT_EXTENSIONS, is_address, open_visible_file, checked_material
from operonsi.graphs.exchange import MAX_GRAPH
from operonsi.paths import data_dir
from .errors import ApiError


_COMMANDS = {
    "analysis.import-graph": ("graph", "document"),
    "analysis.inspect-capsule": ("capsule", "plan"),
    "analysis.import-capsule": ("capsule", "plan"),
    "analysis.compare": ("record", "reference"),
}
_LIMITS = {"graph": MAX_GRAPH, "record": _MAX_EXCHANGE_RECORD, "csv": 1024**2, "library": 64 * 1024**2}


@contextmanager
def selection(root, principal, kind, path):
    if not isinstance(kind, str) or kind not in IMPORT_EXTENSIONS:
        raise ApiError("invalid_argument", "Unknown import type")
    if kind == "plan":
        raise ApiError("permission_denied", "Asset plans are managed by this root", status=403)
    if kind in ("studio", "library", "shared_capsule") and not principal.is_operator:
        raise ApiError("permission_denied", "An owner or administrator is required", status=403)
    if (not is_address(path)
            or not path.lower().endswith(IMPORT_EXTENSIONS[kind])
            or kind == "library" and not path.endswith(".whl")):
        raise ApiError("invalid_argument", "Expected a workspace file path ending in " +
                       " or ".join(IMPORT_EXTENSIONS[kind]))
    try:
        ws = Workspace(data_dir(root), principal.account, root=root)
        checked_material(ws, path, kind)
        with open_visible_file(ws, path) as (source, stream, length, check):
            if not length:
                raise ApiError("invalid_argument", "The selected file is empty")
            if kind in _LIMITS and length > _LIMITS[kind]:
                raise ApiError("request_too_large", "Selected file exceeds this format's size limit", status=413)
            yield source, stream, length, check
    except FileNotFoundError:
        raise ApiError("path_not_found", "Cannot find the selected server file", status=404) from None
    except (AnalysisError, AccountsError, OSError, ValueError):
        raise ApiError("permission_denied", "Cannot access the selected server file", status=403) from None


def inspect(root, principal, kind, path):
    import hashlib
    with selection(root, principal, kind, path) as (source, stream, length, check):
        result = {"path": path, "bytes": length}
        if kind in ("library", "studio", "shared_capsule"):
            result["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
            check()
        return result


def _read(root, principal, kind, path):
    with selection(root, principal, kind, path) as (_, stream, length, _check):
        return exchange.read_bytes(stream, expected=length)


def _text(data):
    try:
        return data.decode("utf-8")
    except UnicodeError:
        raise ApiError("invalid_argument", "Expected UTF-8") from None


def execute(root, principal, spec, args, path, ticket, run):
    if spec.id not in _COMMANDS:
        raise ApiError("invalid_argument", "This command does not import server files")
    kind, field = _COMMANDS[spec.id]
    if field in args or "target" in args:
        raise ApiError("invalid_argument", "Choose one file on this Studio host")
    data = _read(root, principal, kind, path)
    if kind == "capsule":
        value = exchange.PREFIX + base64.b64encode(data).decode("ascii")
        del data
    else:
        value = _text(data)
    outcome = run(spec, {**args, field: value}, principal.token, ticket, None)
    if kind == "record" and outcome.get("ok"):
        # Only a verified record accepted by analysis.compare can contribute comparison metadata.
        record = json.loads(value.removeprefix("\ufeff"))["record"]
        outcome["result"]["reference_summary"] = {
            key: record[key] for key in ("run_id", "capsule_id", "revision", "result_sha256")}
    return outcome


async def portable(root, principal, actor, controller, payload):
    from operonsi.studio_package import MAX_DOWNLOAD

    if set(payload) - {"path", "sha256", "target"} or not isinstance(payload.get("sha256", ""), str):
        raise ApiError("invalid_argument", "Choose a portable package on this Studio host")
    digest = payload.get("sha256", "").lower() or None
    with selection(root, principal, "studio", payload.get("path")) as (source, stream, length, check):
        if length > MAX_DOWNLOAD:
            raise ApiError("request_too_large", "Portable package too large", status=413)

        async def chunks():
            while block := await asyncio.to_thread(stream.read, 256 * 1024):
                yield block
            check()

        origin = payload["path"]

        def verify_origin(expected):
            if inspect(root, principal, "studio", origin)["sha256"] != expected:
                from operonsi.github_release import DigestMismatch
                raise DigestMismatch("The shared root package has changed")

        return await controller.upload(actor, source.name, digest, length, chunks(),
                                       origin=origin, verify_origin=verify_origin)

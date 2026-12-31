"""Application commands shared by all clients. See docs/protocol/remote-connection.md."""
from __future__ import annotations

import base64

from . import block_transfer, shared_canvas, personal_mail
from .analysis import AnalysisError, Workspace
from .file_browse import (list_directory, open_visible_file, provision, workspace_root, checked_material)
from .graphs.bindings import _fields
from .transfer_usage import charge
from .workspace_io import location, paste, publish

COMMANDS = {
    **personal_mail.COMMANDS, **shared_canvas.COMMANDS, **block_transfer.COMMANDS,
    "workspace.list": ("List a personal or shared workspace directory", "query", "user"),
    "workspace.inspect": ("Inspect a selected workspace file by purpose", "query", "user"),
    "workspace.change": ("Create personal items, or rename or remove a file or empty directory", "invoke", "user"),
    "workspace.paste": ("Copy or move selected items within your personal workspace", "invoke", "user"),
    "workspace.text": ("Read a text file using the controlled file commands", "query", "user"),
    "workspace.edit": ("Save text with the prior digest", "invoke", "user"),
    "workspace.save-graph": ("Save a portable .opgraph to a personal address", "invoke", "user"),
    "workspace.save-capsule": ("Save a portable .opcapsule to a personal address", "invoke", "user"),
    "workspace.receipt": ("Read the personal receipt for a run", "query", "user"),
}
_FIELDS = {
    "list": ((), ("path", "kind", "search", "sort", "descending", "offset", "extensions")),
    "inspect": (("path", "kind"), ()), "change": (("path", "action"), ("name",)),
    "paste": (("sources", "destination"), ("move",)), "text": (("path",), ("mode", "lines")),
    "edit": (("path", "sha256", "content"), ()), "save-graph": (("path", "graph"), ()),
    "save-capsule": (("path", "capsule"), ("compression_level",)), "receipt": (("run",), ()),
}
_TYPES = dict(move="boolean", descending="boolean", lines="integer", offset="integer", compression_level="integer",
              sources="array", extensions="array")
SCHEMAS = {
    **personal_mail.SCHEMAS, **shared_canvas.SCHEMAS, **block_transfer.SCHEMAS,
    **{"workspace." + name: {"type": "object", "required": list(req), "additionalProperties": False,
        "properties": {k: {"type": _TYPES.get(k, "string")} for k in req + optional}}
       for name, (req, optional) in _FIELDS.items()},
}


def _files(ws, action, args, authorize):
    from src.web.v0 import workspace_manager as manager
    from src.web.v0.auth import Principal
    from .capsules.exchange import NAME

    def current():
        row = authorize()
        return Principal(row["username"], row["role"], "", row)

    required, optional = _FIELDS[action]
    _fields(args, action, set(required), set(optional))
    value = args.get("path")
    if action == "list":
        return list_directory(ws, **args)
    if action == "inspect":
        path = checked_material(ws, value, args["kind"])
        with open_visible_file(ws, str(path)) as (_, _, size, _):
            return {"path": value, "bytes": size}
    if action == "paste":
        return paste(ws, args["sources"], args["destination"], args.get("move", False), authorize)
    if action == "receipt":
        from .capsules.receipts import read
        return read(ws, args["run"])
    if action == "change":
        return manager._action(ws, args["action"], value, args.get("name", ""), current)
    if action == "text":
        return manager._text(ws, value, args.get("mode", "read"), args.get("lines", 10), authorize)
    if action == "edit":
        path = location(ws, value)
        content = args["content"].encode()
        if len(content) > manager.TEXT_LIMIT:
            raise ValueError
        charge(ws, "upload", len(content), value.startswith("@root/"), authorize)
        return manager._save(ws, value, args["sha256"], content, current)
    path = location(ws, value, personal=True)
    if action == "save-graph" and path.suffix.lower() == ".opgraph":
        data = ws.export_graph(args["graph"])["document"].encode()
    elif action == "save-capsule" and path.suffix.lower() == ".opcapsule":
        result = ws.export_capsule(args["capsule"], compression_level=args.get("compression_level"))
        data = base64.b64decode(result["files"][NAME]["content"], validate=True)
    else:
        raise ValueError
    return publish(ws, path, data, authorize)


def execute(root, accounts, account, command, args, *, authorize):
    from src.web.v0.errors import ApiError
    from src.web.v0.workspace_manager import _errors

    with _errors():
        try:
            ws = Workspace(accounts.data_root, account, root=root)
            family, action = command.split(".")
            authorize()
            if family == "canvas":
                return shared_canvas.execute(ws, action, args, authorize)
            provision(ws)
            if ws.admin:
                provision(ws, shared=True)
            if family == "mail":
                return personal_mail.execute(ws, accounts, action, args, authorize)
            if family == "transfer":
                return block_transfer.execute(ws, action, args, authorize)
            return _files(ws, action, args, authorize)
        except AnalysisError as error:
            statuses = {"not_found": 404, "permission_denied": 403, "request_conflict": 409,
                        "revision_conflict": 409, "file_changed": 409, "transfer_busy": 409,
                        "storage_quota_exceeded": 413, "transfer_quota_exceeded": 413}
            raise ApiError(error.code, str(error), status=statuses.get(error.code, 400), detail=error.details) from None
        except (AttributeError, KeyError, OverflowError, RecursionError):
            raise ApiError("invalid_argument", "Invalid workspace command fields") from None

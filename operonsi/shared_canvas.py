"""Server-owned drafts from docs/protocol/graph.md."""
from __future__ import annotations

from copy import deepcopy
import re

from .analysis import AnalysisError, _create, _digest, _encode, _id, _local_paths, _read, _REQUEST
from .analysis_files import _check_metadata
from .graphs.bindings import _fields, _identifier, reference_key

COMMANDS = {
    "canvas.list": ("List open drafts and sequence numbers for this account", "query", "user"),
    "canvas.get": ("Read one unfinished draft by canvas ID", "query", "user"),
    "canvas.create": ("Open a new draft with a unique request_id and optional draft", "invoke", "user"),
    "canvas.update": ("Replace a draft with the same shape as canvas.get using its base sequence", "invoke", "user"),
    "canvas.close": ("Close one draft without removing saved revisions or runs", "invoke", "user"),
}
_ARGS = {
    "list": ((), ()), "get": (("canvas_id",), ()),
    "create": (("request_id",), ("draft",)),
    "update": (("canvas_id", "base", "request_id", "draft"), ()),
    "close": (("canvas_id", "base", "request_id"), ()),
}
SCHEMAS = {
    "canvas." + name: {"type": "object", "required": list(required), "additionalProperties": False,
                       "properties": {key: {"type": {"base": "integer", "draft": "object"}.get(key, "string")}
                                      for key in required + optional}}
    for name, (required, optional) in _ARGS.items()
}
_ID = re.compile(r"cv_[a-f0-9]{32}")


def empty(graph_id=""):
    return {"graph_id": graph_id, "name": "", "nodes": [], "edges": [], "seq": 1,
            "view": {"x": 0, "y": 0, "zoom": 1}}


def _point(obj, zoom=False):
    fields = ("x", "y", "zoom") if zoom else ("x", "y")
    if not all(type(obj.get(k)) in (int, float) and -1e7 <= obj[k] <= 1e7 for k in fields):
        raise ValueError("Invalid draft coordinates")
    if zoom and (set(obj) != set(fields) or obj["zoom"] <= 0):
        raise ValueError("Invalid view")


def _validate(ws, draft):
    from .file_browse import Visibility, ordinary, workspace_path

    _fields(draft, "draft", set(empty()))
    if (not isinstance(draft["graph_id"], str) or not isinstance(draft["name"], str)
            or type(draft["seq"]) is not int or draft["seq"] < 1
            or not isinstance(draft["view"], dict) or not isinstance(draft["nodes"], list)
            or not isinstance(draft["edges"], list) or len(_encode(draft)) > 2 * 1024**2):
        raise ValueError("Invalid draft")
    _point(draft["view"], True)
    seen = set()
    for node in draft["nodes"]:
        _fields(node, "node", {"key", "title", "x", "y"},
                {"operator", "params", "finals", "raw", "file", "inputRef", "autoFile", "draft", "invalidFields", "idDraft"})
        _point(node)
        key = node["key"]
        if not isinstance(key, str) or key in seen or not isinstance(node["title"], str):
            raise ValueError("Invalid node")
        seen.add(key)
        if node.get("raw") is True:
            _identifier(node["title"], "input")
            if key != "input." + node["title"]:
                raise ValueError("Invalid input")
            ref = node.get("inputRef")
            _fields(ref, "inputRef", set(), {"server"})
            if "server" in ref:
                item = ref["server"]
                _check_metadata(item)
                path = item["path"]
                if path.startswith(("@root/", "~/")):
                    ordinary(Visibility(ws), workspace_path(ws, path), personal=True)
        else:
            _identifier(key, "node")
            reference_key(node.get("operator"))
            if not isinstance(node.get("params"), dict) or not isinstance(node.get("finals"), dict):
                raise ValueError("Invalid node fields")
            if not all(isinstance(text, str) for text in node["finals"].values()):
                raise ValueError("Invalid output")
    for edge in draft["edges"]:
        _fields(edge, "edge", {"from", "to", "output", "to_input"})
        if (not all(isinstance(v, str) for v in edge.values()) or edge["from"] not in seen
                or edge["to"] not in seen):
            raise ValueError("Invalid connection")


def _public(row, *, detailed=False):
    result = {key: row[key] for key in ("canvas_id", "sequence", "closed")}
    if not row["closed"]:
        result.update(name=row["draft"]["name"], graph_id=row["draft"]["graph_id"])
        if detailed:
            result["draft"] = deepcopy(row["draft"])
    return result


def execute(ws, action, args, authorize):
    required, optional = _ARGS[action]
    _fields(args, action, set(required), set(optional))
    folder = ws.base / "canvases"
    _local_paths(ws.base.parent, ws.base, folder)
    with ws.storage.lock:
        authorize()
        if action == "list":
            rows = [_read(p) for p in sorted(folder.glob("cv_*.json"))]
            return {"canvases": [_public(row) for row in rows if not row["closed"]]}
        if action != "get":
            request = _id(_REQUEST, args["request_id"])
            fingerprint = _digest([action, args])
        cid = ("cv_" + _digest([ws.base.name, request])[:32] if action == "create"
               else _id(_ID, args["canvas_id"]))
        path = folder / (cid + ".json")
        if action == "create" and not path.exists():
            row = {"canvas_id": cid, "closed": False, "sequence": 0, "requests": {}}
        else:
            row = _read(path)
        if action != "get" and request in row["requests"]:
            if row["requests"][request][0] != fingerprint:
                raise AnalysisError("request_conflict", "Request ID already used")
            return {**_public(row, detailed=True), "accepted_sequence": row["requests"][request][1]}
        if row["closed"]:
            raise AnalysisError("not_found", "Canvas closed")
        if action == "get":
            return _public(row, detailed=True)
        if action == "create" and row["sequence"]:
            raise AnalysisError("request_conflict", "Request ID already used")
        if action != "create" and (type(args["base"]) is not int or args["base"] != row["sequence"]):
            raise AnalysisError("revision_conflict", "Canvas changed. Compare the current draft.", _public(row))
        if action == "close":
            row.pop("draft")
            row["closed"] = True
            row["requests"] = {}
        else:
            draft = args.get("draft", empty())
            # The create request fixes the identity across retries. Keep an imported ID intact.
            if action == "create" and isinstance(draft, dict):
                graph_id = draft.get("graph_id", "")
                if isinstance(graph_id, str) and not graph_id.strip():
                    draft = {**draft, "graph_id": "graph_" + cid[3:]}
            _validate(ws, draft)
            row["draft"] = draft
        row["requests"][request] = [fingerprint, row["sequence"] + 1]
        row["sequence"] += 1
        with ws.storage.snapshots({path: row}):
            authorize()
            _create(path, row, replace=True)
        return {**_public(row, detailed=True), "accepted_sequence": row["sequence"]}

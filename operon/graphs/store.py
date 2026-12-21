"""The ``graph/1`` store: editable operator graphs, immutable revisions.

A graph is the document a user edits: operator nodes with parameter values,
edges that move one node's output into another node's input, asset
requirements and declared resources.  Nothing here executes anything; a
capsule is built from a graph revision later (see ``operon.capsules.build``).

On disk::

    <data>/graphs/index.json              # {"schema": "graph-index/1", "graphs": [...]}
    <data>/graphs/<graph_id>/<rev>.json   # one immutable document per revision

Saving never mutates an existing revision: ``save_graph`` always appends the
next revision number.  Each revision carries ``graph_sha256``: the sha256 of
the canonical JSON of the document with the digest field removed.

Normative design: docs/design/OPERON-MODEL-1.0.0.md sections 6.1 and 6.2.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from operon.assets.canonical import canonical_bytes
from operon.assets.errors import AssetError
from operon.assets import requirements as asset_requirements

SCHEMA_ID = "graph/1"
INDEX_SCHEMA_ID = "graph-index/1"
GRAPHS_DIR = "graphs"
INDEX_NAME = "index.json"

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
LIBRARY_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?$")
PARAM_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,127}$")

NODE_FIELDS = ("id", "operator", "params", "limits", "slot")
EDGE_FIELDS = ("from", "to", "to_input")
RESOURCE_FIELDS = ("cpu", "gpu", "memory_mb", "disk_mb", "network")


class GraphError(Exception):
    """A stable graph error: ``code`` is what handlers and receipts report."""

    def __init__(self, code: str, message: str = "", **detail: Any) -> None:
        self.code = code
        self.message = message or code
        self.detail = detail
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"code": self.code, "message": self.message}
        result.update(self.detail)
        return result


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and value == value and value not in (float("inf"), float("-inf")))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def graphs_root(data: Path | str) -> Path:
    return Path(data) / GRAPHS_DIR


def index_path(data: Path | str) -> Path:
    return graphs_root(data) / INDEX_NAME


def graph_dir(data: Path | str, graph_id: str) -> Path:
    return graphs_root(data) / graph_id


def revision_path(data: Path | str, graph_id: str, revision: int) -> Path:
    return graph_dir(data, graph_id) / (str(revision) + ".json")


def public_document(document: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a graph document covered by ``graph_sha256``."""

    return {key: value for key, value in document.items() if key != "graph_sha256"}


def canonical_graph(document: Mapping[str, Any]) -> bytes:
    """Canonical JSON of a graph document without its digest field."""

    try:
        return canonical_bytes(public_document(document))
    except AssetError as error:  # non-serialisable value inside params/resources
        raise GraphError("graph_invalid", error.message) from error


def graph_sha256(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_graph(document)).hexdigest()


def _require(condition: bool, code: str, message: str) -> None:
    if not condition:
        raise GraphError(code, message)


def parse_graph_ref(text: Any) -> tuple[str, int | None]:
    """Split ``"demo"`` / ``"demo@3"`` into ``(graph_id, revision)``."""

    if not isinstance(text, str) or not text.strip():
        raise GraphError("graph_invalid", "graph reference must be a non-empty string")
    value = text.strip()
    graph_id, _, raw_revision = value.partition("@")
    if not ID_PATTERN.fullmatch(graph_id):
        raise GraphError("graph_invalid", "invalid graph id: " + repr(graph_id))
    if not _:
        return graph_id, None
    if not raw_revision.isdigit() or str(int(raw_revision)) != raw_revision:
        raise GraphError("graph_invalid", "invalid revision in graph reference: " + repr(value))
    revision = int(raw_revision)
    if revision < 1:
        raise GraphError("graph_invalid", "revision must be >= 1")
    return graph_id, revision


def _validate_operator(reference: Any, where: str) -> dict[str, Any]:
    if not isinstance(reference, Mapping):
        raise GraphError("graph_invalid", where + " must be an object")
    unknown = sorted(set(reference) - {"library", "operator"})
    if unknown:
        raise GraphError("graph_invalid", where + " has unknown field(s): " + ", ".join(unknown))
    library = reference.get("library")
    if not isinstance(library, Mapping):
        raise GraphError("graph_invalid", where + ".library must be an object")
    unknown = sorted(set(library) - {"name", "version"})
    if unknown:
        raise GraphError(
            "graph_invalid", where + ".library has unknown field(s): " + ", ".join(unknown)
        )
    name, version = library.get("name"), library.get("version")
    if not isinstance(name, str) or not LIBRARY_NAME_PATTERN.fullmatch(name):
        raise GraphError("graph_invalid", where + ".library.name is not a library name")
    if not isinstance(version, str) or not VERSION_PATTERN.fullmatch(version):
        raise GraphError("graph_invalid", where + ".library.version is not a semantic version")
    operator = reference.get("operator")
    if not isinstance(operator, str) or not operator.strip():
        raise GraphError("graph_invalid", where + ".operator must be a non-empty string")
    operator = operator.strip()
    if not operator.startswith(name + "."):
        raise GraphError(
            "graph_invalid",
            where + ".operator must be namespaced under its library: " + repr(operator),
        )
    _require(
        bool(re.match(r"^[a-z][a-z0-9_-]*(\.[a-z][a-z0-9_-]*)+$", operator)),
        "graph_invalid",
        where + ".operator must look like <library>.<operator>",
    )
    return {"library": {"name": name, "version": version}, "operator": operator}


def _validate_limits(limits: Any, where: str) -> dict[str, int]:
    if not isinstance(limits, Mapping):
        raise GraphError("graph_invalid", where + " must be an object")
    unknown = sorted(set(limits) - {"seconds", "memory_mb"})
    if unknown:
        raise GraphError("graph_invalid", where + " has unknown field(s): " + ", ".join(unknown))
    result: dict[str, int] = {}
    for field in ("seconds", "memory_mb"):
        if field in limits:
            value = limits[field]
            if not _is_int(value) or value <= 0:
                raise GraphError("graph_invalid", where + "." + field + " must be a positive integer")
            result[field] = value
    return result


def validate_node(node: Any, index: int) -> dict[str, Any]:
    where = "nodes[" + str(index) + "]"
    if not isinstance(node, Mapping):
        raise GraphError("graph_invalid", where + " must be an object")
    unknown = sorted(set(node) - set(NODE_FIELDS))
    if unknown:
        raise GraphError("graph_invalid", where + " has unknown field(s): " + ", ".join(unknown))
    node_id = node.get("id")
    if not isinstance(node_id, str) or not ID_PATTERN.fullmatch(node_id):
        raise GraphError("graph_invalid", where + ".id must match " + ID_PATTERN.pattern)
    operator = _validate_operator(node.get("operator"), where + ".operator")
    params = node.get("params", {})
    if not isinstance(params, Mapping):
        raise GraphError("graph_invalid", where + ".params must be an object")
    result: dict[str, Any] = {"id": node_id, "operator": operator, "params": dict(params)}
    if "limits" in node:
        result["limits"] = _validate_limits(node["limits"], where + ".limits")
    if "slot" in node:
        result["slot"] = _validate_node_slot(node["slot"], where + ".slot")
    return result


def _validate_node_slot(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise GraphError("graph_invalid", where + " must be an object")
    unknown = sorted(set(value) - {"name", "protocol"})
    if unknown:
        raise GraphError("graph_invalid", where + " has unknown field(s): " + ", ".join(unknown))
    name = value.get("name")
    protocol = value.get("protocol")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name):
        raise GraphError("graph_invalid", where + ".name is not a slot name")
    if not _is_int(protocol) or protocol < 1:
        raise GraphError("graph_invalid", where + ".protocol must be a positive integer")
    return {"name": name, "protocol": protocol}


def _validate_edge(edge: Any, index: int, node_ids: set[str], asset_ids: set[str]) -> dict[str, Any]:
    where = "edges[" + str(index) + "]"
    if not isinstance(edge, Mapping):
        raise GraphError("graph_invalid", where + " must be an object")
    unknown = sorted(set(edge) - set(EDGE_FIELDS))
    if unknown:
        raise GraphError("graph_invalid", where + " has unknown field(s): " + ", ".join(unknown))
    source, target = edge.get("from"), edge.get("to")
    to_input = edge.get("to_input")
    if not isinstance(source, str) or not isinstance(target, str):
        raise GraphError("graph_invalid", where + " needs string 'from' and 'to'")
    if source.startswith("asset:"):
        asset_id = source[len("asset:"):]
        if not asset_requirements.ID_PATTERN.fullmatch(asset_id):
            raise GraphError("graph_invalid", where + ".from is not a valid asset reference")
        if asset_id not in asset_ids:
            raise GraphError(
                "graph_invalid",
                where + ".from names an undeclared asset requirement: " + repr(asset_id),
            )
    elif source not in node_ids:
        raise GraphError("graph_invalid", where + ".from names an unknown node: " + repr(source))
    if target not in node_ids:
        raise GraphError("graph_invalid", where + ".to names an unknown node: " + repr(target))
    if not isinstance(to_input, str) or not PARAM_NAME_PATTERN.fullmatch(to_input):
        raise GraphError("graph_invalid", where + ".to_input must be an input parameter name")
    return {"from": source, "to": target, "to_input": to_input}


def _validate_resources(resources: Any) -> dict[str, Any]:
    if not isinstance(resources, Mapping):
        raise GraphError("graph_invalid", "resources must be an object")
    unknown = sorted(set(resources) - set(RESOURCE_FIELDS))
    if unknown:
        raise GraphError("graph_invalid", "resources has unknown field(s): " + ", ".join(unknown))
    result: dict[str, Any] = {}
    for field in ("cpu", "gpu"):
        if field in resources:
            value = resources[field]
            if not _is_number(value) or value <= 0:
                raise GraphError("graph_invalid", "resources." + field + " must be a positive number")
            result[field] = value
    for field in ("memory_mb", "disk_mb"):
        if field in resources:
            value = resources[field]
            if not _is_int(value) or value <= 0:
                raise GraphError(
                    "graph_invalid", "resources." + field + " must be a positive integer"
                )
            result[field] = value
    if "network" in resources:
        if not isinstance(resources["network"], bool):
            raise GraphError("graph_invalid", "resources.network must be a boolean")
        result["network"] = resources["network"]
    return result


def _validate_layout(layout: Any, node_ids: set[str]) -> dict[str, Any] | None:
    if layout is None:
        return None
    if not isinstance(layout, Mapping):
        raise GraphError("graph_invalid", "layout must be an object")
    unknown = sorted(set(layout) - {"nodes"})
    if unknown:
        raise GraphError("graph_invalid", "layout has unknown field(s): " + ", ".join(unknown))
    raw_nodes = layout.get("nodes", {})
    if not isinstance(raw_nodes, Mapping):
        raise GraphError("graph_invalid", "layout.nodes must be an object")
    nodes: dict[str, dict[str, float]] = {}
    for node_id, position in raw_nodes.items():
        if not isinstance(node_id, str) or node_id not in node_ids:
            raise GraphError("graph_invalid", "layout.nodes refers to unknown node id: " + repr(node_id))
        if not isinstance(position, Mapping):
            raise GraphError("graph_invalid", "layout.nodes[" + node_id + "] must be an object")
        unknown = sorted(set(position) - {"x", "y"})
        if unknown:
            raise GraphError(
                "graph_invalid",
                "layout.nodes[" + node_id + "] has unknown field(s): " + ", ".join(unknown),
            )
        x, y = position.get("x"), position.get("y")
        if not _is_number(x) or not _is_number(y):
            raise GraphError("graph_invalid", "layout.nodes[" + node_id + "] needs numeric x and y")
        nodes[node_id] = {"x": float(x), "y": float(y)}
    return {"nodes": nodes}


def validate_graph_document(document: Any) -> dict[str, Any]:
    """Validate a graph document and return the normalized, stored shape.

    Store-managed fields (``revision``, ``graph_sha256``, ``created_at``,
    ``created_by``) are never taken from the caller: revisions are assigned by
    :func:`save_graph` and timestamps by the store.
    """

    if not isinstance(document, Mapping):
        raise GraphError("graph_invalid", "a graph document must be an object")
    schema = document.get("schema", SCHEMA_ID)
    if schema != SCHEMA_ID:
        raise GraphError("graph_invalid", "schema must be " + repr(SCHEMA_ID))
    graph_id = document.get("graph_id")
    if not isinstance(graph_id, str) or not ID_PATTERN.fullmatch(graph_id):
        raise GraphError("graph_invalid", "graph_id must match " + ID_PATTERN.pattern)
    name = document.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise GraphError("graph_invalid", "name must be a non-empty string when present")
    raw_nodes = document.get("nodes", [])
    if not isinstance(raw_nodes, list):
        raise GraphError("graph_invalid", "nodes must be an array")
    nodes = [validate_node(node, index) for index, node in enumerate(raw_nodes)]
    node_ids = [node["id"] for node in nodes]
    duplicates = sorted({value for value in node_ids if node_ids.count(value) > 1})
    if duplicates:
        raise GraphError("graph_invalid", "duplicate node id(s): " + ", ".join(duplicates))
    try:
        requirement_document = asset_requirements.from_graph_requirements(document)
    except AssetError as error:
        raise GraphError("graph_invalid", error.message) from error
    asset_ids = {entry["id"] for entry in requirement_document["requirements"]}
    raw_edges = document.get("edges", [])
    if not isinstance(raw_edges, list):
        raise GraphError("graph_invalid", "edges must be an array")
    edges = [
        _validate_edge(edge, index, set(node_ids), asset_ids)
        for index, edge in enumerate(raw_edges)
    ]
    layout = _validate_layout(document.get("layout"), set(node_ids))
    result: dict[str, Any] = {
        "schema": SCHEMA_ID,
        "graph_id": graph_id,
    }
    if isinstance(name, str):
        result["name"] = name.strip()
    result["nodes"] = nodes
    result["edges"] = edges
    if layout is not None:
        result["layout"] = layout
    if "requirements" in document:
        result["requirements"] = [dict(entry) for entry in requirement_document["requirements"]]
    if "resources" in document:
        result["resources"] = _validate_resources(document["resources"])
    ensure_acyclic(nodes, edges)
    return result


def topological_order(nodes: Iterable[Mapping[str, Any]], edges: Iterable[Mapping[str, Any]]) -> list[str]:
    """Return node ids in a deterministic topological order, or raise ``graph_cycle``.

    Node-to-node edges define the order; ``asset:`` edges are sources and do not
    constrain it.  Ties break on the order the author wrote the nodes in.
    """

    node_list = list(nodes)
    order_of = {node["id"]: index for index, node in enumerate(node_list)}
    successors: dict[str, list[str]] = {node["id"]: [] for node in node_list}
    indegree = {node["id"]: 0 for node in node_list}
    for edge in edges:
        source, target = edge["from"], edge["to"]
        if source.startswith("asset:"):
            continue
        successors[source].append(target)
        indegree[target] += 1
    ready = sorted((node_id for node_id, degree in indegree.items() if degree == 0),
                   key=lambda node_id: order_of[node_id])
    ordered: list[str] = []
    while ready:
        node_id = ready.pop(0)
        ordered.append(node_id)
        for target in successors[node_id]:
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
                ready.sort(key=lambda value: order_of[value])
    if len(ordered) != len(node_list):
        raise GraphError(
            "graph_cycle",
            "graph edges form a cycle: " + ", ".join(sorted(set(indegree) - set(ordered))),
        )
    return ordered


def ensure_acyclic(nodes: Iterable[Mapping[str, Any]], edges: Iterable[Mapping[str, Any]]) -> None:
    topological_order(nodes, edges)


def _json_bytes(document: Any) -> bytes:
    return (json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _write_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def _revisions(data: Path | str, graph_id: str) -> list[int]:
    directory = graph_dir(data, graph_id)
    if not directory.is_dir():
        return []
    revisions = []
    for entry in directory.iterdir():
        if entry.suffix == ".json" and entry.stem.isdigit():
            revisions.append(int(entry.stem))
    return sorted(revisions)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise GraphError("graph_invalid", "cannot read " + str(path) + ": " + str(error)) from error


def _scan_entry(data: Path | str, graph_id: str) -> dict[str, Any] | None:
    revisions = _revisions(data, graph_id)
    if not revisions:
        return None
    latest = _read_json(revision_path(data, graph_id, revisions[-1]))
    if not isinstance(latest, Mapping):
        raise GraphError("graph_invalid", "stored graph is not an object: " + graph_id)
    name = latest.get("name")
    return {
        "graph_id": graph_id,
        "name": name if isinstance(name, str) else graph_id,
        "revisions": revisions,
        "latest_revision": revisions[-1],
        "graph_sha256": str(latest.get("graph_sha256") or ""),
        "updated_at": str(latest.get("created_at") or ""),
    }


def _scan(data: Path | str) -> dict[str, dict[str, Any]]:
    root = graphs_root(data)
    entries: dict[str, dict[str, Any]] = {}
    if not root.is_dir():
        return entries
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or not ID_PATTERN.fullmatch(directory.name):
            continue
        entry = _scan_entry(data, directory.name)
        if entry is not None:
            entries[directory.name] = entry
    return entries


def _load_index(data: Path | str) -> dict[str, dict[str, Any]] | None:
    path = index_path(data)
    if not path.is_file():
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(document, Mapping) or document.get("schema") != INDEX_SCHEMA_ID:
        return None
    raw = document.get("graphs")
    if not isinstance(raw, list):
        return None
    entries: dict[str, dict[str, Any]] = {}
    for entry in raw:
        if not isinstance(entry, Mapping):
            return None
        graph_id = entry.get("graph_id")
        revisions = entry.get("revisions")
        if not isinstance(graph_id, str) or not ID_PATTERN.fullmatch(graph_id):
            return None
        if not isinstance(revisions, list) or not all(_is_int(value) for value in revisions):
            return None
        entries[graph_id] = dict(entry)
    return entries


def _write_index(data: Path | str, entries: Mapping[str, Mapping[str, Any]]) -> None:
    document = {
        "schema": INDEX_SCHEMA_ID,
        "graphs": [dict(entries[graph_id]) for graph_id in sorted(entries)],
    }
    _write_atomic(index_path(data), _json_bytes(document))


def _entry_is_live(data: Path | str, entry: Mapping[str, Any]) -> bool:
    revisions = entry.get("revisions")
    latest = entry.get("latest_revision")
    if not isinstance(revisions, list) or not _is_int(latest):
        return False
    if revisions != _revisions(data, str(entry.get("graph_id"))):
        return False
    return revision_path(data, str(entry.get("graph_id")), latest).is_file()


def save_graph(
    data: Path | str,
    document: Mapping[str, Any],
    *,
    created_by: str = "",
    created_at: str | None = None,
) -> dict[str, Any]:
    """Append a new immutable revision and return its record.

    The caller's ``revision``/``graph_sha256``/``created_*`` fields are ignored:
    the store assigns them so that a revision can never be rewritten by a
    resubmitted document.
    """

    normalized = validate_graph_document(document)
    graph_id = normalized["graph_id"]
    revisions = _revisions(data, graph_id)
    revision = revisions[-1] + 1 if revisions else 1
    stored = dict(normalized)
    stored["revision"] = revision
    stored["created_at"] = created_at or _now()
    stored["created_by"] = str(created_by or "")
    stored["graph_sha256"] = graph_sha256(stored)
    target = revision_path(data, graph_id, revision)
    if target.exists():
        raise GraphError("graph_revision_exists", "revision already on disk: " + str(target))
    _write_atomic(target, _json_bytes(stored))
    entries = _scan(data)
    entry = entries.get(graph_id)
    if entry is None:
        raise GraphError("graph_invalid", "saved graph is not readable back: " + graph_id)
    _write_index(data, entries)
    return {
        "graph_id": graph_id,
        "revision": revision,
        "graph_sha256": stored["graph_sha256"],
        "path": str(target),
        "document": stored,
        **entry,
    }


def _resolve_revision(data: Path | str, graph_id: str, revision: int | None) -> int:
    revisions = _revisions(data, graph_id)
    if not revisions:
        raise GraphError("graph_not_found", "no such graph: " + graph_id)
    if revision is None:
        return revisions[-1]
    if revision not in revisions:
        raise GraphError(
            "graph_revision_not_found",
            "graph " + graph_id + " has no revision " + str(revision),
        )
    return revision


def load_graph(data: Path | str, graph_id: str, revision: int | None = None) -> dict[str, Any]:
    """Load and verify one graph revision; ``revision=None`` means the latest."""

    if not isinstance(graph_id, str) or not ID_PATTERN.fullmatch(graph_id):
        raise GraphError("graph_invalid", "invalid graph id: " + repr(graph_id))
    resolved = _resolve_revision(data, graph_id, revision)
    path = revision_path(data, graph_id, resolved)
    document = _read_json(path)
    if not isinstance(document, Mapping):
        raise GraphError("graph_invalid", "stored graph is not an object: " + str(path))
    digest = document.get("graph_sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise GraphError("graph_invalid", "stored graph has no graph_sha256: " + str(path))
    if document.get("revision") != resolved:
        raise GraphError("graph_invalid", "stored revision does not match its file: " + str(path))
    expected = graph_sha256(document)
    if expected != digest:
        raise GraphError(
            "graph_invalid",
            "graph_sha256 mismatch for " + graph_id + "@" + str(resolved),
            expected=expected,
            found=digest,
        )
    return dict(document)


def list_graphs(data: Path | str) -> list[dict[str, Any]]:
    """Read-only listing of every stored graph, newest revision metadata last."""

    indexed = _load_index(data)
    entries: dict[str, dict[str, Any]]
    if indexed is None or any(not _entry_is_live(data, entry) for entry in indexed.values()):
        entries = _scan(data)
    else:
        entries = indexed
    return [dict(entries[graph_id]) for graph_id in sorted(entries)]


def delete_graph(data: Path | str, graph_id: str) -> dict[str, Any]:
    """Remove every revision of one graph and update the index."""

    if not isinstance(graph_id, str) or not ID_PATTERN.fullmatch(graph_id):
        raise GraphError("graph_invalid", "invalid graph id: " + repr(graph_id))
    revisions = _revisions(data, graph_id)
    if not revisions:
        raise GraphError("graph_not_found", "no such graph: " + graph_id)
    shutil.rmtree(graph_dir(data, graph_id))
    entries = _scan(data)
    _write_index(data, entries)
    return {"graph_id": graph_id, "revisions": revisions, "deleted": True}

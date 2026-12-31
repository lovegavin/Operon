"""Read archived graph/1 revisions. Current graphs follow docs/protocol/graph.md."""

from __future__ import annotations

import hashlib
import heapq
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

from operonsi import history_files
from operonsi.accounts import USERNAME_PATTERN
from operonsi.analysis import AnalysisError, _parse
from operonsi.analysis_files import _lstat
from operonsi.assets import requirements as asset_requirements
from operonsi.assets.canonical import canonical_bytes
from operonsi.assets.errors import AssetError

SCHEMA_ID = "graph/1"
GRAPHS_DIR = "graphs"
_REVISION = re.compile(r"[1-9][0-9]{0,18}")
_CREATED_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")
_RECORD_FIELDS = {"revision", "created_at", "created_by", "graph_sha256"}

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
LIBRARY_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?$")
PARAM_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,127}$")

NODE_FIELDS = ("id", "operator", "params", "limits")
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
        raise GraphError("graph_invalid", "Invalid graph ID")
    if not _:
        return graph_id, None
    if not _REVISION.fullmatch(raw_revision):
        raise GraphError("graph_invalid", "Invalid graph revision")
    return graph_id, int(raw_revision)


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
    return result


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
    """Normalize the graph portion of a historical record without its metadata."""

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
    duplicates = sorted(node for node, count in Counter(node_ids).items() if count > 1)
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
    identifiers = set(node_ids)
    edges = [
        _validate_edge(edge, index, identifiers, asset_ids)
        for index, edge in enumerate(raw_edges)
    ]
    layout = _validate_layout(document.get("layout"), identifiers)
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
    ready = [order_of[node_id] for node_id, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    ordered: list[str] = []
    while ready:
        node_id = node_list[heapq.heappop(ready)]["id"]
        ordered.append(node_id)
        for target in successors[node_id]:
            indegree[target] -= 1
            if indegree[target] == 0:
                heapq.heappush(ready, order_of[target])
    if len(ordered) != len(node_list):
        raise GraphError(
            "graph_cycle",
            "graph edges form a cycle: " + ", ".join(sorted(set(indegree) - set(ordered))),
        )
    return ordered


def ensure_acyclic(nodes: Iterable[Mapping[str, Any]], edges: Iterable[Mapping[str, Any]]) -> None:
    topological_order(nodes, edges)


def _read_revision(folder, fd, graph_id, revision):
    text = history_files.read_text(folder, fd, f"{revision}.json")
    record = _parse(text, history_files.MAX_BYTES, "invalid_history")
    owner = record.get("created_by")
    created_at = record.get("created_at")
    digest = record.get("graph_sha256")
    if (record.get("schema") != SCHEMA_ID or record.get("graph_id") != graph_id
            or not _is_int(record.get("revision")) or record["revision"] != revision
            or not isinstance(owner, str) or (owner and not USERNAME_PATTERN.fullmatch(owner))
            or not isinstance(created_at, str) or not _CREATED_AT.fullmatch(created_at)
            or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
            or digest != graph_sha256(record)):
        raise ValueError
    datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    body = {k: v for k, v in record.items() if k not in _RECORD_FIELDS}
    if canonical_bytes(body) != canonical_bytes(validate_graph_document(body)):
        raise ValueError
    return record


def _revision_files(folder, fd):
    # A previously verified revision may be replaced while reading its siblings.
    files = {}
    for name in history_files.names(folder, fd):
        if not name.lower().endswith(".json"):
            continue
        if not name.endswith(".json") or not _REVISION.fullmatch(name[:-5]):
            raise ValueError
        info = _lstat(folder / name, fd)
        files[int(name[:-5])] = (info.st_dev, info.st_ino, info.st_nlink, info.st_size,
                                info.st_mtime_ns, info.st_ctime_ns)
    return files


def _history(data, graph_id, revision=None):
    """Read one revision only when all archived revisions agree on their owner."""
    try:
        with history_files.directory(data, GRAPHS_DIR, graph_id) as (folder, fd):
            files = _revision_files(folder, fd)
            revisions = sorted(files)
            if not revisions or (revision is not None and revision not in revisions):
                raise ValueError
            owner, selected = None, None
            for number in revisions:
                record = _read_revision(folder, fd, graph_id, number)
                if owner is not None and record["created_by"] != owner:
                    raise ValueError
                owner = record["created_by"]
                if number == (revision or revisions[-1]):
                    selected = record
            if _revision_files(folder, fd) != files:
                raise ValueError
            return selected, revisions
    except (OSError, ValueError, OverflowError, RecursionError, AnalysisError, GraphError):
        raise GraphError("graph_not_found", "No such graph history") from None


def load_graph(data: Path | str, graph_id: str, revision: int | None = None) -> dict[str, Any]:
    """Return a checked historical revision. Command handlers enforce visibility."""
    if not isinstance(graph_id, str) or not ID_PATTERN.fullmatch(graph_id):
        raise GraphError("graph_invalid", "Invalid graph ID")
    if revision is not None and (not _is_int(revision) or not 1 <= revision < 10**19):
        raise GraphError("graph_invalid", "Invalid graph revision")
    record, _ = _history(data, graph_id, revision)
    return record


def list_graphs(data: Path | str) -> list[dict[str, Any]]:
    """Report metadata and owner from the same verified record, ignoring old indexes."""
    try:
        with history_files.directory(data, GRAPHS_DIR) as (folder, fd):
            names = history_files.names(folder, fd)
    except (OSError, ValueError):
        return []
    entries = []
    for graph_id in names:
        if not ID_PATTERN.fullmatch(graph_id):
            continue
        try:
            latest, revisions = _history(data, graph_id)
        except GraphError:
            continue
        entries.append({
            "graph_id": graph_id,
            "name": latest.get("name", graph_id),
            "revisions": revisions,
            "latest_revision": latest["revision"],
            "graph_sha256": latest["graph_sha256"],
            "updated_at": latest["created_at"],
            "created_by": latest["created_by"],
            "node_count": len(latest["nodes"]),
            "edge_count": len(latest["edges"]),
        })
    return entries

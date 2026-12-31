"""Portable `.opgraph` documents described by docs/protocol/graph.md."""

from __future__ import annotations

import json
import math
from decimal import Decimal, InvalidOperation
from graphlib import CycleError, TopologicalSorter
from hashlib import sha256

from .bindings import BindingError, _fields, _filename, _identifier, _mapping, _source, reference_key, validate_layout


MAX_GRAPH = 65536


def filename(graph_id: str) -> str:
    """A portable filename, leaving room for staging on the receiving root."""
    _identifier(graph_id, "graph_id")
    name = graph_id + ".opgraph"
    try:
        _filename(name, "export name")
    except ValueError:
        pass
    else:
        if len(name) <= 177:
            return name
    return f"graph-{sha256(graph_id.encode('ascii')).hexdigest()}.opgraph"


def _compact(graph: dict) -> bytes:
    raw = json.dumps(graph, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(raw) > MAX_GRAPH:
        raise ValueError("Graph exceeds the size limit")
    return raw


def graph_number(token: str) -> float:
    """Accept the same decimal round trip as the Studio graph editor."""
    number = float(token)
    try:
        if math.isfinite(number) and Decimal(token) == Decimal(str(number)):
            return number
    except InvalidOperation:
        pass
    raise ValueError("Graph number must be finite and preserve its significant digits")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate graph field")
        result[key] = value
    return result


def _connection(source, field, *, result=False):
    try:
        return _source(source, field)
    except ValueError as error:
        expected = ["writer.port"] if result else ["input.<ID>", "node.port"]
        raise BindingError(f"{field}: use {' or '.join(expected)}. Use exactly one period.",
                           field=field, source_formats=expected) from error


def _portable_structure(document: dict, *, allow_bound_inputs=False) -> None:
    """Validate graph references without resolving receiving-side libraries."""
    _fields(document, "graph", {"graph_id", "inputs", "nodes", "outputs"}, {"name", "layout"})
    _identifier(document["graph_id"], "graph_id")
    if "name" in document and (type(document["name"]) is not str or not document["name"].strip()):
        raise ValueError("graph.name: expected a nonempty name")
    inputs = _mapping(document["inputs"], "graph.inputs")
    for key, item in inputs.items():
        _identifier(key, "graph input")
        _fields(item, f"input.{key}", {"type"}, {"file"} if allow_bound_inputs else ())
        if item["type"] != "text":
            raise ValueError(f"input.{key}: expected a raw file input")
        if allow_bound_inputs and "file" in item:
            _filename(item["file"], f"input.{key}.file")
    if type(document["nodes"]) is not list or not document["nodes"]:
        raise ValueError("graph.nodes: expected a nonempty list")
    nodes = set()
    references = []
    dependencies = {}
    for index, node in enumerate(document["nodes"]):
        _fields(node, f"nodes[{index}]", {"id", "operator", "params", "inputs"})
        _identifier(node["id"], f"nodes[{index}].id")
        if node["id"] == "input" or node["id"] in nodes:
            raise ValueError(f"nodes[{index}].id: duplicate or reserved node ID")
        nodes.add(node["id"])
        dependencies[node["id"]] = set()
        reference_key(node["operator"], f"nodes[{index}].operator")
        if not isinstance(node["params"], dict):
            raise ValueError(f"nodes[{index}].params: expected an object")
        for key in node["params"]:
            _identifier(key, f"nodes[{index}].params")
        for key, source in _mapping(node["inputs"], f"nodes[{index}].inputs").items():
            _identifier(key, f"nodes[{index}].inputs")
            owner, port = _connection(source, f"{node['id']}.inputs.{key}")
            references.append((owner, port))
            if owner != "input":
                dependencies[node["id"]].add(owner)
    for owner, port in references:
        if owner == "input":
            if port not in inputs:
                raise ValueError(f"graph connection references unknown input {port}")
        elif owner not in nodes:
            raise ValueError(f"graph connection references unknown node {owner}")
    try:
        list(TopologicalSorter(dependencies).static_order())
    except CycleError as error:
        raise ValueError("graph connections must be acyclic") from error
    if unused := inputs.keys() - {port for owner, port in references if owner == "input"}:
        raise ValueError(f"unused raw inputs: {sorted(unused)}")
    validate_layout(document)
    outputs = _mapping(document["outputs"], "graph.outputs")
    for name, source in outputs.items():
        _identifier(name, "graph output name")
        owner, _ = _connection(source, f"graph.outputs.{name}", result=True)
        if owner not in nodes:
            raise ValueError(f"graph output references unknown node {owner}")


def export_document(graph: dict) -> bytes:
    """Serialize graph structure and logical input IDs, excluding local filenames."""
    _portable_structure(graph, allow_bound_inputs=True)
    inputs = {key: {"type": item["type"]} for key, item in graph["inputs"].items()}
    document = {**graph, "inputs": inputs}
    # Ensure the receiver can save the unbound draft even if local filenames were shorter.
    _unbound(document)
    return _compact(document)


def import_document(raw: bytes | str) -> dict:
    """Parse an `.opgraph` and create safe, unbound logical inputs for the workspace."""
    if isinstance(raw, bytes):
        if len(raw) > MAX_GRAPH:
            raise ValueError("Graph exceeds the size limit")
        text = raw.decode("utf-8")
    elif type(raw) is str:
        if len(raw.encode("utf-8")) > MAX_GRAPH:
            raise ValueError("Graph exceeds the size limit")
        text = raw
    else:
        raise ValueError("Expected UTF-8 graph JSON")
    document = json.loads(text.removeprefix("\ufeff"), object_pairs_hook=_unique_object, parse_float=graph_number)
    _portable_structure(document)
    return _unbound(document)


def _unbound(document: dict) -> dict:
    # Stable placeholders keep JSON member order out of revision and capsule identities.
    inputs = {key: {"type": item["type"], "file": f"unbound-{index}.txt"}
              for index, (key, item) in enumerate(sorted(document["inputs"].items()), 1)}
    graph = {**document, "inputs": inputs}
    # Reject nonfinite numbers, lone surrogates and drafts too large to save after rebinding.
    _compact(graph)
    return graph

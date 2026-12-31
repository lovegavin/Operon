"""Validate graph bindings against the declarations in docs/protocol/{graph,operator}.md."""

from __future__ import annotations

import math
import re
from graphlib import CycleError, TopologicalSorter

from ..assets import AssetError, requirements


_IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")
_IDENTITY_FIELDS = ("library_id", "library_version", "operator_id")
OperatorKey = tuple[str, str, str]
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_]*(?:[.+-][A-Za-z0-9_]+)*")
_DEVICE = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", re.I)
_INVALID_FILE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')


def _mapping(value, where: str) -> dict:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise ValueError(f"{where}: expected an object with string keys")
    return value


def _fields(value, where: str, required: set[str], optional=()) -> None:
    keys = _mapping(value, where).keys()
    if missing := required - keys:
        raise ValueError(f"{where}: missing fields {sorted(missing)}")
    if extra := keys - required - set(optional):
        raise ValueError(f"{where}: unexpected fields {sorted(extra)}")


def _identifier(value, where: str) -> None:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{where}: invalid identifier {value!r}")


def _identity(ref: dict) -> OperatorKey:
    """Read the binding from an operator reference or its full declaration."""
    fields = _mapping(ref, "operator")
    library, version, operator = (fields.get(key) for key in _IDENTITY_FIELDS)
    _identifier(library, "operator.library_id")
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise ValueError(f"invalid library version for {library}")
    if not isinstance(operator, str) or not all(_IDENTIFIER.fullmatch(s) for s in operator.split(".")):
        raise ValueError(f"invalid operator ID {operator!r}")
    return library, version, operator


def operator_ref(key: OperatorKey) -> dict[str, str]:
    if not isinstance(key, tuple) or len(key) != 3:
        raise ValueError("expected an operator identity triple")
    ref = dict(zip(_IDENTITY_FIELDS, key, strict=True))
    _identity(ref)
    return ref


def reference_key(ref: dict, where: str = "operator") -> OperatorKey:
    _fields(ref, where, set(_IDENTITY_FIELDS))
    return _identity(ref)


def _filename(value, where: str) -> None:
    if (not isinstance(value, str) or not value or value != value.strip()
            or value.endswith(".") or _INVALID_FILE.search(value)
            or _DEVICE.fullmatch(value.partition(".")[0].rstrip())
            or len(value.encode("utf-8")) > 255):
        raise ValueError(f"{where}: expected a portable single filename")


def validate_files(entries: list) -> None:
    """File requirements in docs/protocol/operator.md must travel without local paths."""
    if not isinstance(entries, list):
        raise ValueError("expected a list of file requirements")
    mounts, identifiers = set(), set()
    for index, entry in enumerate(entries):
        where = f"assets[{index}]"
        _mapping(entry, where)
        selector = _mapping(entry.get("selector"), f"{where}.selector")
        _fields(selector, f"{where}.selector", {"sha256"}, {"min_bytes", "max_bytes", "media_type"})
        try:
            checked = requirements.validate_requirement(entry, index)
        except AssetError as exc:
            raise ValueError(exc.message) from exc
        if checked != entry or entry["kind"] != "file" or not entry["required"]:
            raise ValueError(f"{where}: expected a required file with canonical fields")
        _filename(entry["mount"], where)
        mount = entry["mount"].casefold()
        if mount in mounts or entry["id"] in identifiers:
            raise ValueError(f"{where}: duplicate file name or asset id")
        mounts.add(mount)
        identifiers.add(entry["id"])


def form_counts(metadata: dict) -> dict[str, int]:
    """Named ports define exact counts, including zero (docs/protocol/operator.md)."""
    return {side: sum(kind == "form" for kind in metadata[side].values()) for side in ("inputs", "outputs")}


def writer_outputs(graph: dict, declarations: dict[OperatorKey, dict]) -> dict[str, str]:
    """Use node.port for an unnamed result. An alias is never a filesystem path."""
    files = dict(graph["outputs"])
    named = set(files.values())
    for node in graph["nodes"]:
        spec = declarations[_identity(node["operator"])]
        for port, kind in spec["outputs"].items():
            ref = f"{node['id']}.{port}"
            if kind == "text" and ref not in named:
                files[ref] = ref
    return files


def validate_declaration(metadata: dict) -> None:
    validate_structure(metadata)
    if "python_runtime" not in metadata:
        raise ValueError(f"{metadata['operator_id']}.python_runtime: a Python runtime asset is required")
    _validate_role(metadata)


def _validate_role(metadata):
    counts = form_counts(metadata)
    inputs = set(metadata["inputs"].values())
    files = "text" in metadata["outputs"].values()
    if counts["inputs"] == 0:
        if inputs != {"text"} or not counts["outputs"] or files:
            raise ValueError("A reader requires raw file inputs and Form outputs")
    elif inputs != {"form"}:
        raise ValueError("Only Form inputs are allowed after a reader")
    elif bool(counts["outputs"]) == files:
        raise ValueError("Expected Form outputs for computation or file outputs for a writer")


def validate_structure(metadata: dict) -> None:
    """Structural checks also apply to asset inventories and read-only historical records."""
    _fields(metadata, "declaration", {*_IDENTITY_FIELDS, "inputs", "outputs", "parameters",
                                      "environment", "assets"}, {"python_runtime"})
    _, _, name = _identity(metadata)
    validate_files(metadata["assets"])
    environment = metadata["environment"]
    if (not isinstance(environment, list) or not all(isinstance(item, str) for item in environment)
            or len(environment) != len(metadata["assets"])
            or set(environment) != {item["id"] for item in metadata["assets"]}):
        raise ValueError(f"{name}.environment: expected each declared file id exactly once")
    if "python_runtime" in metadata:
        runtime = metadata["python_runtime"]
        _fields(runtime, f"{name}.python_runtime", {"asset", "version"})
        asset = next((item for item in metadata["assets"] if item["id"] == runtime["asset"]), None)
        if asset is None or not asset["mount"].lower().endswith(".zip"):
            raise ValueError(f"{name}.python_runtime: expected a declared Python runtime ZIP asset")
        if any(item["mount"].casefold() == ".python" for item in metadata["assets"]):
            raise ValueError(f"{name}.python_runtime: conflicting asset mount")
        version = runtime["version"]
        if not isinstance(version, str) or not re.fullmatch(r"3[.](?:0|[1-9][0-9]?)(?:[.](?:0|[1-9][0-9]{0,2}))?", version):
            raise ValueError(f"{name}.python_runtime: expected a Python 3 minor or patch version")
    for field in ("inputs", "outputs"):
        ports = _mapping(metadata[field], f"{name}.{field}")
        if field == "outputs" and not ports:
            raise ValueError(f"{name}: missing output ports")
        for port, kind in ports.items():
            _identifier(port, f"{name}.{field}")
            if kind not in ("text", "json", "form"):
                raise ValueError(f"{name}.{field}.{port}: unknown port type")
    for key, spec in _mapping(metadata["parameters"], f"{name}.parameters").items():
        _identifier(key, f"{name}.parameters")
        _fields(spec, f"{name}.{key}", {"type", "required"})
        if (spec["type"] not in ("string", "integer", "number", "boolean")
                or type(spec["required"]) is not bool):
            raise ValueError(f"{name}.{key}: invalid parameter declaration")


class BindingError(ValueError):
    """A graph authoring error. Keep supplied data and parameter values out of the repair context."""

    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


def _node_error(message, node, field, declaration, **extra):
    parameters = {k: dict(v) for k, v in declaration["parameters"].items()}
    inputs = dict(declaration["inputs"])
    return BindingError(message, node=node, field=field, operator=operator_ref(_identity(declaration)),
                        inputs=inputs, parameters=parameters, **extra)


def _reader_hint(declaration, raw):
    """Show the exact inputs field only when both sides have a single possible name."""
    inputs = declaration["inputs"]
    if len(inputs) == len(raw) == 1 and next(iter(inputs.values())) == "text":
        return {"node_example": {"inputs": {next(iter(inputs)): f"input.{next(iter(raw))}"}}}
    return {}


def _source_help(source, kind, *, result=False):
    """Explain only references resolved against the graph and its checked declarations."""
    if kind is None:
        return "", {}
    if source.startswith("input."):
        role, hint = "raw_input", f"{source} is a raw file. Connect it to a reader."
    elif kind == "form":
        role, hint = "form", f"{source} is a Form."
        hint += (" Connect it to a compatible writer to save a file." if result else
                 " Connect this reader directly to the original raw file.")
    elif kind == "json":
        role, hint = "log_entry", f"{source} is recorded in the computation log."
    else:
        role, hint = "writer_file", f"{source} is a final writer file."
    return " " + hint, {"actual_source": {"ref": source, "kind": role}}


def _input_error(message, node, port, owner, raw, bound, *, source=None, kind=None):
    declaration = bound[node]
    expected = declaration["inputs"][port]
    if expected == "text":
        sources = sorted(f"input.{key}" for key in raw)
        hint = "Use input.<id> for a declared raw input."
    else:
        # Only describe the referenced producer. Other nodes could depend on this one.
        outputs = bound[owner]["outputs"] if owner in bound and owner != node else {}
        sources = sorted(f"{owner}.{key}" for key, kind in outputs.items() if kind == "form")
        hint = f"Connect {node}.inputs.{port} to a Form output using the exact node ID and port, including case."
    if sources:
        hint += f" Declared sources: {sources}."
    explanation, context = _source_help(source, kind)
    return _node_error(f"{message}. {hint}{explanation}", node, f"inputs.{port}", declaration, **context,
                       expected=expected, sources=sources, **_reader_hint(declaration, raw))


def _result_error(message, label, bound, *, source=None, kind=None):
    files = sorted(f"{node}.{port}" for node, spec in bound.items()
                   for port, kind in spec["outputs"].items() if kind == "text")
    hint = (f"Use a writer output from {files}." if files else
            "Add a writer for file results or leave graph.outputs empty. Without a writer the run keeps "
            "a computation log and produces no files.")
    explanation, context = _source_help(source, kind, result=True)
    return BindingError(f"{message}. {hint}{explanation}", field=f"graph.outputs.{label}",
                        writer_outputs=files, **context)


def _check_params(params: dict, specs: dict, node: str) -> None:
    required = {key for key, spec in specs.items() if spec["required"]}
    _fields(params, f"{node}.params", required, specs)
    for key, value in params.items():
        kind = specs[key]["type"]
        valid = ((kind == "string" and type(value) is str)
                 or (kind == "boolean" and type(value) is bool)
                 or (kind in ("integer", "number") and type(value) is int)
                 or (kind == "number" and type(value) is float and math.isfinite(value)))
        if not valid:
            raise ValueError(f"{node}.params.{key}: expected {kind}")


def _source(value, where: str) -> tuple[str, str]:
    if not isinstance(value, str) or value.count(".") != 1:
        raise ValueError(f"{where}: expected a source of the form owner.port")
    owner, port = value.split(".")
    _identifier(owner, where)
    _identifier(port, where)
    return owner, port


def _report(error, issues):
    if issues is None:
        raise error
    if len(issues) == 16:
        issues[0].details["truncated"] = True
        raise issues[0]
    issues.append(error)


def normalize(graph: dict, declarations: dict[OperatorKey, dict], *, history=False, collect_errors=False) -> dict:
    """Return an independent graph ordered by dependency level, then by node ID."""
    issues = [] if collect_errors and not history else None
    try:
        return _normalize(graph, declarations, history, issues, validate_structure if history else validate_declaration)
    except ValueError:
        if not issues:
            raise
        # A later structural fault can stop traversal. Keep the first binding error in front.
        first, *others = issues
        if others:
            # Subsequent messages could quote supplied values. Report only declared binding context.
            first.details["additional_errors"] = [error.details for error in others]
        raise first from None


def inspect_form_graph(graph, declarations):
    """Verify an archived Form graph without granting admission to a runtime-less declaration."""
    def check(metadata):
        validate_structure(metadata)
        _validate_role(metadata)

    return _normalize(graph, declarations, False, None, check)


def validate_layout(graph):
    if "layout" not in graph:
        return
    layout = _mapping(graph["layout"], "graph.layout")
    valid = {"input." + k for k in graph["inputs"]} | {n["id"] for n in graph["nodes"]}
    if layout.keys() - valid:
        raise ValueError("graph.layout: unexpected node")
    for point in layout.values():
        _fields(point, "position", {"x", "y"})
        if any(type(v) not in (int, float) or not -1e7 <= v <= 1e7 for v in point.values()):
            raise ValueError("graph.layout: invalid coordinate")


def _normalize(graph, declarations, history, issues, check):
    _fields(graph, "graph", {"graph_id", "inputs", "nodes", "outputs"}, {"name", "layout"})
    _identifier(graph["graph_id"], "graph_id")
    if "name" in graph and (not isinstance(graph["name"], str) or not graph["name"].strip()):
        raise ValueError("graph.name: expected a nonempty string")
    if not isinstance(declarations, dict):
        raise ValueError("expected an operator declaration catalog")
    raw = _mapping(graph["inputs"], "graph.inputs")
    for key, item in raw.items():
        _identifier(key, "graph.inputs")
        _fields(item, f"input.{key}", {"type"}, {"file"})
        if item["type"] != "text":
            raise ValueError(f"input.{key}: expected text")
        if "file" in item:
            _filename(item["file"], f"input.{key}.file")

    if not isinstance(graph["nodes"], list) or not graph["nodes"]:
        raise ValueError("graph.nodes: expected a nonempty list")
    nodes = {}
    bound = {}
    unavailable = set()
    checked = set()
    for index, item in enumerate(graph["nodes"]):
        _fields(item, f"nodes[{index}]", {"id", "operator", "params", "inputs"})
        node = item["id"]
        _identifier(node, f"nodes[{index}].id")
        if node == "input" or node in nodes or node in unavailable:
            raise ValueError(f"duplicate or reserved node ID {node}")
        key = reference_key(item["operator"], f"{node}.operator")
        if key not in declarations:
            error = BindingError(f"{node}: unavailable operator {key}. Check the exact library ID, version and "
                                 "operator ID in the installed catalog.", node=node, field="operator",
                                 operator=operator_ref(key))
            _report(error, issues)
            unavailable.add(node)
            continue
        declaration = declarations[key]
        if key not in checked:
            check(declaration)
            if _identity(declaration) != key:
                raise ValueError(f"{node}: operator declaration does not match {key}")
            checked.add(key)
        try:
            _check_params(item["params"], declaration["parameters"], node)
        except ValueError as error:
            params = item["params"] if isinstance(item["params"], dict) else {}
            misplaced = sorted((params.keys() & declaration["inputs"].keys()) - declaration["parameters"].keys())
            hint = (f"Bind {misplaced} under {node}.inputs." if misplaced else
                    f"Declared parameters: {sorted(declaration['parameters'])}.")
            _report(_node_error(f"{error}. {hint}", node, "params", declaration,
                                misplaced_inputs=misplaced), issues)
        try:
            _fields(item["inputs"], f"{node}.inputs", set(declaration["inputs"]))
        except ValueError as error:
            hint = f"Required input ports: {sorted(declaration['inputs'])}."
            _report(_node_error(f"{error}. {hint}", node, "inputs", declaration,
                                **_reader_hint(declaration, raw)), issues)
        bound[node] = declaration
        nodes[node] = item

    # Resolve connections only after binding all nodes: forward references are legal.
    sorter = TopologicalSorter()
    used = set()
    for node, item in nodes.items():
        dependencies = set()
        if not isinstance(item["inputs"], dict):
            continue  # Already rejected by _fields.
        for port, source in item["inputs"].items():
            if port not in bound[node]["inputs"]:
                continue  # An undeclared port has no type against which to check its source.
            try:
                owner, output = _source(source, f"{node}.inputs.{port}")
            except ValueError as error:
                _report(_input_error(str(error), node, port, None, raw, bound), issues)
                continue
            if owner in unavailable:
                continue  # The producer's ports are unknown until the binding is resolved.
            if owner == "input" and output in raw:
                used.add(output)
                kind = raw[output]["type"]
            elif owner in bound and output in bound[owner]["outputs"]:
                dependencies.add(owner)
                kind = bound[owner]["outputs"][output]
                if not history and kind != "form":
                    message = f"{node}.{port}: only Form outputs can feed another operator"
                    _report(_input_error(message, node, port, owner, raw, bound, source=source, kind=kind), issues)
                    continue
            else:
                message = f"{node}.{port}: unknown source {source}"
                _report(_input_error(message, node, port, owner, raw, bound), issues)
                continue
            if kind != bound[node]["inputs"][port]:
                message = f"{node}.{port}: incompatible type from {source}"
                _report(_input_error(message, node, port, owner, raw, bound, source=source, kind=kind), issues)
        sorter.add(node, *dependencies)
    if not issues and (unused := raw.keys() - used):
        raise ValueError(f"unused raw inputs: {sorted(unused)}")

    outputs = _mapping(graph["outputs"], "graph.outputs")
    for label, source in outputs.items():
        _identifier(label, "graph.outputs")
        try:
            owner, port = _source(source, f"graph.outputs.{label}")
        except ValueError as error:
            _report(_result_error(str(error), label, bound), issues)
            continue
        if owner in unavailable:
            continue
        if owner not in bound or port not in bound[owner]["outputs"]:
            message = f"graph.outputs.{label}: unknown node output {source}"
            kind = raw[port]["type"] if owner == "input" and port in raw else None
            _report(_result_error(message, label, bound, source=source, kind=kind), issues)
        elif not history and bound[owner]["outputs"][port] != "text":
            message = f"graph.outputs.{label}: only writer files can be named as results"
            _report(_result_error(message, label, bound, source=source, kind=bound[owner]["outputs"][port]), issues)

    if issues:
        raise issues[0]
    try:
        sorter.prepare()
    except CycleError as error:
        raise ValueError(f"graph contains a cycle: {error.args[1]}") from error
    ordered = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        for node in ready:
            item = nodes[node]
            ordered.append({"id": node, "operator": dict(item["operator"]),
                            "params": dict(item["params"]), "inputs": dict(item["inputs"])})
        sorter.done(*ready)
    validate_layout(graph)
    return {**graph, "inputs": {key: dict(item) for key, item in raw.items()},
            "nodes": ordered, "outputs": dict(outputs)}

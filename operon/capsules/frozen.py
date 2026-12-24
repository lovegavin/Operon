"""In-memory plan construction and integrity checks for docs/protocol/capsule.md."""

from __future__ import annotations

import ast
import hashlib
import json

from operon.graphs.bindings import normalize


_Operators = dict[tuple[str, str], tuple[dict, str]]


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _object(text: str) -> dict:
    try:
        value = json.loads(text)
        # An exact round trip also rejects duplicate keys at every depth.
        if type(value) is not dict or _json(value) != text:
            raise ValueError("expected a canonical JSON object")
    except RecursionError as error:
        raise ValueError("plan JSON nesting is too deep") from error
    return value


def _digest(text: str) -> str:
    if type(text) is not str:
        raise ValueError("expected UTF-8 text")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _input_path(key: str) -> str:
    # User filenames remain in the graph, never in the logical path namespace.
    return f"inputs/{_digest(key)}.txt"


def _operator_dir(key: tuple[str, str]) -> str:
    return f"operators/{_digest(_json(key))}"


def _references(graph: dict) -> list[tuple[str, str]]:
    return sorted({(node["operator"]["name"], node["operator"]["version"]) for node in graph["nodes"]})


def _check_source(source: str) -> None:
    if type(source) is not str:
        raise ValueError("expected operator source text")
    try:
        tree = ast.parse(source, filename="operator.py")
        compile(tree, "operator.py", "exec", dont_inherit=True)
    except (SyntaxError, RecursionError, OverflowError) as error:
        raise ValueError("invalid Python operator source") from error
    entry = next((stmt for stmt in reversed(tree.body)
                  if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name == "run"), None)
    if not isinstance(entry, ast.FunctionDef):
        raise ValueError("missing operator run function")
    # Check the fixed interpreter's two positional arguments without importing the source.
    args = entry.args
    positional = len(args.posonlyargs) + len(args.args)
    if (positional - len(args.defaults) > 2 or (positional < 2 and not args.vararg)
            or any(default is None for default in args.kw_defaults)):
        raise ValueError("operator run must accept inputs and parameters")


def _build(graph: dict, inputs: dict[str, str], operators: _Operators) -> tuple[dict, dict[str, str]]:
    if type(inputs) is not dict or type(operators) is not dict:
        raise ValueError("expected input and operator mappings")
    declarations = {key: pair[0] for key, pair in operators.items()
                    if type(pair) is tuple and len(pair) == 2}
    graph = normalize(graph, declarations)
    if inputs.keys() != graph["inputs"].keys():
        raise ValueError("raw input keys do not match graph")
    files = {"graph.json": _json(graph)}
    for key in sorted(inputs):
        files[_input_path(key)] = inputs[key]
    for key in _references(graph):
        metadata, source = operators[key]
        _check_source(source)
        directory = _operator_dir(key)
        files[f"{directory}/operator.json"] = _json(metadata)
        files[f"{directory}/operator.py"] = source
    return graph, files


def _manifest(files: dict[str, str]) -> dict[str, str]:
    return {path: _digest(text) for path, text in files.items()}


def _identity(manifest: dict[str, str]) -> str:
    return "cap_" + _digest(_json(manifest))


def freeze(graph: dict, inputs: dict[str, str], operators: _Operators) -> dict:
    """Snapshot only referenced implementations. The graph digest identifies its revision."""
    _, files = _build(graph, inputs, operators)
    manifest = _manifest(files)
    return {"capsule_id": _identity(manifest), "manifest": manifest, "files": files}


def _verified_files(plan: dict) -> dict[str, str]:
    if type(plan) is not dict or plan.keys() != {"capsule_id", "manifest", "files"}:
        raise ValueError("invalid plan fields")
    files, manifest = plan["files"], plan["manifest"]
    for mapping in (files, manifest):
        if type(mapping) is not dict or not all(type(k) is str and type(v) is str
                                               for k, v in mapping.items()):
            raise ValueError("expected plan paths and text values")
    if manifest != _manifest(files):
        raise ValueError("plan manifest mismatch")
    if type(plan["capsule_id"]) is not str or plan["capsule_id"] != _identity(manifest):
        raise ValueError("capsule identity mismatch")

    return files


def asset_declarations(plan: dict):
    """Read only the declared references covered by the manifest in docs/protocol/capsule.md."""
    files = _verified_files(plan)
    graph = _object(files["graph.json"])
    for key in _references(graph):
        metadata = _object(files[f"{_operator_dir(key)}/operator.json"])
        if not isinstance(metadata.get("assets"), list):
            raise ValueError("expected asset declarations")
        yield metadata["assets"]


def verify(plan: dict, *, check_operators=None) -> tuple[dict, dict[str, str], _Operators]:
    """Verify integrity, not authorization; return fresh data without executing source."""
    files = _verified_files(plan)
    # Look up only derived paths. Rebuild to reject extras, aliases and non-normal graph order.
    try:
        graph = _object(files["graph.json"])
        inputs = {key: files[_input_path(key)] for key in graph["inputs"]}
        operators = {}
        for key in _references(graph):
            directory = _operator_dir(key)
            operators[key] = (_object(files[f"{directory}/operator.json"]),
                              files[f"{directory}/operator.py"])
    except (KeyError, TypeError) as error:
        raise ValueError("missing plan file or malformed graph reference") from error
    # A receiving root can reject unknown sources before parsing them as Python.
    if check_operators is not None:
        check_operators(operators)
    graph, expected = _build(graph, inputs, operators)
    if files != expected:
        raise ValueError("unexpected plan paths or non-normalized graph")
    return graph, inputs, operators

"""In-memory plan construction and integrity checks for docs/protocol/capsule.md."""

from __future__ import annotations

import ast
import hashlib
import json

from operon.graphs.bindings import (
    OperatorKey, _identity as operator_key, normalize, operator_ref, reference_key, validate_structure, form_counts,
)

from . import documentation, validation
from .sources import SourceTree, check_imports, collect, entry_text


ASSET_PLAN = "asset-plan.json"
_Operators = dict[OperatorKey, tuple[dict, str | SourceTree]]


class Operators(dict):
    """Keep the source and its companion bytes from one verified snapshot together."""

    def __init__(self, source=()):
        super().__init__(source)
        self.companions = dict(getattr(source, "companions", {}))
        self.original = None
        self.asset_plan = None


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


def _operator_dir(key: OperatorKey) -> str:
    return f"operators/{_digest(_json(key))}"


def _references(graph: dict) -> list[OperatorKey]:
    return sorted({reference_key(node["operator"]) for node in graph["nodes"]})


def _check_source(source: str) -> ast.Module:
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
    return tree


def _source_files(source: str | SourceTree, assets: list) -> dict[str, str]:
    if not isinstance(source, SourceTree):
        check_imports(_check_source(source), assets)
        return {"operator.py": source}
    if collect(source.entry, source.files, assets=assets) != source:
        raise ValueError("unexpected operator source files")
    text = entry_text(source)
    _check_source(text)
    modules = sorted(n for n in source.files if n != source.entry)
    return {
        "operator.py": text,
        "source.json": _json({"entry": source.entry, "modules": modules}),
        **{"modules/" + n: source.files[n] for n in modules},
    }


def _read_source(directory: str, files: dict[str, str]) -> str | SourceTree:
    text = files[f"{directory}/operator.py"]
    index = f"{directory}/source.json"
    if index not in files:
        return text
    document = _object(files[index])
    entry, modules = document["entry"], document["modules"]
    if (type(entry) is not str or type(modules) is not list or entry in modules
            or not all(type(n) is str for n in modules)):
        raise ValueError("invalid operator source paths")
    return SourceTree(entry, {entry: text, **{n: files[f"{directory}/modules/{n}"] for n in modules}})


def _graph_files(graph: dict, operators: _Operators, *, history=False) -> tuple[dict, dict[str, str], _Operators]:
    if not isinstance(operators, dict):
        raise ValueError("expected an operator mapping")
    declarations = {key: pair[0] for key, pair in operators.items()
                    if type(pair) is tuple and len(pair) == 2}
    graph = normalize(graph, declarations, history=history)
    files = {"graph.json": _json(graph)}
    selected = {key: operators[key] for key in _references(graph)}
    for key, (metadata, source) in selected.items():
        directory = _operator_dir(key)
        files[f"{directory}/operator.json"] = _json(metadata)
        for name, text in _source_files(source, metadata["assets"]).items():
            files[f"{directory}/{name}"] = text
    return graph, files, selected


def _input_files(graph: dict, inputs: dict[str, str]) -> dict[str, str]:
    if type(inputs) is not dict or inputs.keys() != graph["inputs"].keys():
        raise ValueError("raw input keys do not match graph")
    return {_input_path(key): inputs[key] for key in sorted(inputs)}


def _manifest(files: dict[str, str]) -> dict[str, str]:
    return {path: _digest(text) for path, text in files.items()}


def _descriptions(operators, documents):
    if documents.keys() != operators.keys():
        raise ValueError("Incomplete operator descriptions")
    definitions, entries = {}, {}
    for key, text in documents.items():
        documentation.check(key, operators[key][0], text, definitions)
        entries[f"{_operator_dir(key)}/operator.md"] = text
    return entries


def _evidence(operators, evidence):
    if not evidence and not any(key[:2] in validation.RELEASES for key in operators):
        return {}
    if evidence.keys() != operators.keys():
        raise ValueError("Incomplete operator validation evidence")
    result = {}
    for key, raw in evidence.items():
        validation.check(key, operators[key], raw)
        result[f"{_operator_dir(key)}/validation.json"] = raw.decode("utf-8")
    return result


def _operator_files(graph, selected, catalog):
    companions = getattr(catalog, "companions", {})
    documents, evidence = {}, {}
    for key in selected:
        files = companions.get(key, {})
        if "validation.json" in files:
            evidence[key] = files["validation.json"]
        if "operator.md" in files:
            documents[key] = files["operator.md"].decode("utf-8")
    original = getattr(catalog, "original", None)
    if original is None:
        for key, pair in selected.items():
            files = companions.get(key, {})
            if not set(validation.COMPANIONS) <= files.keys():
                raise ValueError(f"Missing operator files including scientific validation evidence for {key!r}")
            validation.check_files(key, pair, files)
        documents = documentation.build(graph, selected, originals=documents)
    entries = _evidence(selected, evidence)
    if entries and documents.keys() != selected.keys():
        raise ValueError("Incomplete operator descriptions")
    if documents:
        entries.update(_descriptions(selected, documents))
    return entries


def _identity(manifest: dict[str, str]) -> str:
    return "cap_" + _digest(_json(manifest))


def _asset_file(operators: _Operators, sources) -> str:
    from ..assets import AssetError, local_files

    try:
        return _json(local_files.selection_body(operators, frozen=True, sources=sources))
    except (AssetError, KeyError, TypeError, ValueError) as error:
        raise ValueError("invalid capsule acquisition instructions") from error


def _combined_plan(selected, catalog, sources):
    """Combine the verified per-operator plans, or preserve the verified original."""
    from ..assets import AssetError, library_files

    if getattr(catalog, "original", None) is not None:
        original = catalog.asset_plan
        if original is None:
            raise ValueError("Missing original capsule asset plan")
        entries = _object(original)["entries"]
        acquisition = {entry["id"]: {name: entry[name] for name in ("sources", "size") if name in entry}
                       for entry in entries}
        if sources is not None and _asset_file(selected, sources) != _asset_file(selected, acquisition):
            raise ValueError("Conflicting capsule asset sources")
        return original
    try:
        projections = {key: validation.asset_sources(pair[0], catalog.companions[key])
                       for key, pair in selected.items()}
        acquisition = library_files.combine_sources(selected, projections)
    except (AssetError, KeyError, TypeError) as exc:
        raise ValueError("Invalid operator asset plans") from exc
    if sources is not None and sources != acquisition:
        raise ValueError("Conflicting operator asset sources")
    return _asset_file(selected, acquisition)


def check_requirements(graph: dict, operators: _Operators, *, sources=None) -> dict:
    """Check docs/protocol/capsule.md declarations without reading or inventing input bytes."""
    normalized, _, selected = _graph_files(graph, operators)
    if normalized != graph:
        raise ValueError("saved graph is not in dependency order")
    _operator_files(normalized, selected, operators)
    assets = json.loads(_combined_plan(selected, operators, sources))
    return {"operators": [operator_ref(key) for key in selected],
            "asset_count": len(assets["entries"])}


def freeze(graph: dict, inputs: dict[str, str], operators: _Operators, *, sources=None) -> dict:
    """Snapshot only referenced implementations. The graph digest identifies its revision."""
    graph, files, selected = _graph_files(graph, operators)
    files.update(_operator_files(graph, selected, operators))
    files.update(_input_files(graph, inputs))
    files[ASSET_PLAN] = _combined_plan(selected, operators, sources)
    manifest = _manifest(files)
    capsule = _identity(manifest)
    original = getattr(operators, "original", None)
    if original is not None and original != capsule:
        raise ValueError("Cannot construct a different capsule from an archived operator snapshot")
    return {"capsule_id": capsule, "manifest": manifest, "files": files}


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
        validate_structure(metadata)
        if operator_key(metadata) != key:
            raise ValueError("asset declaration does not match graph operator")
        yield metadata["assets"]


def verify(plan: dict, *, check_operators=None) -> tuple[dict, dict[str, str], _Operators]:
    """Verify integrity, not authorization; return fresh data without executing source."""
    return _verify_contents(_verified_files(plan), check_operators, archived=False)


def describe_verified(plan: dict, graph: dict, operators: _Operators) -> dict:
    """Project a verified docs/protocol/capsule.md snapshot without input or source contents."""
    files = plan["files"]
    inventory = {path: {"path": path, "bytes": len(files[path].encode("utf-8")), "sha256": digest}
                 for path, digest in sorted(plan["manifest"].items())}
    inputs = [{"id": key, **declaration, **inventory[_input_path(key)]}
              for key, declaration in sorted(graph["inputs"].items())]
    implementations = []
    for key, (metadata, source) in sorted(operators.items()):
        directory = _operator_dir(key)
        entry = source.entry if isinstance(source, SourceTree) else "operator.py"
        sources = [{"name": entry, **inventory[f"{directory}/operator.py"]}]
        if isinstance(source, SourceTree):
            sources.extend({"name": name, **inventory[f"{directory}/modules/{name}"]}
                           for name in sorted(source.files) if name != entry)
        item = {**operator_ref(key), "metadata": metadata, "form_counts": form_counts(metadata),
                "metadata_file": inventory[f"{directory}/operator.json"], "source_files": sources}
        description = f"{directory}/operator.md"
        if description in files:
            item["documentation"] = {**inventory[description], "markdown": files[description]}
        proof = f"{directory}/validation.json"
        if proof in files:
            item["source_sha256"] = validation.source_digest(source)
            item["validation"] = {**inventory[proof], "json": files[proof]}
        implementations.append(item)
    result = {"graph": graph, "inputs": inputs, "operators": implementations, "files": list(inventory.values())}
    if ASSET_PLAN in files:
        result["asset_plan"] = json.loads(files[ASSET_PLAN])
    return result


def historical(plan, graph, operators):
    """An inspected graph may be readable without satisfying current admission."""
    if ASSET_PLAN not in plan["files"]:
        return True
    try:
        normalize(graph, {key: pair[0] for key, pair in operators.items()})
    except ValueError:
        return True
    return False


def inspect_archive(plan: dict, *, check_operators=None) -> tuple[dict, dict[str, str], _Operators]:
    """Read historical records only. Never admit these plans to execution or extraction."""
    files = _verified_files(plan)
    if ASSET_PLAN in files:
        raise ValueError("unexpected archived capsule contents")
    return _verify_contents(files, check_operators, archived=True)


def inspect_history(plan: dict, *, check_operators=None):
    """Read previously stored bytes only. This does not grant execution or import."""
    files = _verified_files(plan)
    return _verify_contents(files, check_operators, archived=ASSET_PLAN not in files, history=True)


def _verify_contents(files, check_operators, *, archived, history=False):
    # Look up only derived paths. Rebuild to reject extras, aliases and non-normal graph order.
    try:
        graph = _object(files["graph.json"])
        inputs = {key: files[_input_path(key)] for key in graph["inputs"]}
        operators = Operators()
        operators.original = _identity(_manifest(files))
        for key in _references(graph):
            directory = _operator_dir(key)
            operators[key] = (_object(files[f"{directory}/operator.json"]),
                              _read_source(directory, files))
    except (KeyError, TypeError) as error:
        raise ValueError("missing plan file or malformed graph reference") from error
    # A receiving root can reject unknown sources before parsing them as Python.
    if check_operators is not None:
        check_operators(operators)
    graph, expected, _ = _graph_files(graph, operators, history=history or archived)
    # Historical plans with no descriptions retain their original identity.
    documents = {key: files[path] for key in operators
                 if (path := f"{_operator_dir(key)}/operator.md") in files}
    evidence = {key: files[path].encode("utf-8") for key in operators
                if (path := f"{_operator_dir(key)}/validation.json") in files}
    expected.update(_evidence(operators, evidence))
    if documents or evidence:
        expected.update(_descriptions(operators, documents))
    for key in operators:
        operators.companions[key] = {name: files[path].encode("utf-8")
                                     for name in ("operator.md", "validation.json")
                                     if (path := f"{_operator_dir(key)}/{name}") in files}
    expected.update(_input_files(graph, inputs))
    if not archived:
        from ..assets import AssetError
        from ..assets.manifest import acquisition_entries

        # Only declared sources and a narrower size may vary. Compare canonical bytes
        # after checking historical fields without ever rewriting the frozen file.
        try:
            body = _object(files[ASSET_PLAN])
            entries = body["entries"]
            if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
                raise ValueError("invalid capsule acquisition entries")
            body["entries"] = acquisition_entries(entries)
            sources = {entry["id"]: {k: entry[k] for k in ("sources", "size") if k in entry}
                       for entry in entries}
        except (AssetError, KeyError, TypeError) as error:
            raise ValueError("missing or malformed capsule asset plan") from error
        if _json(body) != _asset_file(operators, sources):
            raise ValueError("unexpected capsule asset plan")
        operators.asset_plan = expected[ASSET_PLAN] = files[ASSET_PLAN]
    if files != expected:
        raise ValueError("unexpected plan paths or non-normalized graph")
    return graph, inputs, operators

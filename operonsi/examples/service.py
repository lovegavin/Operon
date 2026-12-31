"""Read-only discovery and opening of bundled example graphs."""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

from ..planning.graph_models import Graph
from ..planning.graph_protocol import graph_sha256, protocol_document, validate_graph_document
from ._shared import (
    EXAMPLE_SCHEMA,
    GRAPH_FORMAT,
    ExampleError,
    canonical_sha256,
    examples_root,
    plan_index,
    plan_summary,
    read_json,
    union_entries,
)

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,119}$")


def _require_slug(example_id: str) -> str:
    if not isinstance(example_id, str) or not _SLUG.match(example_id):
        raise ExampleError(f"invalid example id: {example_id!r}", code="example_not_found")
    return example_id


def _load(path: Path) -> dict[str, Any]:
    try:
        record = read_json(path)
    except FileNotFoundError as exc:
        raise ExampleError(f"example is missing: {path.parent.name}", code="example_not_found") from exc
    except (OSError, ValueError) as exc:
        raise ExampleError(f"example metadata is unreadable: {exc}", code="example_invalid") from exc
    if not isinstance(record, dict):
        raise ExampleError("example metadata must be an object", code="example_invalid")
    return record


def _files(directory: Path) -> dict[str, Path]:
    return {
        "example": directory / "example.json",
        "graph": directory / "graph.json",
        "parameters": directory / "parameters.json",
        "plan": directory / "asset-plan.json",
    }


def example_ids(root: Path | str | None = None) -> list[str]:
    base = examples_root(root)
    if not base.is_dir():
        return []
    return sorted(
        path.name
        for path in base.iterdir()
        if path.is_dir() and _SLUG.match(path.name) and (path / "example.json").is_file()
    )


def _summary(record: dict[str, Any], plan: dict[str, Any] | None, directory: Path) -> dict[str, Any]:
    ready = bool(record.get("runnable")) and plan is not None and not plan.get("downloads")
    return {
        "id": record.get("id") or directory.name,
        "title": record.get("title") or directory.name,
        "description": record.get("description") or "",
        "tags": list(record.get("tags") or []),
        "operator_count": int(record.get("operator_count") or 0),
        "node_count": int(record.get("node_count") or 0),
        "degraded": bool(record.get("degraded")),
        "runnable": ready,
        "plan": plan_summary(plan),
    }


def load_record(example_id: str, root: Path | str | None = None) -> tuple[Path, dict[str, Any]]:
    slug = _require_slug(example_id)
    directory = examples_root(root) / slug
    if not directory.is_dir():
        raise ExampleError(f"example not found: {slug}", code="example_not_found")
    record = _load(directory / "example.json")
    return directory, record


def load_plan(directory: Path) -> dict[str, Any]:
    try:
        plan = read_json(directory / "asset-plan.json")
    except FileNotFoundError as exc:
        raise ExampleError("example asset plan is missing", code="plan_missing") from exc
    except (OSError, ValueError) as exc:
        raise ExampleError(f"example asset plan is unreadable: {exc}", code="plan_invalid") from exc
    if not isinstance(plan, dict):
        raise ExampleError("example asset plan must be an object", code="plan_invalid")
    return plan


def list_examples(root: Path | str | None = None) -> list[dict[str, Any]]:
    """List bundled examples without touching user files."""
    items = []
    for example_id in example_ids(root):
        directory, record = load_record(example_id, root)
        try:
            plan = load_plan(directory)
        except ExampleError:
            plan = None
        items.append(_summary(record, plan, directory))
    return items


def get_example(example_id: str, root: Path | str | None = None) -> dict[str, Any]:
    directory, record = load_record(example_id, root)
    plan = load_plan(directory)
    parameters_path = directory / "parameters.json"
    parameters = read_json(parameters_path) if parameters_path.is_file() else {}
    graph_path = directory / "graph.json"
    graph_document = read_json(graph_path) if graph_path.is_file() else None
    return {
        "example": record,
        "graph": graph_document,
        "plan": plan,
        "plan_summary": plan_summary(plan),
        "parameters": parameters,
        "files": sorted(path.name for path in directory.iterdir() if path.is_file()),
    }


def open_example(example_id: str, root: Path | str | None = None) -> dict[str, Any]:
    """Return a new, fully inlined workflow; nothing is written anywhere."""
    directory, record = load_record(example_id, root)
    document = read_json(directory / "graph.json")
    parameters = read_json(directory / "parameters.json")
    plan = load_plan(directory)
    if not isinstance(document, dict) or not isinstance(parameters, dict):
        raise ExampleError("example files have the wrong shape", code="example_invalid")
    try:
        validate_graph_document(document, require_digest=False, require_bindings=False)
    except Exception as exc:
        raise ExampleError(f"example graph document is invalid: {exc}", code="example_invalid") from exc
    graph = copy.deepcopy(document["graph"])
    graph["name"] = graph.get("name") or record.get("title") or example_id
    if any(node.get("kind") == "route" or node.get("route") for node in graph.get("nodes", [])):
        raise ExampleError("example graph contains a route node", code="route_residue")
    _validate_graph(graph, directory)
    plan_check = validate_example_plan(record, graph, plan)
    return {
        "example": copy.deepcopy(record),
        "graph": graph,
        "graph_format": GRAPH_FORMAT,
        "graph_sha256": graph_sha256(Graph.model_validate(graph)),
        "parameters": copy.deepcopy(parameters),
        "plan": copy.deepcopy(plan),
        "plan_id": plan.get("plan_id"),
        "plan_summary": plan_summary(plan),
        "plan_check": plan_check,
    }


# ----------------------------------------------------------------- validation ----

def _dag_errors(graph: dict[str, Any]) -> list[str]:
    nodes = [node.get("id") for node in graph.get("nodes", []) if node.get("id")]
    ids = set(nodes)
    errors = []
    if len(ids) != len(nodes):
        errors.append("duplicate node ids")
    adjacency: dict[str, list[str]] = {node: [] for node in nodes}
    indegree = {node: 0 for node in nodes}
    for edge in graph.get("edges", []):
        source, target = edge.get("source"), edge.get("target")
        if source not in ids or target not in ids:
            errors.append(f"edge references unknown node: {source} -> {target}")
            continue
        adjacency[source].append(target)
        indegree[target] += 1
    ready = [node for node, degree in indegree.items() if degree == 0]
    seen = 0
    while ready:
        node = ready.pop()
        seen += 1
        for target in adjacency[node]:
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
    if seen != len(nodes):
        errors.append("graph is cyclic")
    return errors


def _validate_graph(graph: dict[str, Any], directory: Path) -> None:
    from operonsi.planning.graph_models import Graph

    try:
        parsed = Graph.model_validate(graph)
    except Exception as exc:
        raise ExampleError(f"example graph is invalid: {exc}", code="graph_invalid") from exc
    residue = [node.id for node in parsed.nodes if node.kind == "route" or node.route]
    if residue:
        raise ExampleError(f"route nodes remain: {residue}", code="route_residue")
    problems = _dag_errors(graph)
    if problems:
        raise ExampleError("; ".join(problems), code="graph_invalid")
    try:
        from operonsi.pool_service import bundled_catalog

        catalog = bundled_catalog()
        known = {item["id"] for item in catalog.get("operators", [])}
    except Exception:
        known = set()
    missing = sorted(
        node.operator
        for node in parsed.nodes
        if node.kind == "operator" and (not node.operator or (known and node.operator not in known))
    )
    if missing:
        raise ExampleError(f"unknown operators: {missing}", code="operator_missing")
    parameters_path = directory / "parameters.json"
    if parameters_path.is_file():
        params = read_json(parameters_path)
        if params != graph.get("params", {}):
            raise ExampleError("parameters.json does not match graph params", code="parameters_mismatch")


def validate_example_plan(record: dict[str, Any], graph: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    from operonsi.assets.plan import validate_plan

    problems: list[str] = []
    try:
        validate_plan(plan, require_complete=False)
    except Exception as exc:
        problems.append(f"plan is invalid: {exc}")
    expected_id = f"example:{record.get('id')}"
    if plan.get("plan_id") != record.get("plan_id"):
        problems.append("plan_id does not match example.json")
    if (plan.get("source") or {}).get("operator") != expected_id:
        problems.append("plan source is not the example scope")
    operators = sorted(
        {node.get("operator") for node in graph.get("nodes", []) if node.get("kind") == "operator"}
    )
    entries, missing = union_entries(operators, plan_index(None))
    if missing:
        problems.append(f"operators without asset plans: {sorted(missing)}")
    from operonsi.assets.plan import build_operator_plan

    try:
        expected = build_operator_plan(expected_id, entries, created_at=record.get("created_at"))["entries"]
    except Exception:
        expected = entries
    if canonical_sha256({"entries": plan.get("entries", [])}) != canonical_sha256({"entries": expected}):
        problems.append("plan entries differ from the operator union")
    return {"ok": not problems, "problems": problems, "entries": len(plan.get("entries", []))}


def verify_example(example_id: str, root: Path | str | None = None) -> dict[str, Any]:
    errors: list[str] = []
    try:
        directory, record = load_record(example_id, root)
    except ExampleError as exc:
        return {"id": example_id, "ok": False, "errors": [str(exc)]}
    files = _files(directory)
    for name, path in files.items():
        if not path.is_file():
            errors.append(f"{name} file is missing: {path.name}")
    if errors:
        return {"id": example_id, "ok": False, "errors": errors}
    document = read_json(files["graph"])
    parameters = read_json(files["parameters"])
    plan = read_json(files["plan"])
    graph = document.get("graph", {}) if isinstance(document, dict) else {}
    try:
        validate_graph_document(document, require_digest=False, require_bindings=False)
    except Exception as exc:
        errors.append(f"graph document is invalid: {exc}")
    if record.get("schema") != EXAMPLE_SCHEMA:
        errors.append(f"example schema must be {EXAMPLE_SCHEMA}")
    if record.get("id") != example_id:
        errors.append("example id does not match its directory")
    if record.get("graph_format") != GRAPH_FORMAT:
        errors.append(f"graph_format must be {GRAPH_FORMAT}")
    if isinstance(document, dict) and document.get("format") != GRAPH_FORMAT:
        errors.append(f"graph document format must be {GRAPH_FORMAT}")
    if isinstance(graph, dict) and graph and graph_sha256(Graph.model_validate(graph)) != record.get("graph_sha256"):
        errors.append("graph sha256 does not match example.json")
    if record.get("plan_id") != plan.get("plan_id"):
        errors.append("plan_id does not match example.json")
    if record.get("plan_scope") != "example":
        errors.append("plan_scope must be example")
    if parameters != graph.get("params", {}):
        errors.append("parameters.json does not match graph params")
    try:
        _validate_graph(graph, directory)
    except ExampleError as exc:
        errors.append(str(exc))
    check = validate_example_plan(record, graph, plan)
    errors.extend(check["problems"])
    return {
        "id": example_id,
        "ok": not errors,
        "errors": errors,
        "entries": check["entries"],
        "nodes": len(graph.get("nodes", [])),
    }


def verify_examples(root: Path | str | None = None) -> dict[str, Any]:
    results = [verify_example(example_id, root) for example_id in example_ids(root)]
    return {
        "ok": all(item["ok"] for item in results) and bool(results),
        "checked": len(results),
        "failed": sum(1 for item in results if not item["ok"]),
        "examples": results,
    }

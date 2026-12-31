"""Build read-only example graphs from the bundled template routes."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import yaml

from ..planning.graph_models import Graph
from ..planning.graph_protocol import protocol_document
from ._shared import (
    EXAMPLE_SCHEMA,
    GRAPH_FORMAT,
    ExampleError,
    bind_operators,
    canonical_sha256,
    example_plan,
    examples_root,
    inline_graph,
    iso_now,
    read_json,
    routes_root,
    slugify,
    write_json,
)

_META_KEYS = ("title", "summary", "description", "tags")


def _route_dirs(root: Path | None = None) -> list[Path]:
    base = routes_root(root)
    if not base.is_dir():
        raise ExampleError(f"route directory is missing: {base}", code="routes_missing")
    return sorted(
        path for path in base.iterdir() if path.is_dir() and (path / "task.yaml").is_file()
    )


def _readme_summary(route: Path) -> str:
    for name in ("README.md", "readme.md"):
        path = route / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        lines = []
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                if lines:
                    break
                continue
            lines.append(line)
        if lines:
            return " ".join(lines)[:1200]
    return ""


def route_metadata(route: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    path = route / "meta.json"
    if path.is_file():
        try:
            loaded = read_json(path)
            if isinstance(loaded, dict):
                meta = loaded
        except (OSError, json.JSONDecodeError):
            meta = {}
    task = yaml.safe_load((route / "task.yaml").read_text(encoding="utf-8")) or {}
    title = str(meta.get("title") or task.get("name") or route.name)
    title = re.sub(r"^b\d+\s+", "", title).strip()
    description = str(
        meta.get("summary") or meta.get("description") or _readme_summary(route)
    ).strip()
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    tags = sorted({str(item).strip() for item in tags if str(item).strip()})
    return {"title": title or route.name, "description": description, "tags": tags}


def expand_route(route: Path, catalog: Any, root: Path | None = None):
    """Expand one template route into a whole graph with no route nodes."""
    from operonsi.parameter_values import read_values, restore_task
    from operonsi.planning.graph_compiler import import_manifest
    from operonsi.planning.route_expansion import expand_routes
    from operonsi.registry import normalize_numbers

    manifest = yaml.safe_load((route / "task.yaml").read_text(encoding="utf-8"))
    reference = manifest.get("parameters_file")
    if reference:
        values = read_values(route, reference)
        restored = restore_task(manifest, values)
    else:
        from operonsi.parameter_values import split_task

        topology, values = split_task(manifest)
        restored = restore_task(topology, values)
    graph = import_manifest(
        yaml.safe_dump(restored),
        str(route),
        catalog,
        root,
        resolve_inputs=False,
    )
    expanded, _owners = expand_routes(graph, catalog)
    return expanded


def _source_counts(graph: dict[str, Any]) -> tuple[int, int]:
    nodes = graph.get("nodes", [])
    sources = sum(1 for node in nodes if node.get("kind") == "source")
    scripts = sum(1 for node in nodes if node.get("kind") == "script")
    return sources, scripts


def _requires(slug: str, graph: dict[str, Any], packages: dict[str, tuple[str, str]], sources: int) -> list[dict]:
    required: dict[tuple[str, str], dict] = {}
    for node in graph.get("nodes", []):
        if node.get("kind") != "operator":
            continue
        name, version = packages.get(node.get("operator", ""), ("", ""))
        if name:
            required[(name, version)] = {
                "kind": "library",
                "name": name,
                "version": version,
            }
    items = sorted(required.values(), key=lambda item: (item["name"], item["version"]))
    if sources:
        items.append({"kind": "input", "mode": "local"})
    return items


def build_example(
    route: Path,
    catalog: Any,
    *,
    output_root: Path,
    root: Path | None = None,
    force: bool = False,
    now: str | None = None,
) -> dict[str, Any]:
    slug = slugify(route.name)
    target = output_root / slug
    existing_example: dict[str, Any] = {}
    example_path = target / "example.json"
    if example_path.is_file():
        try:
            existing_example = read_json(example_path)
        except (OSError, json.JSONDecodeError):
            existing_example = {}
    existing_plan = {}
    plan_path = target / "asset-plan.json"
    if plan_path.is_file():
        try:
            existing_plan = read_json(plan_path)
        except (OSError, json.JSONDecodeError):
            existing_plan = {}

    graph_obj = expand_route(route, catalog, root)
    graph = inline_graph(graph_obj)
    metadata = route_metadata(route)
    graph["name"] = metadata["title"][:120] or slug
    unknown = bind_operators(graph, catalog)
    graph_document = protocol_document(Graph.model_validate(graph))
    graph = graph_document["graph"]
    sources, scripts = _source_counts(graph)
    operators = sorted(
        {node.get("operator") for node in graph["nodes"] if node.get("kind") == "operator"}
    )

    created_at = str(existing_example.get("created_at") or now or iso_now())
    plan_created_at = str(existing_plan.get("created_at") or created_at)
    plan_error = ""
    try:
        plan, entries, missing = example_plan(
            slug,
            operators,
            created_at=plan_created_at,
        )
    except Exception as exc:  # A broken operator sidecar must not hide the graph.
        plan_error = f"{type(exc).__name__}: {exc}"
        plan, entries, missing = example_plan(slug, [], created_at=plan_created_at)
    packages = {}
    for node in graph["nodes"]:
        if node.get("kind") == "operator" and node.get("library"):
            packages[node["operator"]] = (node["library"], node["library_version"])

    degraded = bool(scripts or unknown or missing)
    runnable = not degraded and not plan_error and not plan.get("downloads")
    record = {
        "schema": EXAMPLE_SCHEMA,
        "id": slug,
        "title": metadata["title"],
        "description": metadata["description"],
        "tags": metadata["tags"],
        "version": 1,
        "source": f"route:{route.name}",
        "graph_format": GRAPH_FORMAT,
        "graph_sha256": graph_document["graph_sha256"],
        "plan_id": plan.get("plan_id"),
        "plan_scope": "example",
        "created_at": created_at,
        "operator_count": len(operators),
        "node_count": len(graph["nodes"]),
        "edge_count": len(graph["edges"]),
        "runnable": runnable,
        "degraded": degraded,
        "requires": _requires(slug, graph, packages, sources),
    }
    if unknown:
        record["unknown_operators"] = sorted(set(unknown))
    if plan_error:
        record["plan_error"] = plan_error
    extra_meta = {
        key: existing_example[key]
        for key in ("curated", "featured", "order")
        if key in existing_example
    }
    record.update(extra_meta)

    wrote = False
    wrote |= write_json(target / "graph.json", graph_document)
    wrote |= write_json(target / "parameters.json", graph.get("params") or {})
    wrote |= write_json(plan_path, plan)
    wrote |= write_json(example_path, record)
    return {
        "id": slug,
        "route": route.name,
        "nodes": len(graph["nodes"]),
        "operators": len(operators),
        "edges": len(graph["edges"]),
        "entries": len(entries),
        "degraded": degraded,
        "plan_id": plan.get("plan_id"),
        "path": str(target),
        "written": wrote,
    }


def build_examples(
    root: Path | str | None = None,
    *,
    output_root: Path | str | None = None,
    catalog: Any = None,
    force: bool = False,
    now: str | None = None,
) -> dict[str, Any]:
    """Expand every template route; idempotent and safe to re-run."""
    from operonsi.library_location import source_root
    from operonsi.pool_service import bundled_catalog

    started = time.perf_counter()
    root_path = Path(root).resolve() if root is not None else None
    routes = _route_dirs(root_path)
    out = Path(output_root).resolve() if output_root is not None else examples_root(root_path)
    catalog = catalog if catalog is not None else bundled_catalog()
    built: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for route in routes:
        try:
            built.append(
                build_example(
                    route,
                    catalog,
                    output_root=out,
                    root=root_path or source_root(),
                    force=force,
                    now=now,
                )
            )
        except Exception as exc:  # keep going; the report is the deliverable
            failures.append({"route": route.name, "error": f"{type(exc).__name__}: {exc}"})
    elapsed = round(time.perf_counter() - started, 2)
    return {
        "root": str(out),
        "routes": len(routes),
        "built": built,
        "failures": failures,
        "elapsed_seconds": elapsed,
        "operators": sum(item["operators"] for item in built),
        "nodes": sum(item["nodes"] for item in built),
        "plan_entries": sum(item["entries"] for item in built),
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m operonsi.examples.build")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--all", action="store_true", help="build every route (default)")
    args = parser.parse_args(argv)
    report = build_examples(output_root=args.output, force=args.force)
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        built_count = len(report["built"])
        route_count = report["routes"]
        elapsed = report["elapsed_seconds"]
        failed = len(report["failures"])
        entries = report["plan_entries"]
        print(
            f"{built_count}/{route_count} examples built in {elapsed}s; "
            f"failures={failed}; plan entries={entries}"
        )
        for item in report["failures"]:
            print("  FAIL %s: %s" % (item["route"], item["error"]))
    return 1 if report["failures"] else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

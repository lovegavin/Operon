"""Shared plumbing for read-only example graphs.

An *example* is a build-time expansion of one template route into a whole graph.
The files live inside the bundled library seed (library/seed/examples) so an
installed capsule library can discover them.  Nothing here writes user state or
touches the network.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

EXAMPLE_SCHEMA = "operonsi.example/1"
GRAPH_FORMAT = "operonsi.graph/1"
EXAMPLE_DIR = "examples"
PLAN_ID_DOMAIN = "example:"


class ExampleError(RuntimeError):
    """A stored example is missing, malformed or fails verification."""

    def __init__(self, message: str, code: str = "example_invalid", details: Any = None):
        super().__init__(message)
        self.code, self.details = code, details


# --------------------------------------------------------------------- paths ----

def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def library_root(root: Path | str | None = None) -> Path:
    """Resolve the library seed that carries routes, operators and examples."""
    from operonsi.library_location import source_root

    if root is not None:
        base = Path(root).resolve()
        nested = base / "library" / "seed"
        if (nested / "src" / "task" / "step" / "steps").is_dir():
            return nested
        if (base / "src" / "task" / "step" / "steps").is_dir():
            return base
        return base
    resolved = source_root()
    if resolved is None:
        raise ExampleError(
            "the bundled operator library is not installed",
            code="library_missing",
        )
    return resolved


def examples_root(root: Path | str | None = None) -> Path:
    return library_root(root) / EXAMPLE_DIR


def routes_root(root: Path | str | None = None) -> Path:
    return library_root(root) / "routes"


def iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "example"


# -------------------------------------------------------------------- digests ----

def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> bool:
    """Write pretty JSON only when the bytes change; return whether it wrote."""
    payload = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    if path.is_file() and path.read_text(encoding="utf-8") == payload:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)
    return True


# --------------------------------------------------------------- graph cleanup ----

_NODE_FIELDS = (
    "id",
    "kind",
    "operator",
    "title",
    "position",
    "params",
    "context_params",
    "source",
    "input_count",
    "script",
)
_EDGE_FIELDS = ("id", "source", "target", "sourceHandle", "targetHandle", "adaptation")


def inline_graph(graph: Any) -> dict[str, Any]:
    """Drop route wiring and empty defaults from a compiled graph."""
    raw = graph.model_dump(mode="json") if hasattr(graph, "model_dump") else dict(graph)
    nodes: list[dict[str, Any]] = []
    for node in raw.get("nodes", []):
        item = {
            key: node.get(key)
            for key in _NODE_FIELDS
            if node.get(key) not in (None, {}, [])
        }
        item.pop("route", None)
        nodes.append(item)
    if any(node.get("route") for node in nodes):
        raise ExampleError("expanded graph still carries a route node", code="route_residue")
    edges: list[dict[str, Any]] = []
    for edge in raw.get("edges", []):
        edges.append(
            {
                key: edge.get(key)
                for key in _EDGE_FIELDS
                if edge.get(key) not in (None, {}, [])
            }
        )
    clean: dict[str, Any] = {
        "schema_version": raw.get("schema_version", 2),
        "name": raw.get("name", ""),
        "nodes": nodes,
        "edges": edges,
        "memory": raw.get("memory") or {},
        "params": raw.get("params") or {},
        "runtime": raw.get("runtime") or {},
    }
    for key in ("base_dir", "interface", "plugin_lock"):
        value = raw.get(key)
        if value not in (None, {}, []):
            clean[key] = value
    extra = raw.get("manifest_extra")
    if extra:
        clean["manifest_extra"] = extra
    return clean


# ------------------------------------------------------------------ operators ----

def operator_packages() -> dict[str, tuple[str, str]]:
    """Map operator id -> (library package, package version) from the manifest."""
    from operonsi.packages import bundled_manifest

    result: dict[str, tuple[str, str]] = {}
    try:
        manifest = bundled_manifest()
    except Exception:  # pragma: no cover - manifest is optional in bare checkouts
        return result
    for package in manifest.get("packages", []):
        name = package.get("name") or ""
        version = package.get("version") or ""
        for descriptor in package.get("descriptors", []):
            if descriptor.get("kind") == "operator":
                result.setdefault(descriptor["id"], (name, version))
    return result


def bind_operators(graph: dict[str, Any], catalog: Any = None) -> list[str]:
    """Stamp every operator node with library identity; return unknown operators."""
    packages = operator_packages()
    ids = set()
    if catalog is not None:
        ids = {
            item.get("id")
            for item in (catalog.get("operators", []) if isinstance(catalog, dict) else [])
        }
    unknown: list[str] = []
    for node in graph.get("nodes", []):
        if node.get("kind") != "operator":
            continue
        operator = node.get("operator") or ""
        if ids and operator not in ids:
            unknown.append(operator)
        library, version = packages.get(operator, ("", ""))
        if library:
            node["library"] = library
            node["library_version"] = version
        # Operators carry no independent version: the library version is the unit.
        node.pop("operator_version", None)
    return unknown


def plan_index(root: Path | None = None) -> dict[str, Path]:
    """Index operator sidecars by stem; later sources win deterministically."""
    base = root or library_root()
    index: dict[str, Path] = {}
    for path in sorted(base.rglob("*.asset-plan.json")):
        index[path.name[: -len(".asset-plan.json")]] = path
    return index


def union_entries(operators: Iterable[str], index: dict[str, Path] | None = None) -> tuple[list[dict], list[str]]:
    """Union of operator-level plan entries, keyed by (id, version, platform)."""
    index = index if index is not None else plan_index()
    seen: dict[tuple, dict] = {}
    missing: list[str] = []
    for operator in sorted(set(operators)):
        path = index.get(operator)
        if path is None:
            missing.append(operator)
            continue
        data = read_json(path)
        for entry in data.get("entries", []):
            key = (entry.get("id"), entry.get("version"), entry.get("platform"))
            if key not in seen:
                seen[key] = entry
    return sorted(
        seen.values(),
        key=lambda item: (item.get("platform", ""), item.get("id", ""), item.get("version", "")),
    ), missing


def example_plan(slug: str, operators: Iterable[str], *, created_at: str | None = None):
    """Build an example-scoped asset plan from operator sidecars."""
    from operonsi.assets.plan import build_operator_plan

    entries, missing = union_entries(operators)
    plan = build_operator_plan(
        f"{PLAN_ID_DOMAIN}{slug}", entries, created_at=created_at
    )
    return plan, entries, missing


def plan_summary(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    if not plan:
        return None
    return {
        "plan_id": plan.get("plan_id"),
        "entries": len(plan.get("entries", [])),
        "ready": not plan.get("downloads"),
        "operator": (plan.get("source") or {}).get("operator", ""),
    }

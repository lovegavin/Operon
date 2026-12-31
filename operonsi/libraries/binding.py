"""Operator binding: which library release supplies a graph node's operator.

A bound operator node carries three values::

    operator          the operator id published by the library
    library           the package name, e.g. ``operonsi-core``
    library_version   the package release, e.g. ``1.0.0``

Operators have no independent version; like a Python function, the version
belongs to the distribution.  The contract is defined in
``docs/design/protocols/GRAPH-v1.md``.

The resolver reads the bundled manifest (``operonsi/builtin_packages.json``) or
an installed registry payload.  A key ``(library, library_version)`` must not
contain two operators with the same id; that invariant is enforced here on the
read side and by the package builder on the write side.  The same operator id
may appear in different library releases; resolution is then ambiguous until a
library is named.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from operonsi.planning.graph_models import Graph, GraphNode

_INDEX_RELATIVE = Path("operonsi") / "builtin_packages.json"
_SEED_NESTED = Path("library") / "seed"

STATUS_BOUND = "bound"
STATUS_MISSING = "missing"
STATUS_LIBRARY_NOT_INSTALLED = "library_not_installed"
STATUS_VERSION_MISMATCH = "version_mismatch"
STATUS_OPERATOR_UNKNOWN = "operator_unknown"
STATUS_OPERATOR_AMBIGUOUS = "operator_ambiguous"

_STATUS_ERROR_CODE = {
    STATUS_MISSING: "graph_binding_required",
    STATUS_LIBRARY_NOT_INSTALLED: "library_not_installed",
    STATUS_VERSION_MISMATCH: "library_version_mismatch",
    STATUS_OPERATOR_UNKNOWN: "operator_unknown",
    STATUS_OPERATOR_AMBIGUOUS: "operator_ambiguous",
}


class BindingError(ValueError):
    """A binding cannot be resolved, or a resolved binding cannot run here."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.details = details

    @property
    def node_ids(self) -> list[str]:
        return [
            str(item.get("node_id") if isinstance(item, Mapping) else item)
            for item in self.details.get("nodes", [])
        ]


@dataclass(frozen=True)
class OperatorBinding:
    """One operator published by one library release."""

    library: str
    library_version: str
    operator_id: str

    def as_dict(self) -> dict[str, str]:
        return {
            "library": self.library,
            "library_version": self.library_version,
            "operator": self.operator_id,
        }


def _seed_index(seed_root: Path | str | None) -> Path | None:
    if seed_root is None:
        from operonsi.library_location import source_root

        root = source_root()
    else:
        root = Path(seed_root)
    if root is None:
        return None
    root = Path(root)
    for candidate in (root / _INDEX_RELATIVE, root / _SEED_NESTED / _INDEX_RELATIVE):
        if candidate.is_file():
            return candidate
    return None


def _read_payload(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BindingError(
            "library_index_invalid",
            f"cannot read library index {path}: {error}",
            path=str(path),
        ) from error
    if not isinstance(payload, Mapping):
        raise BindingError("library_index_invalid", f"library index {path} is not an object", path=str(path))
    protocol = payload.get("protocol_version")
    if protocol is not None and protocol != 1:
        raise BindingError(
            "library_index_invalid",
            f"library index {path} uses unsupported protocol {protocol!r}",
            path=str(path),
            protocol_version=protocol,
        )
    return dict(payload)


def _iter_packages(payload: Mapping[str, Any]):
    """Yield ``(library, library_version, descriptors)`` from a manifest payload."""
    for package in payload.get("packages") or []:
        if not isinstance(package, Mapping):
            continue
        library = str(package.get("name") or "").strip()
        version = str(package.get("version") or "").strip()
        descriptors = package.get("descriptors") or []
        if not library or not version or not isinstance(descriptors, list):
            continue
        yield library, version, descriptors


def _build_bindings(payload: Mapping[str, Any]) -> dict[str, list[OperatorBinding]]:
    table: dict[str, list[OperatorBinding]] = {}
    seen: dict[tuple[str, str], dict[str, int]] = {}
    for library, package_version, descriptors in _iter_packages(payload):
        for descriptor in descriptors:
            if not isinstance(descriptor, Mapping):
                continue
            if (descriptor.get("kind") or "operator") != "operator":
                continue
            operator_id = str(descriptor.get("id") or "").strip()
            if not operator_id:
                continue
            release = str(descriptor.get("package_version") or package_version)
            distribution = str(descriptor.get("distribution") or library)
            key = (distribution, release)
            counts = seen.setdefault(key, {})
            counts[operator_id] = counts.get(operator_id, 0) + 1
            if counts[operator_id] > 1:
                raise BindingError(
                    "duplicate_operator_in_library",
                    f"operator {operator_id!r} is declared twice by {distribution} {release}",
                    library=distribution,
                    library_version=release,
                    operators=sorted(item for item, count in counts.items() if count > 1),
                )
            table.setdefault(operator_id, []).append(
                OperatorBinding(library=distribution, library_version=release, operator_id=operator_id)
            )
    for candidates in table.values():
        candidates.sort(key=lambda item: (item.library, item.library_version))
    return table


@lru_cache(maxsize=8)
def _cached_bindings(path: str, mtime_ns: int, size: int) -> dict[str, list[OperatorBinding]]:
    return _build_bindings(_read_payload(Path(path)))


def load_bindings(
    seed_root: Path | str | None = None,
    *,
    state: Mapping[str, Any] | None = None,
) -> dict[str, list[OperatorBinding]]:
    """Return ``operator id -> candidate bindings`` for a library installation.

    ``seed_root`` points at a checkout root or its ``library/seed`` directory.
    ``state`` may instead be an installed registry payload (``packages`` list).
    """
    if state is not None:
        return _build_bindings(state)
    path = _seed_index(seed_root)
    if path is None:
        return {}
    stat = path.stat()
    return _cached_bindings(str(path.resolve()), stat.st_mtime_ns, stat.st_size)


def installed_versions(
    installed: Any = None,
    *,
    seed_root: Path | str | None = None,
) -> dict[str, set[str]]:
    """Normalise an installation description to ``library -> {versions}``.

    ``installed`` accepts ``None`` (current library root), a manifest payload,
    ``{library: version}``, ``{library: [versions]}``, or an iterable of
    ``(library, version)`` pairs / ``{"name", "version"}`` mappings.
    """
    if installed is None:
        path = _seed_index(seed_root)
        if path is None:
            return {}
        payload = _read_payload(path)
        return {library: {version} for library, version, _ in _iter_packages(payload)}

    if isinstance(installed, Mapping):
        packages = installed.get("packages")
        if isinstance(packages, (list, tuple)):
            rows = []
            for library, version, _descriptors in _iter_packages(installed):
                rows.append((library, version))
            return _rows_to_versions(rows)
        rows = []
        for library, version in installed.items():
            if isinstance(version, str):
                rows.append((str(library), version))
            elif isinstance(version, Iterable):
                for item in version:
                    rows.append((str(library), str(item)))
            else:
                rows.append((str(library), str(version)))
        return _rows_to_versions(rows)

    if isinstance(installed, Iterable):
        rows = []
        for item in installed:
            if isinstance(item, Mapping):
                rows.append((str(item.get("name") or item.get("library") or ""), str(item.get("version") or item.get("library_version") or "")))
            elif isinstance(item, OperatorBinding):
                rows.append((item.library, item.library_version))
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                rows.append((str(item[0]), str(item[1])))
            else:
                rows.append((str(item), ""))
        return _rows_to_versions(rows)

    raise TypeError(f"unsupported installed description: {type(installed).__name__}")


def _rows_to_versions(rows: Iterable[tuple[str, str]]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for library, version in rows:
        if not library or not version:
            continue
        result.setdefault(library, set()).add(version)
    return result


def resolve_operator_binding(
    operator_id: str,
    *,
    library: str | None = None,
    library_version: str | None = None,
    bindings: Mapping[str, list[OperatorBinding]] | None = None,
    seed_root: Path | str | None = None,
) -> OperatorBinding:
    """Resolve one operator id to exactly one library release.

    Raises ``BindingError`` with ``operator_unknown`` when nothing matches and
    ``operator_ambiguous`` when several library releases publish the id.
    """
    table = bindings if bindings is not None else load_bindings(seed_root)
    candidates = list(table.get(operator_id) or ())
    scoped = candidates
    if library:
        scoped = [item for item in scoped if item.library == library]
    if library_version:
        scoped = [item for item in scoped if item.library_version == library_version]
    if not scoped:
        raise BindingError(
            "operator_unknown",
            f"operator {operator_id!r} is not published by the requested library release",
            operator=operator_id,
            library=library,
            library_version=library_version,
            candidates=[item.as_dict() for item in candidates],
        )
    if len(scoped) > 1:
        raise BindingError(
            "operator_ambiguous",
            f"operator {operator_id!r} is published by {len(scoped)} library releases; name the library",
            operator=operator_id,
            candidates=[item.as_dict() for item in scoped],
        )
    return scoped[0]


def _walk_nodes(graph: Graph, prefix: str = ""):
    for node in graph.nodes:
        yield prefix, node
        if node.route is not None:
            yield from _walk_nodes(node.route.graph, f"{prefix}{node.id}/")


def backfill_graph(
    graph: Graph | Mapping[str, Any],
    *,
    seed_root: Path | str | None = None,
    bindings: Mapping[str, list[OperatorBinding]] | None = None,
) -> tuple[Graph, list[str], list[str]]:
    """Fill missing bindings on a copy of ``graph``; never overwrite values.

    Returns ``(graph, backfilled_node_ids, unresolved_node_ids)``.  Nested route
    node ids are reported as ``route_id/node_id``.
    """
    if isinstance(graph, Graph):
        current = graph.model_copy(deep=True)
    elif isinstance(graph, Mapping):
        current = Graph.model_validate(graph)
    else:
        raise TypeError(f"expected Graph or mapping, got {type(graph).__name__}")
    table = bindings if bindings is not None else load_bindings(seed_root)
    backfilled: list[str] = []
    unresolved: list[str] = []
    for prefix, node in _walk_nodes(current):
        if node.kind != "operator":
            continue
        node_id = f"{prefix}{node.id}"
        if not node.operator:
            unresolved.append(node_id)
            continue
        if node.library and node.library_version:
            continue
        try:
            binding = resolve_operator_binding(
                node.operator,
                library=node.library or None,
                library_version=node.library_version or None,
                bindings=table,
            )
        except BindingError:
            unresolved.append(node_id)
            continue
        node.library = binding.library
        node.library_version = binding.library_version
        backfilled.append(node_id)
    return current, backfilled, unresolved


def validate_graph_bindings(
    graph: Graph | Mapping[str, Any],
    *,
    installed: Any = None,
    allow_version_mismatch: bool = False,
    seed_root: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Report every operator node's binding status.

    Each report is ``{"node_id", "status", "library", "library_version",
    "operator", "reasons", "override"}``.  Statuses: ``bound``, ``missing``,
    ``library_not_installed``, ``version_mismatch``, ``operator_unknown``,
    ``operator_ambiguous``.  With ``allow_version_mismatch`` a mismatched node
    is reported as ``bound`` with ``override: true`` and a reason.
    """
    if isinstance(graph, Graph):
        current = graph
    elif isinstance(graph, Mapping):
        current = Graph.model_validate(graph)
    else:
        raise TypeError(f"expected Graph or mapping, got {type(graph).__name__}")
    versions = installed_versions(installed, seed_root=seed_root)
    table = load_bindings(seed_root)
    if isinstance(installed, Mapping) and installed.get("packages"):
        table = {**table, **load_bindings(state=installed)}

    reports: list[dict[str, Any]] = []
    for prefix, node in _walk_nodes(current):
        if node.kind != "operator":
            continue
        node_id = f"{prefix}{node.id}"
        missing = [name for name in ("operator", "library", "library_version") if not getattr(node, name)]
        report: dict[str, Any] = {
            "node_id": node_id,
            "status": STATUS_BOUND,
            "library": node.library,
            "library_version": node.library_version,
            "operator": node.operator,
            "reasons": [],
            "override": False,
        }
        reasons: list[str] = report["reasons"]
        if missing:
            report["status"] = STATUS_MISSING
            reasons.extend(f"missing {name}" for name in missing)
            reports.append(report)
            continue
        available = versions.get(node.library or "", set())
        if not available:
            report["status"] = STATUS_LIBRARY_NOT_INSTALLED
            reasons.append(f"library {node.library} {node.library_version} is not installed")
            reports.append(report)
            continue
        if node.library_version not in available:
            reason = f"installed {node.library} versions are {sorted(available)}, node requests {node.library_version}"
            if not allow_version_mismatch:
                report["status"] = STATUS_VERSION_MISMATCH
                reasons.append(reason)
                reports.append(report)
                continue
            report["override"] = True
            reasons.append(f"version override: {reason}")
        try:
            resolve_operator_binding(
                node.operator or "",
                library=node.library,
                library_version=None if report["override"] else node.library_version,
                bindings=table,
            )
        except BindingError as error:
            report["status"] = STATUS_OPERATOR_AMBIGUOUS if error.code == "operator_ambiguous" else STATUS_OPERATOR_UNKNOWN
            reasons.append(str(error))
            reports.append(report)
            continue
        reports.append(report)
    return reports


def ensure_bindings_present(graph: Graph | Mapping[str, Any]) -> None:
    """Reject operator nodes that do not name library, version and operator."""
    if isinstance(graph, Graph):
        current = graph
    else:
        current = Graph.model_validate(graph)
    missing: list[dict[str, Any]] = []
    for prefix, node in _walk_nodes(current):
        if node.kind != "operator":
            continue
        absent = [name for name in ("operator", "library", "library_version") if not getattr(node, name)]
        if absent:
            missing.append({"node_id": f"{prefix}{node.id}", "missing": absent})
    if missing:
        raise BindingError(
            "graph_binding_required",
            "operator nodes must name their library, library version and operator",
            nodes=missing,
        )


def ensure_bindings_valid(
    graph: Graph | Mapping[str, Any],
    *,
    installed: Any = None,
    allow_version_mismatch: bool = False,
    seed_root: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Raise the protocol error for the first binding problem, else return reports."""
    reports = validate_graph_bindings(
        graph,
        installed=installed,
        allow_version_mismatch=allow_version_mismatch,
        seed_root=seed_root,
    )
    failing = [report for report in reports if report["status"] != STATUS_BOUND]
    if not failing:
        return reports
    first = failing[0]
    code = _STATUS_ERROR_CODE.get(first["status"], "graph_binding_required")
    raise BindingError(
        code,
        f"operator node {first['node_id']} cannot run: {'; '.join(first['reasons']) or first['status']}",
        nodes=[{"node_id": report["node_id"], "status": report["status"]} for report in failing],
        bindings=failing,
    )

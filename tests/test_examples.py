"""Bundled example graphs: expansion, digests, plans and opening."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from operonsi.examples._shared import union_entries
from operonsi.examples.build import build_examples
from operonsi.examples.service import (
    ExampleError,
    open_example,
    verify_example,
    verify_examples,
)
from operonsi.libraries.binding import backfill_graph, ensure_bindings_present
from operonsi.planning.graph_models import Graph
from operonsi.planning.graph_protocol import graph_sha256, validate_graph_document

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "library" / "seed"
ROUTES = SEED / "routes"
EXPECTED_EXAMPLES = 79
# The operator sidecar behind this route is currently malformed upstream; the
# builder records the failure instead of inventing plan entries.
KNOWN_PLAN_ERROR = "vhh-cdr-quantification"


def _write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    parent = tmp_path_factory.mktemp("examples-root")
    report = build_examples(root=SEED, output_root=parent / "examples")
    assert report["failures"] == []
    assert report["routes"] == EXPECTED_EXAMPLES
    return parent, report


def _example_ids(parent: Path) -> list[str]:
    return sorted(path.name for path in (parent / "examples").iterdir() if path.is_dir())


def _graph(parent: Path, example_id: str) -> tuple[dict, dict]:
    directory = parent / "examples" / example_id
    record = json.loads((directory / "example.json").read_text(encoding="utf-8"))
    document = json.loads((directory / "graph.json").read_text(encoding="utf-8"))
    return record, document


def _all_nodes(graph: dict):
    for node in graph.get("nodes", []):
        yield node
        for container in ("children", "branches", "lanes"):
            value = node.get(container)
            if isinstance(value, list):
                for child in value:
                    if isinstance(child, dict):
                        yield child


def _assert_acyclic(graph: dict) -> None:
    ids = [node["id"] for node in graph["nodes"]]
    assert len(ids) == len(set(ids))
    idset = set(ids)
    indegree = {node: 0 for node in ids}
    adjacency = {node: [] for node in ids}
    for edge in graph["edges"]:
        source, target = edge["source"], edge["target"]
        assert source in idset and target in idset
        assert source != target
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
    assert seen == len(ids), "graph contains a cycle"


def test_every_route_expands_to_a_whole_graph(built):
    parent, _ = built
    ids = _example_ids(parent)
    assert len(ids) == EXPECTED_EXAMPLES
    assert len([p for p in ROUTES.iterdir() if (p / "task.yaml").is_file()]) == EXPECTED_EXAMPLES
    for example_id in ids:
        record, document = _graph(parent, example_id)
        assert document["format"] == "operonsi.graph/1"
        assert record["graph_format"] == "operonsi.graph/1"
        graph = document["graph"]
        assert graph["nodes"], example_id
        assert not any(
            node.get("kind") == "route" or node.get("route") for node in _all_nodes(graph)
        ), f"route residue in {example_id}"
        assert record["node_count"] == len(graph["nodes"])
        assert record["edge_count"] == len(graph["edges"])
        _assert_acyclic(graph)
        for node in _all_nodes(graph):
            if node.get("kind") == "operator":
                assert node.get("operator")
                assert node.get("library") and node.get("library_version")
                assert "operator_version" not in node
                assert "route" not in node
            if node.get("kind") == "source":
                assert node.get("source", {}).get("path")


def test_digest_matches_document_and_verify(built):
    parent, _ = built
    for example_id in _example_ids(parent):
        record, document = _graph(parent, example_id)
        graph = validate_graph_document(document, require_digest=True)
        assert graph_sha256(graph) == record["graph_sha256"] == document["graph_sha256"]
    report = verify_examples(root=parent)
    assert report["checked"] == EXPECTED_EXAMPLES
    failed = {item["id"]: item["errors"] for item in report["examples"] if not item["ok"]}
    assert failed == {}


def test_verify_rejects_a_tampered_graph(built, tmp_path):
    parent, _ = built
    example_id = "assembly-ngx-qc"
    shutil.copytree(parent / "examples" / example_id, tmp_path / "examples" / example_id)
    path = tmp_path / "examples" / example_id / "graph.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["graph"]["nodes"][0]["source"]["path"] = "input/tampered.fastq"
    _write_json(path, document)
    result = verify_example(example_id, root=tmp_path)
    assert result["ok"] is False
    assert any("sha256" in error for error in result["errors"])

    shutil.copyfile(parent / "examples" / example_id / "graph.json", path)
    assert verify_example(example_id, root=tmp_path)["ok"] is True


def test_build_is_idempotent_and_leaves_routes_untouched(built):
    parent, first = built

    def snapshot() -> dict[str, str]:
        return {
            str(path.relative_to(ROUTES)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(ROUTES.rglob("*"))
            if path.is_file()
        }

    before = snapshot()
    records_before = {
        example_id: (parent / "examples" / example_id / "example.json").read_bytes()
        for example_id in _example_ids(parent)
    }
    second = build_examples(root=SEED, output_root=parent / "examples")
    assert second["failures"] == []
    assert second["routes"] == first["routes"] == EXPECTED_EXAMPLES
    assert all(item["written"] is False for item in second["built"])
    assert second["plan_entries"] == first["plan_entries"]
    assert snapshot() == before
    for example_id, payload in records_before.items():
        assert (parent / "examples" / example_id / "example.json").read_bytes() == payload


def test_open_returns_a_workflow_valid_graph_and_matching_plan(built):
    parent, _ = built
    for example_id in _example_ids(parent):
        opened = open_example(example_id, root=parent)
        assert opened["example"]["id"] == example_id
        assert opened["example"]["plan_scope"] == "example"
        assert opened["graph_format"] == "operonsi.graph/1"
        graph = validate_graph_document(opened["graph"], require_bindings=True)
        filled, _backfilled, unresolved = backfill_graph(graph)
        ensure_bindings_present(filled)
        assert not unresolved, example_id
        assert opened["graph_sha256"] == graph_sha256(Graph.model_validate(opened["graph"]))
        assert opened["parameters"] == (opened["graph"].get("params") or {})
        assert opened["plan"]["plan_id"] == opened["plan_id"] == opened["example"]["plan_id"]
        check = opened["plan_check"]
        assert check["ok"] is True, check
        assert check["entries"] == len(opened["plan"]["entries"])
        operators = sorted(
            {
                node["operator"]
                for node in _all_nodes(opened["graph"])
                if node.get("kind") == "operator"
            }
        )
        entries, missing = union_entries(operators)
        assert missing == []
        if example_id != KNOWN_PLAN_ERROR:
            assert opened["plan"]["entries"] == entries

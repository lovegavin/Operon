"""Focused tests for the graph/1 document store (task: 0.0.0 graphs)."""

from __future__ import annotations

import hashlib
import json

import pytest

from operon.assets import requirements as asset_requirements
from operon.graphs import store as graph_store


def graph_document(**overrides: object) -> dict:
    document: dict = {
        "graph_id": "demo",
        "name": "Demo graph",
        "nodes": [
            {
                "id": "load",
                "operator": {
                    "library": {"name": "demo", "version": "1.0.0"},
                    "operator": "demo.load",
                },
                "params": {},
            },
            {
                "id": "write",
                "operator": {
                    "library": {"name": "demo", "version": "1.0.0"},
                    "operator": "demo.write",
                },
                "params": {"format": "json"},
                "limits": {"seconds": 60, "memory_mb": 512},
            },
        ],
        "edges": [{"from": "load", "to": "write", "to_input": "rows"}],
        "requirements": [
            {
                "id": "table",
                "kind": "file",
                "mount": "table.csv",
                "required": True,
                "selector": {"path_hint": "input/table.csv", "format": "csv"},
            }
        ],
    }
    document.update(overrides)
    return document


def test_save_assigns_immutable_revisions(tmp_path: pytest.TempPathFactory) -> None:
    data = tmp_path / "data"
    first = graph_store.save_graph(data, graph_document(), created_by="alice")

    assert first["revision"] == 1
    assert first["graph_id"] == "demo"
    assert len(first["graph_sha256"]) == 64
    stored_path = tmp_path / "data" / "graphs" / "demo" / "1.json"
    assert first["path"] == str(stored_path)

    stored = json.loads(stored_path.read_text(encoding="utf-8"))
    assert stored["schema"] == "graph/1"
    assert stored["graph_sha256"] == first["graph_sha256"]
    assert stored["created_by"] == "alice"
    assert stored["revision"] == 1

    second = graph_store.save_graph(data, graph_document(name="Demo v2"))
    assert second["revision"] == 2
    assert second["graph_sha256"] != first["graph_sha256"]
    assert (tmp_path / "data" / "graphs" / "demo" / "2.json").is_file()

    assert graph_store.load_graph(data, "demo", 1)["name"] == "Demo graph"
    latest = graph_store.load_graph(data, "demo")
    assert latest["revision"] == 2
    assert latest["name"] == "Demo v2"

    entries = graph_store.list_graphs(data)
    assert [entry["graph_id"] for entry in entries] == ["demo"]
    assert entries[0]["revisions"] == [1, 2]
    assert entries[0]["latest_revision"] == 2
    index = json.loads(
        (tmp_path / "data" / "graphs" / "index.json").read_text(encoding="utf-8")
    )
    assert index["schema"] == "graph-index/1"
    assert index["graphs"][0]["graph_id"] == "demo"


def test_recorded_digest_recomputes_from_the_document(tmp_path) -> None:
    data = tmp_path / "data"
    record = graph_store.save_graph(data, graph_document())

    assert record["graph_sha256"] == graph_store.graph_sha256(record["document"])
    public = graph_store.canonical_graph(record["document"])
    assert record["graph_sha256"] == hashlib.sha256(public).hexdigest()

    loaded = graph_store.load_graph(data, "demo")
    assert loaded["graph_sha256"] == graph_store.graph_sha256(loaded)

    # A second save must never rewrite revision 1.
    graph_store.save_graph(data, graph_document(name="Demo v2"))
    assert graph_store.load_graph(data, "demo", 1)["name"] == "Demo graph"


def test_graph_reference_parsing() -> None:
    assert graph_store.parse_graph_ref("demo") == ("demo", None)
    assert graph_store.parse_graph_ref("demo@2") == ("demo", 2)
    with pytest.raises(graph_store.GraphError) as info:
        graph_store.parse_graph_ref("../demo")
    assert info.value.code == "graph_invalid"


@pytest.mark.parametrize(
    "overrides",
    [
        {"nodes": [{"id": "load", "operator": {"library": {"name": "demo", "version": "1.0.0"}, "operator": "demo.load"}, "params": []}]},
        {"nodes": [{"id": "load", "operator": {"library": {"name": "demo", "version": "1.0.0"}, "operator": "other.load"}, "params": {}}]},
        {"nodes": [{"id": "load", "operator": {"operator": "demo.load"}, "params": {}}]},
        {"edges": [{"from": "asset:missing", "to": "write", "to_input": "rows"}]},
        {"nodes": []},
    ],
)
def test_bad_graphs_are_rejected(tmp_path, overrides) -> None:
    with pytest.raises(graph_store.GraphError) as info:
        graph_store.save_graph(tmp_path / "data", graph_document(**overrides))
    assert info.value.code in {"graph_invalid", "graph_cycle"}
    assert not (tmp_path / "data" / "graphs" / "demo").exists()


def test_edges_must_stay_acyclic(tmp_path) -> None:
    document = graph_document()
    document["edges"] = [
        {"from": "load", "to": "write", "to_input": "rows"},
        {"from": "write", "to": "load", "to_input": "other"},
    ]
    with pytest.raises(graph_store.GraphError) as info:
        graph_store.save_graph(tmp_path / "data", document)
    assert info.value.code == "graph_cycle"


def test_delete_removes_every_revision(tmp_path) -> None:
    data = tmp_path / "data"
    graph_store.save_graph(data, graph_document())
    graph_store.save_graph(data, graph_document(name="Demo v2"))

    deleted = graph_store.delete_graph(data, "demo")
    assert deleted["deleted"] is True
    assert deleted["revisions"] == [1, 2]
    assert graph_store.list_graphs(data) == []
    assert not (tmp_path / "data" / "graphs" / "demo").exists()

    with pytest.raises(graph_store.GraphError) as info:
        graph_store.delete_graph(data, "demo")
    assert info.value.code == "graph_not_found"

    with pytest.raises(graph_store.GraphError) as info:
        graph_store.load_graph(data, "missing")
    assert info.value.code == "graph_not_found"


def test_graph_requirements_convert_to_asset_requirements(tmp_path) -> None:
    document = graph_document()
    requirements = asset_requirements.from_graph_requirements(document)

    assert requirements["schema"] == "asset-requirements/1"
    assert [entry["id"] for entry in requirements["requirements"]] == ["table"]
    assert asset_requirements.validate(requirements) == requirements
    assert asset_requirements.sha256(requirements) == hashlib.sha256(
        asset_requirements.canonical(requirements)
    ).hexdigest()

    data = tmp_path / "data"
    graph_store.save_graph(data, document)
    loaded = graph_store.load_graph(data, "demo")
    assert asset_requirements.from_graph_requirements(loaded) == requirements


def test_layout_positions_are_validated_and_persisted(tmp_path) -> None:
    document = graph_document()
    document["layout"] = {
        "nodes": {"load": {"x": 120, "y": 80}, "write": {"x": 420, "y": 80}}
    }
    record = graph_store.save_graph(tmp_path, document)
    assert record["revision"] == 1
    loaded = graph_store.load_graph(tmp_path, "demo")
    assert loaded["layout"]["nodes"]["write"] == {"x": 420.0, "y": 80.0}
    assert loaded["layout"]["nodes"]["load"] == {"x": 120.0, "y": 80.0}

    unknown = graph_document()
    unknown["layout"] = {"nodes": {"missing": {"x": 1, "y": 2}}}
    with pytest.raises(graph_store.GraphError) as error:
        graph_store.save_graph(tmp_path, unknown)
    assert error.value.code == "graph_invalid"

    non_numeric = graph_document()
    non_numeric["layout"] = {"nodes": {"load": {"x": "left", "y": 0}}}
    with pytest.raises(graph_store.GraphError) as error:
        graph_store.save_graph(tmp_path, non_numeric)
    assert error.value.code == "graph_invalid"

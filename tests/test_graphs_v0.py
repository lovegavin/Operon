"""Read-only graph/1 history. Current graphs follow docs/protocol/graph.md."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from legacy_graph_fixture import seed_graph
from operonsi import history_files
from operonsi.assets import requirements as asset_requirements
from operonsi.graphs import store as graph_store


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


def _snapshot(directory):
    return {path: (path.lstat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
            for path in directory.rglob("*")}


def _missing(data, revision=None):
    with pytest.raises(graph_store.GraphError) as exc:
        graph_store.load_graph(data, "demo", revision)
    assert exc.value.to_dict() == {"code": "graph_not_found", "message": "No such graph history"}


def test_existing_serialized_record_without_index_or_library(tmp_path):
    # Independent of seed_graph and the normalizer under test.
    record = {
        "schema": "graph/1", "graph_id": "cost", "name": "金额", "edges": [],
        "nodes": [{"id": "sum", "params": {"value": 9.75},
                   "operator": {"library": {"name": "past", "version": "1.2.3"}, "operator": "past.sum"}}],
        "revision": 3, "created_by": "alice", "created_at": "2025-04-05T11:58:20Z",
    }
    encoded = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    record["graph_sha256"] = hashlib.sha256(encoded).hexdigest()
    path = tmp_path / "graphs" / "cost" / "3.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(record), encoding="utf-8")
    assert graph_store.load_graph(tmp_path, "cost", 3) == record
    assert graph_store.list_graphs(tmp_path)[0]["revisions"] == [3]


def test_empty_history_has_no_public_writer_and_no_side_effects(tmp_path):
    data = tmp_path / "data"
    assert not hasattr(graph_store, "save_graph")
    assert not hasattr(graph_store, "delete_graph")
    assert graph_store.list_graphs(data) == []
    _missing(data)
    assert not data.exists()


@pytest.mark.parametrize("index", ["absent", "corrupt", "forged", "directory"])
def test_exact_history_never_reads_or_repairs_an_index(tmp_path, index):
    data = tmp_path / "data"
    first = seed_graph(data, graph_document(), created_by="alice")
    second = seed_graph(data, graph_document(name="Demo v2"), created_by="alice")
    path = data / "graphs" / "index.json"
    if index == "corrupt":
        path.write_bytes(b"bad")
    elif index == "forged":
        row = {"graph_id": "demo", "revisions": [1, 2], "latest_revision": 2, "created_by": "bob",
               "name": "private text", "unexpected": "secret"}
        path.write_text(json.dumps({"schema": "graph-index/1", "graphs": [row]}), encoding="utf-8")
    elif index == "directory":
        path.mkdir()
    before = _snapshot(data)
    for entry in (first, second):
        loaded = graph_store.load_graph(data, "demo", entry["revision"])
        assert loaded == entry["document"]
        assert loaded["graph_sha256"] == hashlib.sha256(graph_store.canonical_graph(loaded)).hexdigest()
    assert graph_store.load_graph(data, "demo") == second["document"]
    _missing(data, 3)
    assert graph_store.list_graphs(data) == [{
        "graph_id": "demo", "name": "Demo v2", "latest_revision": 2, "revisions": [1, 2],
        "graph_sha256": second["graph_sha256"], "updated_at": second["document"]["created_at"],
        "created_by": "alice", "node_count": 2, "edge_count": 1,
    }]
    assert _snapshot(data) == before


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
def test_bad_graphs_are_rejected(overrides) -> None:
    with pytest.raises(graph_store.GraphError) as info:
        graph_store.validate_graph_document(graph_document(**overrides))
    assert info.value.code in {"graph_invalid", "graph_cycle"}


def test_edges_must_stay_acyclic() -> None:
    document = graph_document()
    document["edges"] = [
        {"from": "load", "to": "write", "to_input": "rows"},
        {"from": "write", "to": "load", "to_input": "other"},
    ]
    with pytest.raises(graph_store.GraphError) as info:
        graph_store.validate_graph_document(document)
    assert info.value.code == "graph_cycle"


def test_graph_requirements_convert_to_asset_requirements(tmp_path) -> None:
    document = graph_document()
    requirements = asset_requirements.from_graph_requirements(document)

    assert requirements["schema"] == "asset-requirements"
    assert [entry["id"] for entry in requirements["requirements"]] == ["table"]
    assert asset_requirements.validate(requirements) == requirements
    assert asset_requirements.sha256(requirements) == hashlib.sha256(
        asset_requirements.canonical(requirements)
    ).hexdigest()

    data = tmp_path / "data"
    seed_graph(data, document)
    loaded = graph_store.load_graph(data, "demo")
    assert asset_requirements.from_graph_requirements(loaded) == requirements


def test_layout_positions_are_validated_and_persisted(tmp_path) -> None:
    document = graph_document()
    document["layout"] = {
        "nodes": {"load": {"x": 120, "y": 80}, "write": {"x": 420, "y": 80}}
    }
    record = seed_graph(tmp_path, document)
    assert record["revision"] == 1
    loaded = graph_store.load_graph(tmp_path, "demo")
    assert loaded["layout"]["nodes"]["write"] == {"x": 420.0, "y": 80.0}
    assert loaded["layout"]["nodes"]["load"] == {"x": 120.0, "y": 80.0}

    unknown = graph_document()
    unknown["layout"] = {"nodes": {"missing": {"x": 1, "y": 2}}}
    with pytest.raises(graph_store.GraphError) as error:
        graph_store.validate_graph_document(unknown)
    assert error.value.code == "graph_invalid"

    non_numeric = graph_document()
    non_numeric["layout"] = {"nodes": {"load": {"x": "left", "y": 0}}}
    with pytest.raises(graph_store.GraphError) as error:
        graph_store.validate_graph_document(non_numeric)
    assert error.value.code == "graph_invalid"


@pytest.mark.parametrize("value", [None, 1, "", "../demo", "demo@²", "demo@01", "demo@0", "demo@" + "9" * 5000],
                         ids=["missing", "integer", "blank", "escape", "unicode", "alias", "zero", "huge"])
def test_invalid_references_never_reach_the_filesystem(value):
    with pytest.raises(graph_store.GraphError) as e:
        graph_store.parse_graph_ref(value)
    assert e.value.code == "graph_invalid"


@pytest.mark.parametrize("revision", [True, False, 0, -1, 1.0, "1", 10**19])
def test_invalid_revision_never_coerced_to_an_existing_one(tmp_path, revision):
    seed_graph(tmp_path, graph_document())
    with pytest.raises(graph_store.GraphError) as e:
        graph_store.load_graph(tmp_path, "demo", revision)
    assert e.value.code == "graph_invalid"


@pytest.mark.parametrize("first,second", [("alice", "bob"), ("", "bob"), ("alice", ""), ("Alice", "alice")])
def test_disagreeing_creators_invalidate_the_whole_graph_only(tmp_path, first, second):
    seed_graph(tmp_path, graph_document(), created_by=first)
    seed_graph(tmp_path, graph_document(), created_by=second)
    seed_graph(tmp_path, graph_document(graph_id="other"), created_by="bob")
    before = _snapshot(tmp_path)
    for revision in (None, 1, 2):
        _missing(tmp_path, revision)
    assert [row["graph_id"] for row in graph_store.list_graphs(tmp_path)] == ["other"]
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize("fields", [
    {"schema": "graph/2"}, {"graph_id": "another"}, {"revision": True}, {"revision": 1.0}, {"revision": 9},
    {"created_by": None}, {"created_by": "alice "}, {"created_by": {"account": "alice"}},
    {"created_at": "2026-02-31T00:00:00Z"}, {"created_at": "2026-01-01"}, {"created_at": True},
    {"edges": [{"from": "load", "to": "load", "to_input": "rows"}]}, {"nodes": []},
    {"name": " "}, {"name": "noncanonical "}, {"extra": "private field"}, {"requirements": False},
])
def test_digest_alone_does_not_establish_record_identity(tmp_path, fields):
    data = seed_graph(tmp_path, graph_document(), created_by="alice")
    record = {**data["document"], **fields}
    record["graph_sha256"] = graph_store.graph_sha256(record)
    Path(data["path"]).write_text(json.dumps(record), encoding="utf-8")
    _missing(tmp_path)
    assert graph_store.list_graphs(tmp_path) == []


@pytest.mark.parametrize("bad_revision", [1, 2])
@pytest.mark.parametrize("damage", ["digest", "tamper", "encoding", "oversized", "duplicate", "nonfinite", "deep",
                                    "missing_creator", "noncanonical_name"])
def test_never_fall_back_or_expose_a_partial_record(tmp_path, bad_revision, damage):
    entries = [seed_graph(tmp_path, graph_document(), created_by="alice") for _ in range(2)]
    path = Path(entries[bad_revision - 1]["path"])
    raw = path.read_bytes()
    if damage == "oversized":
        with path.open("ab") as file:
            file.truncate(history_files.MAX_BYTES + 1)
    elif damage == "noncanonical_name":
        path.rename(path.with_name("0" + path.name))
    elif damage == "missing_creator":
        body = entries[bad_revision - 1]["document"]
        body.pop("created_by")
        body["graph_sha256"] = graph_store.graph_sha256(body)
        path.write_text(json.dumps(body), encoding="utf-8")
    else:
        path.write_bytes({
            "encoding": b"\xff",
            "deep": b'{"deep":' * 2000 + b'{}' + b'}' * 2000,
            "nonfinite": raw.replace(b'"params": {}', b'"params": {"value": 1e9999}'),
            "duplicate": b'{"created_by":"bob",' + raw[1:],
            "digest": raw.replace(b'"graph_sha256": "', b'"graph_sha256": "a'),
            "tamper": raw.replace(b'"alice"', b'"bob"'),
        }[damage])
    _missing(tmp_path)
    _missing(tmp_path, 3 - bad_revision)
    assert graph_store.list_graphs(tmp_path) == []


@pytest.mark.parametrize("link", ["data", "graphs", "graph", "file", "hardlink"])
def test_history_never_follows_links(tmp_path, link):
    data = tmp_path / "data"
    path = Path(seed_graph(data, graph_document())["path"])
    source = {"graph": path.parent, "data": data, "graphs": data / "graphs"}.get(link, path)
    outside = tmp_path / "outside"
    if link == "hardlink":
        outside.hardlink_to(source)
    else:
        source.rename(outside)
        if os.name == "nt" and outside.is_dir():
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(source), str(outside)],
                           check=True, capture_output=True)
        elif os.name == "nt":
            try:
                source.symlink_to(outside)
            except OSError:
                pytest.skip("Creating a file symlink needs Developer Mode or privilege on Windows")
        else:
            source.symlink_to(outside, target_is_directory=outside.is_dir())
    _missing(data)
    assert graph_store.list_graphs(data) == []


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX filesystem")
def test_named_pipe_rejected_before_read(tmp_path):
    path = Path(seed_graph(tmp_path, graph_document())["path"])
    path.unlink()
    os.mkfifo(path)
    _missing(tmp_path)
    assert graph_store.list_graphs(tmp_path) == []


@pytest.mark.parametrize("component", ["file", "graph", "graphs"])
def test_replacement_during_a_read_never_changes_ownership(tmp_path, monkeypatch, component):
    data = tmp_path / "data"
    path = Path(seed_graph(data, graph_document(), created_by="alice")["path"])
    other = Path(seed_graph(tmp_path / "other", graph_document(), created_by="bob")["path"])
    source, replacement = {
        "file": (path, other), "graph": (path.parent, other.parent), "graphs": (path.parents[1], other.parents[1])
    }[component]
    original = history_files._open
    attempts = []

    def change(file, parent, *, folder):
        if not folder:
            attempts.append(file)
            source.rename(tmp_path / "original")
            replacement.rename(source)
        return original(file, parent, folder=folder)

    monkeypatch.setattr(history_files, "_open", change)
    _missing(data)
    assert attempts == [path]


def test_same_filename_replacement_between_revisions_is_detected(tmp_path, monkeypatch):
    first = Path(seed_graph(tmp_path, graph_document(), created_by="alice")["path"])
    seed_graph(tmp_path, graph_document(), created_by="alice")
    other = Path(seed_graph(tmp_path / "other", graph_document(), created_by="bob")["path"])
    read = history_files.read_text
    attempts = []

    def replace(folder, fd, name):
        if name == "2.json":
            attempts.append(name)
            other.replace(first)
        return read(folder, fd, name)

    monkeypatch.setattr(history_files, "read_text", replace)
    _missing(tmp_path, 1)
    assert attempts == ["2.json"]
    monkeypatch.undo()
    if other.exists():
        assert os.name == "nt"
    else:
        assert graph_store.list_graphs(tmp_path) == []

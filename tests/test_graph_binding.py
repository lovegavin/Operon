"""Graph binding contract: library + library version + operator per node.

Operators have no independent version: the version belongs to the library
release that publishes them (like a Python function inside a package).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from operonsi.libraries.binding import (
    BindingError,
    backfill_graph,
    ensure_bindings_present,
    ensure_bindings_valid,
    load_bindings,
    resolve_operator_binding,
    validate_graph_bindings,
)
from operonsi.planning.graph_models import Graph
from operonsi.planning.graph_protocol import (
    GraphProtocolError,
    canonical_json,
    graph_sha256,
    upgrade_document,
    validate_graph_document,
)
from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]
OPERATOR = "acf"  # published by operonsi-core 1.0.0, unique in the bundled seed


def seed_manifest(root: Path, packages: list[dict]) -> Path:
    target = root / "operonsi" / "builtin_packages.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"protocol_version": 1, "packages": packages}), encoding="utf-8")
    return root


def package(name: str, version: str, operators: list[str]) -> dict:
    return {
        "name": name,
        "title": name,
        "version": version,
        "origin": "test",
        "descriptors": [{"id": operator, "kind": "operator"} for operator in operators],
    }


def graph(operator: str = OPERATOR, *, library: str | None = None,
          library_version: str | None = None) -> dict:
    node = {
        "id": "op",
        "kind": "operator",
        "operator": operator,
        "position": {"x": 10, "y": 10},
        "params": {},
    }
    if library is not None:
        node["library"] = library
    if library_version is not None:
        node["library_version"] = library_version
    return {"schema_version": 2, "name": "binding", "nodes": [node], "edges": []}


def test_binding_is_library_plus_version_plus_operator():
    parsed = Graph.model_validate(graph(library="operonsi-core", library_version="1.0.0"))
    node = parsed.nodes[0]
    assert (node.library, node.library_version, node.operator) == ("operonsi-core", "1.0.0", OPERATOR)
    assert "operator_version" not in Graph.model_validate(parsed.model_dump()).nodes[0].model_dump()


def test_resolve_operator_binding_unique_and_unknown():
    table = load_bindings()
    assert table, "bundled seed manifest must publish operators"
    assert len(table) == 1079
    binding = resolve_operator_binding(OPERATOR, bindings=table)
    assert binding.library == "operonsi-core" and binding.library_version == "1.0.0"
    with pytest.raises(BindingError) as caught:
        resolve_operator_binding("not_a_real_operator", bindings=table)
    assert caught.value.code == "operator_unknown"


def test_same_operator_in_two_libraries_is_ambiguous(tmp_path):
    seed_manifest(tmp_path, [
        package("library-a", "1.0.0", ["shared"]),
        package("library-b", "2.0.0", ["shared"]),
    ])
    table = load_bindings(tmp_path)
    assert len(table["shared"]) == 2
    with pytest.raises(BindingError) as caught:
        resolve_operator_binding("shared", bindings=table)
    assert caught.value.code == "operator_ambiguous"
    candidates = {(item["library"], item["library_version"]) for item in caught.value.details["candidates"]}
    assert candidates == {("library-a", "1.0.0"), ("library-b", "2.0.0")}
    # Naming the library disambiguates the same operator id.
    assert resolve_operator_binding("shared", library="library-b", bindings=table).library_version == "2.0.0"


def test_duplicate_operator_in_one_library_release_is_rejected(tmp_path):
    seed_manifest(tmp_path, [package("library-a", "1.0.0", ["twice", "twice"])])
    with pytest.raises(BindingError) as caught:
        load_bindings(tmp_path)
    assert caught.value.code == "duplicate_operator_in_library"


def test_backfill_fills_missing_but_never_overwrites(tmp_path):
    seed_manifest(tmp_path, [
        package("library-a", "1.0.0", ["shared", "only_a"]),
        package("library-b", "2.0.0", ["shared"]),
    ])
    table = load_bindings(tmp_path)
    filled, backfilled, unresolved = backfill_graph(graph("only_a"), bindings=table)
    assert backfilled == ["op"] and unresolved == []
    assert (filled.nodes[0].library, filled.nodes[0].library_version) == ("library-a", "1.0.0")

    kept = graph("only_a", library="pinned", library_version="9.9.9")
    unchanged, backfilled, unresolved = backfill_graph(kept, bindings=table)
    assert backfilled == [] and unresolved == []
    assert (unchanged.nodes[0].library, unchanged.nodes[0].library_version) == ("pinned", "9.9.9")

    ambiguous, backfilled, unresolved = backfill_graph(graph("shared"), bindings=table)
    assert backfilled == [] and unresolved == ["op"]
    assert ambiguous.nodes[0].library is None


def test_validate_reports_installed_and_version_status():
    bound = graph(library="operonsi-core", library_version="1.0.0")
    assert validate_graph_bindings(bound, installed={"operonsi-core": "1.0.0"})[0]["status"] == "bound"
    assert validate_graph_bindings(bound, installed={})[0]["status"] == "library_not_installed"

    mismatch = validate_graph_bindings(bound, installed={"operonsi-core": "2.0.0"})[0]
    assert mismatch["status"] == "version_mismatch" and mismatch["override"] is False

    overridden = validate_graph_bindings(bound, installed={"operonsi-core": "2.0.0"},
                                         allow_version_mismatch=True)[0]
    assert overridden["status"] == "bound" and overridden["override"] is True

    unbound = validate_graph_bindings(graph(), installed={"operonsi-core": "1.0.0"})[0]
    assert unbound["status"] == "missing"
    assert "missing library" in " ".join(unbound["reasons"])


def test_run_gate_raises_typed_errors():
    with pytest.raises(BindingError) as caught:
        ensure_bindings_present(graph())
    assert caught.value.code == "graph_binding_required"
    assert caught.value.node_ids == ["op"]

    with pytest.raises(BindingError) as caught:
        ensure_bindings_valid(graph(library="operonsi-core", library_version="1.0.0"), installed={})
    assert caught.value.code == "library_not_installed"

    with pytest.raises(BindingError) as caught:
        ensure_bindings_valid(graph(library="operonsi-core", library_version="2.0.0"),
                              installed={"operonsi-core": "1.0.0"})
    assert caught.value.code == "library_version_mismatch"

    reports = ensure_bindings_valid(graph(library="operonsi-core", library_version="2.0.0"),
                                    installed={"operonsi-core": "1.0.0"}, allow_version_mismatch=True)
    assert reports[0]["override"] is True


def test_protocol_digest_ignores_layout_and_covers_semantics():
    plain = Graph.model_validate(graph(library="operonsi-core", library_version="1.0.0"))
    moved = plain.model_copy(deep=True)
    moved.nodes[0].position.x = 999
    moved.nodes[0].title = "moved"
    assert graph_sha256(moved) == graph_sha256(plain)

    renamed = plain.model_copy(deep=True)
    renamed.name = "different"
    assert graph_sha256(renamed) != graph_sha256(plain)
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_protocol_document_round_trip_and_digest_mismatch():
    bound = Graph.model_validate({**graph(library="operonsi-core", library_version="1.0.0"),
                                  "schema_version": 3})
    document = upgrade_document(bound)
    assert document["format"] == "operonsi.graph/1"
    assert document["graph_sha256"] == graph_sha256(bound)
    assert validate_graph_document(document, installed={"operonsi-core": "1.0.0"}) == bound

    document["graph"]["base_dir"] = "tampered"
    with pytest.raises(GraphProtocolError) as caught:
        validate_graph_document(document)
    assert caught.value.code == "graph_digest_mismatch"


@pytest.fixture(scope="module")
def desktop(tmp_path_factory):
    root = tmp_path_factory.mktemp("binding-app")
    app = create_app(Settings(root, root / "studio", ROOT / "frontend/dist",
                              testing=True, code_root=ROOT, desktop=True))
    client = TestClient(app)
    client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]
    return client, client.get("/api/bootstrap").json()


def test_save_rejects_unresolvable_operator(desktop):
    client, data = desktop
    legacy = copy.deepcopy(data["demo"])
    operators = [node for node in legacy["nodes"] if node["kind"] == "operator"]
    assert operators, "bootstrap demo graph must contain an operator node"
    operators[0]["operator"] = "operator_that_no_library_publishes"
    operators[0].pop("library", None)
    operators[0].pop("library_version", None)

    response = client.post("/api/workflows/save", json={"graph": legacy})
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "graph_binding_required"
    assert body["details"]["nodes"][0]["node_id"] == operators[0]["id"]


def test_legacy_save_backfills_and_get_persists_fields(desktop):
    client, _data = desktop
    response = client.post("/api/workflows/save", json={"graph": graph(OPERATOR)})
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["bindings_backfilled"] == ["op"]

    loaded = client.get(f"/api/workflows/{saved['id']}")
    assert loaded.status_code == 200, loaded.text
    node = loaded.json()["graph"]["nodes"][0]
    assert (node["library"], node["library_version"], node["operator"]) == ("operonsi-core", "1.0.0", OPERATOR)


def test_get_backfills_legacy_graph_and_annotates(desktop, monkeypatch):
    client, _data = desktop
    legacy = {"id": "route_0123456789ab", "version": 1, "updated_at": "2026-12-11T00:00:00Z",
              "graph": graph(OPERATOR)}
    service = client.app.state.service
    monkeypatch.setattr(service.routes, "get", lambda key: legacy)

    response = client.get("/api/workflows/route_0123456789ab")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bindings_backfilled"] == ["op"]
    assert "bindings_unresolved" not in body
    assert body["graph"]["nodes"][0]["library"] == "operonsi-core"
    assert body["graph"]["nodes"][0]["library_version"] == "1.0.0"

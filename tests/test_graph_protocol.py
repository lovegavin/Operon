"""operon.graph/1 protocol: schema, digest and version compatibility."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from operon.planning.graph_models import Graph
from operon.planning.graph_protocol import (
    GraphProtocolError,
    protocol_document,
    upgrade_document,
    validate_graph_document,
)

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "docs/design/protocols/graph-v1.schema.json").read_text(encoding="utf-8"))


def graph(**overrides) -> Graph:
    payload = {
        "schema_version": 2,
        "name": "protocol-demo",
        "nodes": [
            {"id": "q", "kind": "operator", "operator": "acf",
             "position": {"x": 10, "y": 20}, "params": {"threads": 2}},
            {"id": "i", "kind": "source", "position": {"x": 0, "y": 0},
             "source": {"reader": "fastq", "path": "/tmp/a.fq"}},
        ],
        "edges": [],
    }
    payload.update(overrides)
    return Graph.model_validate(payload)


def test_documented_schema_accepts_envelope_and_bare_graph() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    upgraded = upgrade_document(graph().model_dump(mode="json"))
    envelope = protocol_document(Graph.model_validate(upgraded["graph"]))
    validator = jsonschema.Draft202012Validator(SCHEMA)
    assert list(validator.iter_errors(envelope)) == []
    assert list(validator.iter_errors(envelope["graph"])) == []
    assert len(envelope["graph_sha256"]) == 64
    assert all(ch in "0123456789abcdef" for ch in envelope["graph_sha256"])


def test_envelope_digest_is_recomputed_and_tamper_is_rejected() -> None:
    document = protocol_document(Graph.model_validate(upgrade_document(graph())["graph"]))
    parsed = validate_graph_document(document)
    assert parsed.schema_version == 3
    bad = dict(document, graph_sha256="0" * 64)
    with pytest.raises(GraphProtocolError) as excinfo:
        validate_graph_document(bad)
    assert excinfo.value.code == "graph_digest_mismatch"


def test_v3_operator_without_binding_is_rejected() -> None:
    legacy = graph().model_dump(mode="json")
    legacy["schema_version"] = 3
    with pytest.raises(GraphProtocolError) as excinfo:
        validate_graph_document(legacy)
    assert excinfo.value.code == "graph_binding_required"


def test_v2_is_readable_and_upgrade_adds_bindings() -> None:
    upgraded = upgrade_document(graph().model_dump(mode="json"))
    node = upgraded["graph"]["nodes"][0]
    assert upgraded["graph"]["schema_version"] == 3
    assert node["library"] == "operon-core"
    assert node["library_version"] == "1.0.0"


def test_digest_ignores_presentation_and_tracks_params() -> None:
    first = Graph.model_validate(upgrade_document(graph())["graph"])
    moved = first.model_copy(deep=True)
    moved.nodes[0].position = moved.nodes[0].position.model_copy(update={"x": 999, "y": 999})
    moved.nodes[0].title = "renamed"
    assert protocol_document(first)["graph_sha256"] == protocol_document(moved)["graph_sha256"]
    changed = first.model_copy(deep=True)
    changed.nodes[0].params = {"threads": 8}
    assert protocol_document(first)["graph_sha256"] != protocol_document(changed)["graph_sha256"]

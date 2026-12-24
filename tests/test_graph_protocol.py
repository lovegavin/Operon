"""Persist and freeze exact revisions per docs/protocol/graph.md."""

from copy import deepcopy
import hashlib
import json

import pytest

from operon import analysis
from operon.capsules import frozen


@pytest.fixture
def workspace(tmp_path):
    return analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"})


def graph():
    return analysis._group_graph("门店", "净额")


def save(workspace, document, **kwargs):
    return workspace.save(json.dumps(document, ensure_ascii=False), **kwargs)


def test_saved_graph_is_the_complete_canonical_revision(workspace):
    original = graph()
    saved = save(workspace, original, create_only=True)
    revision = saved["revision"]
    raw = (workspace.graphs / (revision + ".json")).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == revision
    assert json.loads(raw) == original == saved["graph"]
    original["nodes"].reverse()
    assert save(workspace, original, base_revision=revision) == saved
    assert workspace.show(revision) == saved


def test_graph_digest_is_recomputed_and_tamper_is_rejected_before_build(workspace):
    first = save(workspace, graph())
    changed = graph()
    changed["nodes"][0]["params"]["value"] = "含税金额"
    second = save(workspace, changed, base_revision=first["revision"])
    path = workspace.graphs / (first["revision"] + ".json")
    path.write_bytes((workspace.graphs / (second["revision"] + ".json")).read_bytes())
    for action in (workspace.show, lambda revision: workspace.build(revision, '{"csv":"data"}')):
        with pytest.raises(analysis.AnalysisError) as error:
            action(first["revision"])
        assert error.value.code == "integrity_error"
    assert not workspace.capsules.exists()
    assert workspace.show(second["revision"]) == second


@pytest.mark.parametrize("binding", [
    {"name": "table.group"},
    {"name": "table.group", "library_version": "1.0.0"},
    {"name": "table.group", "version": "latest"},
    {"name": "table.group", "version": "1.0.0", "library": "tables"},
    "table.group",
])
def test_unbound_or_library_bound_nodes_are_rejected(workspace, binding):
    document = graph()
    document["nodes"][0]["operator"] = binding
    with pytest.raises(analysis.AnalysisError) as error:
        save(workspace, document)
    assert error.value.code == "invalid_graph"
    assert not workspace.graphs.exists()


@pytest.mark.parametrize("extra", [
    {"schema_version": 2}, {"schema_version": 3}, {"protocol": "graph/1"},
    {"slot": "local"}, {"interpreter": "auto"}, {"source": "pass"},
    {"environment": {}}, {"assets": []}, {"runs": []},
])
def test_graph_cannot_choose_a_protocol_or_embed_runtime_state(workspace, extra):
    with pytest.raises(analysis.AnalysisError) as error:
        save(workspace, {**graph(), **extra})
    assert error.value.code == "invalid_graph"
    assert not workspace.graphs.exists()


def test_changed_parameters_get_their_own_revision_and_freeze_only_the_selected_graph(workspace):
    original = graph()
    first = save(workspace, original)
    changed = deepcopy(original)
    changed["nodes"][0]["params"]["value"] = "含税金额"
    latest = save(workspace, changed, base_revision=first["revision"])
    assert latest["revision"] != first["revision"]
    data = {"csv": "门店,净额,含税金额\r\n东,10,12\r\n"}
    capsules = set()
    for selected, expected in [(first, 10), (latest, 12)]:
        built = workspace.build(selected["revision"], json.dumps(data))
        capsule = built["capsule_id"]
        capsules.add(capsule)
        path = workspace.capsules / capsule / "plan.json"
        before = path.read_bytes()
        saved_graph, inputs, operators = frozen.verify(json.loads(before))
        assert saved_graph == selected["graph"] and inputs == data
        assert set(operators) == {(node["operator"]["name"], node["operator"]["version"])
                                  for node in saved_graph["nodes"]}
        result = workspace.run(capsule)
        assert result["revision"] == selected["revision"]
        assert result["result"]["groups"][0]["sum"] == expected
        assert path.read_bytes() == before
    assert len(capsules) == 2
    assert workspace.show(first["revision"]) == first

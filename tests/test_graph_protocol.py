"""Persist and freeze exact revisions per docs/protocol/graph.md."""

from copy import deepcopy
import hashlib
import json

import pytest

from operonsi import analysis
from operonsi.capsules import frozen
from runtime_assets import install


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
    expected = {**original, "inputs": {"csv": {"type": "text"}}}
    assert original["inputs"]["csv"]["file"] == "data.csv"
    assert json.loads(raw) == expected == saved["graph"]
    assert b"data.csv" not in raw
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
    {"name": "table.group", "version": "1.0.1"},
    {"operator_id": "table.group", "library_version": "1.3.0"},
    {"operator_id": "table.group", "library_id": "tables"},
    {"operator_id": "table.group", "library_id": "tables", "library_version": "1.3.0", "version": "1.3.0"},
    {"name": "table.group", "version": "latest"},
    {"name": "table.group", "version": "1.0.0", "library": "tables"},
    {"name": "table.group", "version": "1.0.1", "library": "tables"},
    "table.group",
])
def test_incomplete_or_legacy_bindings_are_rejected(workspace, binding):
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
    install(workspace.data)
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
        assert set(operators) == {(node["operator"]["library_id"], node["operator"]["library_version"],
                                   node["operator"]["operator_id"])
                                  for node in saved_graph["nodes"]}
        result = workspace.run(capsule)
        assert result["revision"] == selected["revision"]
        assert result["steps"][0]["outputs"]["groups"][0]["sum"] == expected
        assert path.read_bytes() == before
    assert len(capsules) == 2
    assert workspace.show(first["revision"]) == first


@pytest.mark.parametrize(("node", "field", "selection"), [
    ("regions", "column", ""), ("regions", "column", " \t　"),
    ("regions", "value", ""), ("regions", "value", "\n "),
    ("regions", "value", " 地区 "),
])
def test_unusable_table_columns_do_not_save_or_replace_the_current_graph(workspace, node, field, selection):
    document = analysis._region_graph("地区", "销售")
    saved = save(workspace, document)
    before = workspace.list()
    next(item for item in document["nodes"] if item["id"] == node)["params"][field] = selection
    with pytest.raises(analysis.AnalysisError, match=node) as error:
        save(workspace, document, base_revision=saved["revision"])
    assert error.value.code == "invalid_graph"
    assert workspace.list() == before and workspace.show(saved["revision"]) == saved


def test_existing_unusable_selection_remains_editable_and_keeps_the_actual_failure(workspace):
    install(workspace.data)
    document = analysis._group_graph("门店", "")
    revision = analysis._digest(document)
    raw = {"csv": "门店,金额\n东,6\n"}
    plan = frozen.freeze(document, raw, analysis._catalog())
    capsule = plan["capsule_id"]
    analysis._publish(workspace.graphs / (revision + ".json"), document)
    analysis._publish(workspace.graphs / "current" / analysis._digest(document["graph_id"]),
                      {"graph_id": document["graph_id"], "revision": revision})
    path = workspace.capsules / capsule / "plan.json"
    analysis._publish(path, plan)
    with pytest.raises(analysis.AnalysisError) as old:
        workspace.run(capsule)
    assert old.value.code == "step_failed" and old.value.details["failed_step"] == "grouped"
    run = old.value.details["run_id"]
    outcome = path.parent / "runs" / (run + ".json")
    before = path.read_bytes(), outcome.read_bytes()
    with pytest.raises(analysis.AnalysisError) as blocked:
        workspace.build(revision, json.dumps({"csv": "门店,金额\n西,7\n"}))
    assert blocked.value.code == "build_failed" and list(workspace.capsules.iterdir()) == [path.parent]
    edited = workspace.show(revision)["graph"]
    edited["nodes"][0]["params"]["value"] = " 金额 "
    corrected = save(workspace, edited, base_revision=revision)
    assert corrected["graph"] == {**edited, "inputs": {"csv": {"type": "text"}}}
    assert workspace.show(revision)["graph"] == document
    assert document["inputs"]["csv"]["file"] == "data.csv"
    current = workspace.build(corrected["revision"], json.dumps(raw))
    assert workspace.run(current["capsule_id"])["steps"][0]["outputs"]["groups"][0]["sum"] == 6
    with pytest.raises(analysis.AnalysisError) as history:
        workspace.result(capsule, run)
    assert history.value.code == "step_failed" and history.value.details == old.value.details
    assert (path.read_bytes(), outcome.read_bytes()) == before


def test_group_column_missing_only_in_the_input_is_still_a_step_failure(workspace):
    install(workspace.data)
    saved = save(workspace, analysis._group_graph("门店", "金额"))
    selected = workspace.build(saved["revision"], json.dumps({"csv": "门店,收入\n东,6\n"}))
    with pytest.raises(analysis.AnalysisError) as error:
        workspace.run(selected["capsule_id"])
    assert error.value.code == "step_failed" and error.value.details["failed_step"] == "grouped"


def test_unapproved_source_with_same_identity_does_not_inherit_column_rules(workspace, monkeypatch):
    catalog = analysis._catalog()
    key = "tables", "1.4.2", "table.group"
    meta, _ = catalog[key]
    catalog[key] = (meta, "def run(inputs, params):\n    return {'groups': []}\n")
    monkeypatch.setattr(analysis, "_graph_catalog", lambda *args, **kwargs: catalog)
    saved = save(workspace, analysis._group_graph("", ""))
    assert saved["graph"]["nodes"][0]["params"] == {"group": "", "value": ""}
    with pytest.raises(analysis.AnalysisError, match="validation evidence") as error:
        workspace.build(saved["revision"], json.dumps({"csv": "item,price\nA,2\n"}))
    assert error.value.code == "build_failed"
    assert not workspace.capsules.exists()

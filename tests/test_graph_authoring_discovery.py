"""Read-only binding discovery under docs/protocol/{operator,operator-library,graph}.md."""

from copy import deepcopy
import json

import pytest

from operon import analysis, mcp_server
from operon.capsules import frozen
from operon.graphs.bindings import normalize, operator_ref, validate_declaration
from operon.libraries import install_library
from scripts import build_official_library, build_spatial_library
from test_analysis_surfaces import analysts, provisioned


def test_draft_and_save_still_take_graph_text():
    tools = {t.command.id: t.input_schema for t in mcp_server.tool_definitions()}
    query = tools["analysis.discover"]
    assert query["properties"]["bindings"]["type"] == "boolean" and not query.get("required")
    for method in ("analysis.draft", "analysis.save"):
        arg = tools[method]["properties"]["graph"]
        assert arg["type"] == "string" and arg["contentMediaType"] == "application/json"
        assert "bindings=true" in arg["description"]
    for flag in ("false", 1, None, {}):
        with pytest.raises(analysis.AnalysisError, match="boolean"):
            analysis.discover(bindings=flag)


def test_bindings_preserve_independent_runtime_and_typed_ports(analysts, tmp_path, record_property):
    for library in (build_official_library, build_spatial_library):
        install_library(tmp_path / "data", library.build(tmp_path / "dist"))
    user, _ = analysts
    before = user.mcp("discover")
    assert "bindings" not in before and "example_graphs" not in before
    catalog = {analysis._identity(op): op for op in before["operators"]}
    brief = user.mcp("discover", bindings=True)
    assert brief == user.cli("discover", bindings=True) == user.http("discover", bindings=True)
    assert user.mcp("discover", bindings=False) == before
    assert not {"official_catalog", "operator_validation", "operators", "example", "form_info"} & brief.keys()
    assert not any(brief[k] for k in ("missing_validation", "ambiguous_operators", "unsupported_operators"))
    assert len(analysis._encode(brief)) < len(analysis._encode(before)) // 2
    assert {analysis._identity(row["operator"]) for row in brief["bindings"]} == catalog.keys()
    rows = {}
    for row in brief["bindings"]:
        meta = catalog[analysis._identity(row["operator"])]
        assert row["inputs"] == meta["inputs"]
        assert row["params"].keys() == meta["parameters"].keys()
        for name, spec in meta["parameters"].items():
            assert spec.items() <= row["params"][name].items()
        for field, kind in (("file_outputs", "text"), ("form_outputs", "form"), ("log_outputs", "json")):
            assert set(row[field]) == {p for p, t in meta["outputs"].items() if t == kind}
        assert row["python_runtime"] == meta["python_runtime"]
        assert set(meta["environment"]) == {row["python_runtime"]["asset"], *row["resources"], *row["dependencies"]}
        rows[meta["operator_id"]] = row
    assert rows["table.group"]["log_outputs"] == ["groups"]
    assert rows["table.group"]["form_outputs"] == ["form"]
    assert rows["table.m49_region"]["resources"] == ["m49_regions"]
    for name in ("chart.bar", "report.summary"):
        assert rows[name]["inputs"] == {"groups": "form"} and rows[name]["params"] == {}
    smooth = rows["spatial.smooth"]
    assert smooth["python_runtime"] == {"version": "3.12.16", "asset": "cpython_3_12_16_x86_64"}
    assert smooth["inputs"] == {"form": "form", "graph": "form"}
    assert smooth["dependencies"] == smooth["resources"] == []
    assert "csv_header" in rows["operon-seed.read_table"]["params"]["format"]["choices"]
    assert not user.cli("discover", bindings=True, operator_id="report.summary")["example_graphs"]
    for read in (user.cli, user.http, user.mcp):
        single = read("discover", bindings=True, **smooth["operator"])
        assert single["bindings"] == [smooth] and single["example_graphs"] == []
    assert user.cli("list") == {"graphs": [], "capsules": []}
    assert len(brief["example_graphs"]) == 2
    for graph in brief["example_graphs"]:
        assert normalize(graph, catalog) == graph
        saved = user.mcp("draft", graph=json.dumps(graph))
        assert saved["graph"] == graph and user.http("check", revision=saved["revision"])["valid"]
    assert user.mcp("list")["capsules"] == []
    record_property("bindings", json.dumps(dict(operators=len(rows), smooth=smooth,
                    bytes=len(analysis._encode(brief)), examples=brief["example_graphs"])))


@pytest.mark.usefixtures("provisioned")
def test_read_write_example_runs_only_with_explicit_inputs(analysts, tmp_path, record_property):
    install_library(tmp_path / "data", build_official_library.build(tmp_path / "dist"))
    user, _ = analysts
    graph, = user.mcp("discover", bindings=True, library_id="operon-seed")["example_graphs"]
    saved = user.mcp("save", graph=json.dumps(graph), create_only=True)
    assert user.mcp("list")["capsules"] == []
    built = user.http("build", revision=saved["revision"], inputs=json.dumps({"source": "batch,value\n001,7\n3,9\n"}))
    run = user.cli("run", capsule=built["capsule_id"])
    assert run["status"] == "succeeded"
    assert run["result"] == {"measurements": "value,batch\r\n7.0,001\r\n9.0,3\r\n"}
    assert [step["operator"] for step in run["steps"]] == [node["operator"] for node in graph["nodes"]]
    record_property("executed", json.dumps(dict(capsule=run["capsule_id"], revision=run["revision"],
                                                  run=run["run_id"], files=run["file_sha256"])))


def test_filtered_examples_never_point_at_ineligible_operators(monkeypatch):
    catalog = frozen.Operators(analysis._catalog())
    group = analysis._table_key("table.group")
    chart = analysis._table_key("chart.bar")
    summary = analysis._table_key("report.summary")
    del catalog[chart]
    catalog.companions[group] = {}
    metadata, source = catalog[summary]
    catalog[summary] = (metadata, source + "\n")
    monkeypatch.setattr(analysis, "_available", lambda *_a, **_kw: (catalog, {}, {chart}))
    result = analysis.discover(bindings=True)
    assert result["missing_validation"] == [operator_ref(group)]
    assert result["ambiguous_operators"] == [operator_ref(chart)]
    assert result["unsupported_operators"] == [operator_ref(summary)]
    assert result["example_graphs"] == []
    assert [row["operator"]["operator_id"] for row in result["bindings"]] == ["table.m49_region"]
    with pytest.raises(analysis.AnalysisError) as error:
        analysis.discover(bindings=True, **operator_ref(chart))
    assert error.value.code == "operator_ambiguous"


def test_dependency_and_resource_ids_cannot_replace_the_runtime():
    meta = deepcopy(analysis._catalog()[analysis._table_key("table.m49_region")][0])
    extra = dict(id="rates", mount="rates.whl", kind="file", required=True, selector={"sha256": "7" * 64})
    meta["assets"].insert(0, extra)
    meta["environment"].append(extra["id"])
    validate_declaration(meta)
    original = deepcopy(meta)
    row = analysis._binding(meta, {})
    assert row["resources"] == ["m49_regions"] and row["dependencies"] == ["rates"]
    row["python_runtime"].clear()
    row["inputs"].clear()
    row["params"]["column"].clear()
    assert meta == original

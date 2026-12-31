"""Read-only binding discovery under docs/protocol/{operator,operator-library,graph}.md."""

from copy import deepcopy
import json

import pytest

from operonsi import analysis, analysis_catalog, mcp_server
from operonsi.capsules import frozen
from operonsi.graphs.bindings import normalize, operator_ref, validate_declaration
from operonsi.libraries import adoption, install_library
from scripts import build_official_library, build_spatial_library
from test_analysis_surfaces import _build, analysts, provisioned
from test_managed_capsules import package, site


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
    assert "connection_template" not in before
    assert "bindings" not in before and "example_graphs" not in before
    catalog = {analysis._identity(op): op for op in before["operators"]}
    brief = user.mcp("discover", bindings=True)
    assert brief == user.cli("discover", bindings=True) == user.http("discover", bindings=True)
    assert user.mcp("discover", bindings=False) == before
    assert not {"official_catalog", "operator_validation", "operators", "example", "form_info"} & brief.keys()
    assert not any(brief[k] for k in ("missing_validation", "ambiguous_operators", "unsupported_operators"))
    assert "connection_template" not in brief and "operator_description" not in brief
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
    reader = user.mcp("discover", bindings=True, **rows["operonsi-seed.read_table"]["operator"])
    assert reader["connection_template"]["node"]["params"] == {"format": "<string>"}
    assert "csv_header" in rows["operonsi-seed.read_table"]["params"]["format"]["choices"]
    assert not user.cli("discover", bindings=True, operator_id="report.summary")["example_graphs"]
    for read in (user.cli, user.http, user.mcp):
        single = read("discover", bindings=True, **smooth["operator"])
        wiring = single["connection_template"]
        assert wiring == {
            "node": {"id": "<node_id>", "operator": smooth["operator"], "params": {"rounds": "<integer>"},
                     "inputs": {"form": "<source_for_form>.<output_for_form>",
                                "graph": "<source_for_graph>.<output_for_graph>"}},
            "form_sources": ["<node_id>.form"], "graph_outputs": {},
        }
        description = single["operator_description"]
        assert description in before["operator_descriptions"]
        assert all("info.spot" in description["form_info"][lang] for lang in ("zh", "en"))
        assert single["bindings"] == [smooth] and single["example_graphs"] == []
    assert user.cli("list") == {"graphs": [], "capsules": []}
    assert len(brief["example_graphs"]) == 2
    for graph in brief["example_graphs"]:
        assert normalize(graph, catalog) == graph
        saved = user.mcp("draft", graph=json.dumps(graph))
        types = {name: {"type": row["type"]} for name, row in graph["inputs"].items()}
        assert saved["graph"] == {**graph, "inputs": types}
        assert user.http("check", revision=saved["revision"])["valid"]
    assert user.mcp("list")["capsules"] == []
    record_property("bindings", json.dumps(dict(operators=len(rows), smooth=smooth,
                    bytes=len(analysis._encode(brief)), examples=brief["example_graphs"])))


@pytest.mark.usefixtures("provisioned")
def test_read_write_example_runs_only_with_explicit_inputs(analysts, tmp_path, record_property):
    install_library(tmp_path / "data", build_official_library.build(tmp_path / "dist"))
    user, _ = analysts
    graph, = user.mcp("discover", bindings=True, library_id="operonsi-seed")["example_graphs"]
    saved = user.mcp("save", graph=json.dumps(graph), create_only=True)
    assert user.mcp("list")["capsules"] == []
    built = _build(user.http, revision=saved["revision"], inputs=json.dumps({"source": "batch,value\n001,7\n3,9\n"}))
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
    assert "connection_template" not in result and "operator_description" not in result
    for key in (group, summary):
        hidden = analysis.discover(bindings=True, **operator_ref(key))
        assert not hidden["bindings"] and "connection_template" not in hidden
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


@pytest.mark.usefixtures("provisioned")
def test_fill_discovered_nodes_and_export_only_writer_files(analysts, record_property):
    user, _ = analysts
    graph = dict(graph_id="measures", inputs={"source": {"type": "text", "file": "trial.csv"}},
                 nodes=[], outputs={})
    reader, chart, report = [user.mcp("discover", bindings=True, **operator_ref(analysis._table_key(op)))
                             for op in ("table.group", "chart.bar", "report.summary")]
    assert not user.mcp("list")["graphs"]
    first = reader["connection_template"]
    assert first["node"]["inputs"] == {"csv": "input.<raw_for_csv>"}
    assert first["node"]["params"] == {"group": "<string>", "value": "<string>"}
    assert first["form_sources"] == ["<node_id>.form"] and first["graph_outputs"] == {}
    graph["nodes"].append(first["node"])
    user.mcp("draft", graph=json.dumps(graph), error="invalid_graph")
    assert not user.mcp("list")["graphs"]
    first["node"].update(id="measure", inputs={"csv": "input.source"}, params={"group": "site", "value": "mass"})
    source = first["form_sources"][0].replace("<node_id>", "measure")
    for reply, name, port in ((chart, "bars", "svg"), (report, "table", "report")):
        wiring = reply["connection_template"]
        assert wiring["node"]["params"] == {} and not wiring["form_sources"]
        assert wiring["node"]["inputs"] == {"groups": "<source_for_groups>.<output_for_groups>"}
        wiring["node"].update(id=name, inputs={"groups": source})
        graph["nodes"].append(wiring["node"])
        address = wiring["graph_outputs"][f"<{port}_name>"]
        graph["outputs"][name] = address.replace("<node_id>", name)
    draft = user.mcp("draft", graph=json.dumps(graph))
    assert draft["graph"] == {**graph, "inputs": {"source": {"type": "text"}}}
    assert not user.mcp("list")["capsules"]
    built = _build(user.http, revision=draft["revision"], inputs=json.dumps({"source": "site,mass\nA,2\nA,6\nB,9\n"}))
    result = user.cli("run", capsule=built["capsule_id"])
    assert result["status"] == "succeeded" and result["result"].keys() == {"bars", "table"}
    assert "<svg" in result["result"]["bars"]
    assert result["result"]["table"].splitlines()[-2:] == [
        '"A"：有效值 2 个，合计 8，均值 4。', '"B"：有效值 1 个，合计 9，均值 9。']
    record_property("authoring", json.dumps(dict(revision=draft["revision"], capsule=built["capsule_id"],
                                                 run=result["run_id"], files=result["file_sha256"])))


def test_template_projects_arbitrary_ports_without_resolving_an_operator():
    meta = deepcopy(analysis._catalog()[analysis._table_key("chart.bar")][0])
    meta.update(operator_id="tools.save", inputs={"Rows": "form", "Cols": "form"},
                outputs={"A": "text", "B": "text", "summary": "json"},
                parameters={"round": {"required": True, "type": "boolean"},
                            "width": {"required": False, "type": "number"}})
    validate_declaration(meta)
    binding = analysis._binding(meta, {})
    template = analysis._connection_template(binding)
    assert template["node"]["params"] == {"round": "<boolean>"}
    assert template["node"]["inputs"] == {"Rows": "<source_for_Rows>.<output_for_Rows>",
                                          "Cols": "<source_for_Cols>.<output_for_Cols>"}
    assert template["graph_outputs"] == {"<A_name>": "<node_id>.A", "<B_name>": "<node_id>.B"}
    assert template["form_sources"] == [] and template["node"]["operator"] == binding["operator"]
    template["node"]["operator"].clear()
    assert binding["operator"]["operator_id"] == "tools.save"


def test_exact_binding_finds_renamed_collections_and_keeps_filter_semantics(monkeypatch, tmp_path, site):
    accounts, _, admin, _, worker = site
    data = admin.data
    _, path, _ = package(admin, worker)
    digest = adoption.adopt(admin, path, accounts)["sha256"]
    wheel = adoption.adopt(admin, path, accounts, name="renamed", sha256=digest)
    adoption.apply(admin, wheel["file"], wheel["wheel_sha256"], accounts)
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "absent")
    installed = [("renamed", "1.0.0")]
    for library in (build_official_library, build_spatial_library):
        result = install_library(data, library.build(tmp_path / "dist"))
        installed.append((result["name"], result["version"]))
    reads = []
    snapshot = analysis_catalog._snapshot

    def observed(directory, name, version):
        reads.append((name, version))
        return snapshot(directory, name, version)

    monkeypatch.setattr(analysis_catalog, "_snapshot", observed)

    def discover(**filters):
        reads.clear()
        listing = analysis.discover(data=data, **filters)
        # The installation name does not determine its operators' original identities.
        assert sorted(reads) == sorted(installed)
        return listing

    original = operator_ref(analysis._table_key("table.group"))
    subset = discover(**original)
    assert subset["table_library"]["state"] == "absent"
    assert subset["operator_collections"] == [{**original, "collections": [
        {"name": "renamed", "version": "1.0.0", "subset": True}]}]
    assert [analysis._identity(op) for op in subset["operators"]] == [analysis._identity(original)]
    compact = discover(bindings=True, **original)
    assert [row["operator"] for row in compact["bindings"]] == [original]
    assert "operator_collections" not in compact
    assert not discover(library_id="renamed")["operators"]
    assert not discover(library_id="tables", operator_id="table.m49_region")["operators"]

    by_name = discover(bindings=True, operator_id="spatial.smooth")
    binding, = by_name["bindings"]
    key = binding["operator"]
    release = (key["library_id"], key["library_version"])
    assert release in installed
    assert discover(bindings=True, **key) == by_name
    empty = discover(bindings=True, query="no_match_for_this_term", **key)
    assert not empty["bindings"] and "connection_template" not in empty
    missing = discover(bindings=True, **dict(key, library_version="99.0.0"))
    assert not missing["bindings"] and "connection_template" not in missing
    complete = discover(**key)
    assert complete["operator_descriptions"] == [by_name["operator_description"]]
    assert "operator_validation" in complete and "connection_template" not in complete
    assert complete["operator_collections"] == [{**key, "collections": [
        {"name": release[0], "version": release[1], "subset": False}]}]
    missing = discover(**dict(key, library_version="99.0.0"))
    assert missing["operators"] == [] and "operator_collections" not in missing
    scoped = discover(library_id=release[0])
    assert complete["operators"][0] in scoped["operators"]
    assert all(row["library_id"] == release[0] for row in scoped["operator_collections"])
    assert discover(operator_id="spatial.smooth") == complete

"""Rejected graph edits remain explicit under docs/protocol/graph.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re

import pytest

from operonsi import analysis
from operonsi.graphs.bindings import BindingError, normalize
from test_analysis_surfaces import _build, analysts, provisioned
from test_graph_bindings import catalog, graph


def _error(graph, catalog):
    before = deepcopy((graph, catalog))
    with pytest.raises(BindingError) as caught:
        normalize(graph, catalog)
    assert before == (graph, catalog)
    return caught.value


def _collected(graph, catalog):
    primary = _error(graph, catalog)
    before = deepcopy((graph, catalog))
    with pytest.raises(BindingError) as caught:
        normalize(graph, catalog, collect_errors=True)
    assert before == (graph, catalog)
    assert str(caught.value) == str(primary)
    details = dict(caught.value.details)
    more = details.pop("additional_errors", [])
    truncated = details.pop("truncated", False)
    assert details == primary.details
    return more, truncated


def test_collect_connections_after_declarations_including_forward_references(graph, catalog):
    graph["nodes"][0]["inputs"] = {"left": "b.Rows", "right": "c.header"}
    graph["nodes"][2]["params"]["csv"] = "private-value"
    graph["nodes"][2]["inputs"]["csv"] = "input.data.Form"
    graph["outputs"]["invalid"] = "c.rows"
    more, truncated = _collected(graph, catalog)
    assert not truncated
    assert [(x.get("node"), x["field"]) for x in more] == [
        ("a", "inputs.left"), ("a", "inputs.right"), ("b", "inputs.csv"), (None, "graph.outputs.invalid")]
    assert [v["sources"] for v in more[:3]] == [["b.rows"], ["c.rows"], ["input.data"]]
    assert more[-1]["writer_outputs"] == []
    assert more[2]["node_example"] == {"inputs": {"csv": "input.data"}}
    assert "private-value" not in json.dumps(more)
    more[0]["inputs"].clear()
    assert more[1]["inputs"] == catalog["prices", "2.0.0", "table.merge"]["inputs"]
    with pytest.raises(BindingError) as caught:
        normalize(graph, catalog, history=True, collect_errors=True)
    assert "additional_errors" not in caught.value.details


def test_unavailable_producers_do_not_generate_speculative_repairs(graph, catalog):
    graph["nodes"][2]["operator"]["library_version"] = "2.7.0"
    graph["nodes"][0]["inputs"]["right"] = "c.header"
    graph["outputs"]["invalid"] = "b.rows"
    more, truncated = _collected(graph, catalog)
    assert not truncated
    assert [(v["node"], v["field"]) for v in more] == [("a", "inputs.right")]
    assert more[0]["sources"] == ["c.rows"]


@pytest.mark.parametrize("count", [1, 16, 17, 42])
def test_binding_report_is_bounded_and_marks_omissions(graph, catalog, count):
    graph["outputs"] = {f"x{i}": "a.rows" for i in range(count)}
    more, truncated = _collected(graph, catalog)
    assert truncated == (count > 16)
    assert more == [dict(field=f"graph.outputs.x{i}", writer_outputs=[],
                         actual_source={"ref": "a.rows", "kind": "form"}) for i in range(1, min(count, 16))]


@pytest.mark.parametrize("inputs", [None, [], {"bad": "private-value"}, {"csv": "bad.path.private-value"}])
def test_bad_structures_cannot_erase_or_leak_other_errors(graph, catalog, inputs):
    graph["nodes"][1]["params"] = ["private-value"]
    graph["nodes"][1]["inputs"] = inputs
    graph["nodes"][2]["params"]["limit"] = False
    more, truncated = _collected(graph, catalog)
    assert not truncated and len(more) == 2
    assert set(x["node"] for x in more) == {"c", "b"}
    assert "private-value" not in json.dumps(more)
    graph["nodes"].append({})
    _collected(graph, catalog)


def test_collected_validation_keeps_valid_revision_unused_checks_and_cycles(graph, catalog):
    assert normalize(graph, catalog) == normalize(graph, catalog, collect_errors=True)
    graph["inputs"]["unused"] = dict(type="text", file="unbound.csv")
    with pytest.raises(ValueError, match="unused raw inputs"):
        normalize(graph, catalog, collect_errors=True)
    del graph["inputs"]["unused"]
    graph["nodes"][0]["inputs"]["left"] = "a.rows"
    with pytest.raises(ValueError, match="cycle"):
        normalize(graph, catalog, collect_errors=True)


def _same_error(responses):
    cli, http, mcp = responses
    assert cli == http
    assert cli == {"code": mcp["code"], "message": mcp["message"], "detail": mcp["details"]}
    return cli["detail"]


def test_rejected_draft_returns_same_binding_locations_across_surfaces(analysts, record_property):
    alice, _ = analysts
    g = alice.cli("discover")["example"]["graph"]
    nodes = {n["id"]: n for n in g["nodes"]}
    nodes["summary"]["params"]["groups"] = "private-value"
    nodes["chart"]["inputs"]["groups"] = "grouped.Form"
    nodes["grouped"]["inputs"]["csv"] = "input.csv.Form"
    g["outputs"]["wrong"] = "grouped.form"
    history = alice.mcp("list")
    errors = [call("save", graph=json.dumps(g), error="invalid_graph")
              for call in (alice.cli, alice.http, alice.mcp)]
    d = _same_error(errors)
    assert "private-value" not in json.dumps(errors)
    assert d["misplaced_inputs"] == ["groups"] and d["node"] == "summary"
    raw, form, output = d["additional_errors"]
    assert (raw["node"], raw["field"], raw["sources"]) == ("grouped", "inputs.csv", ["input.csv"])
    assert raw["node_example"] == {"inputs": {"csv": "input.csv"}}
    assert (form["node"], form["field"], form["sources"]) == ("chart", "inputs.groups", ["grouped.form"])
    assert output == dict(field="graph.outputs.wrong", writer_outputs=["chart.svg", "summary.report"],
                          actual_source={"ref": "grouped.form", "kind": "form"})
    del g["inputs"]["csv"]["file"]
    for target, key, where, formats in [
        (nodes["grouped"]["inputs"], "csv", "grouped.inputs.csv", ["input.<ID>", "node.port"]),
        (g["outputs"], "wrong", "graph.outputs.wrong", ["writer.port"]),
    ]:
        target[key] = "private-value.extra.segment"
        uploaded = alice.client.post(
            "/api/workspace/upload", headers={"Authorization": "Bearer " + alice.api_key},
            params={"directory": "~/graphs/", "name": key + ".opgraph"}, content=json.dumps(g).encode(),
        )
        assert uploaded.status_code == 201, uploaded.text
        responses = [call("import-graph", source_path=uploaded.json()["path"], error="invalid_graph")
                     for call in (alice.cli, alice.http, alice.mcp)]
        assert _same_error(responses) == dict(field=where, source_formats=formats)
        assert "private-value" not in json.dumps(responses)
        nodes["grouped"]["inputs"]["csv"] = "input.csv"
    assert history == alice.mcp("list")
    record_property("combined_binding_errors", json.dumps(errors[0]))


def test_declared_key_context_is_independent(graph, catalog):
    b = graph["nodes"][2]
    b["params"].update(csv="input.data", title="private measurement title")
    error = _error(graph, catalog)
    assert "under b.inputs" in str(error)
    spec = catalog[("prices", "1.0.0", "table.read")]
    assert error.details == dict(node="b", field="params", operator=b["operator"],
                                 inputs={"csv": "text"}, parameters=spec["parameters"], misplaced_inputs=["csv"])
    assert "private measurement" not in json.dumps(error.details)
    error.details["parameters"]["limit"]["type"] = "other"
    error.details["inputs"].clear()
    error.details["operator"].clear()
    assert spec["parameters"]["limit"]["type"] == "integer"
    assert spec["inputs"] == {"csv": "text"}
    assert b["operator"]["operator_id"] == "table.read"


def test_port_and_parameter_can_have_the_same_name(graph, catalog):
    spec = catalog["prices", "1.0.0", "table.read"]
    spec["parameters"]["csv"] = dict(type="string", required=False)
    graph["nodes"][1]["params"].update(csv="test", extra=7)
    error = _error(graph, catalog)
    assert "under c.inputs" not in str(error) and not error.details["misplaced_inputs"]
    assert error.details["parameters"]["csv"]["type"] == "string"
    assert "extra" not in error.details["parameters"]


@pytest.mark.parametrize("bad,available", [
    ("b.Rows", ["b.rows"]), ("b.header", ["b.rows"]), ("unknown.rows", []),
    ("input.data", []), ("a.header", []), (None, []), ("b", []),
])
def test_form_suggestions_exclude_logs_raw_inputs_and_self(graph, catalog, bad, available):
    graph["nodes"][0]["inputs"]["left"] = bad
    error = _error(graph, catalog)
    assert error.details["expected"] == "form"
    assert error.details["field"] == "inputs.left"
    assert error.details["sources"] == available
    assert "node_example" not in error.details


@pytest.mark.parametrize("bad", ["input.missing", "a.rows", None, "b.header", "input.csv.more"])
def test_reader_uses_logical_inputs_only(graph, catalog, bad):
    graph["nodes"][1]["inputs"]["csv"] = bad
    error = _error(graph, catalog)
    assert error.details["sources"] == ["input.data"] and error.details["expected"] == "text"
    assert graph["inputs"]["data"]["file"] not in str(error) + json.dumps(error.details)
    assert error.details["node_example"] == {"inputs": {"csv": "input.data"}}


@pytest.mark.parametrize("wrong", [{"data": "data"}, {"csv": "data"}, {}, None])
def test_reader_examples_do_not_guess_or_change_a_draft(graph, catalog, wrong):
    graph["nodes"][1]["inputs"] = wrong
    error = _error(graph, catalog)
    assert error.details["node_example"] == {"inputs": {"csv": "input.data"}}
    fixed = deepcopy(graph)
    fixed["nodes"][1].update(error.details["node_example"])
    assert normalize(fixed, catalog)
    graph["inputs"]["other"] = {"file": "hidden.csv", "type": "text"}
    error = _error(graph, catalog)
    assert "node_example" not in error.details and "hidden.csv" not in json.dumps(error.details)
    del graph["inputs"]["other"]
    catalog["prices", "1.0.0", "table.read"]["inputs"]["extra"] = "text"
    assert "node_example" not in _error(graph, catalog).details


@pytest.mark.parametrize("source", ["input.data", "b.rows", "c.header", "a.unknown", "a", None])
def test_result_with_no_writer(graph, catalog, source):
    graph["outputs"]["sample"] = source
    error = _error(graph, catalog)
    expected = dict(field="graph.outputs.sample", writer_outputs=[])
    kinds = {"input.data": "raw_input", "b.rows": "form", "c.header": "log_entry"}
    if source in kinds:
        expected["actual_source"] = {"ref": source, "kind": kinds[source]}
    assert error.details == expected
    assert "leave graph.outputs empty" in str(error)


@pytest.mark.parametrize("source,kind,fragment", [
    ("input.data", "raw_input", "reader"),
    ("b.rows", "form", "Form"),
    ("c.header", "log_entry", "computation log"),
])
def test_explain_result_role_without_promising_a_file(graph, catalog, source, kind, fragment):
    graph["outputs"]["report"] = source
    error = _error(graph, catalog)
    assert error.details["actual_source"] == {"ref": source, "kind": kind}
    assert fragment in str(error) and "no files" in str(error)
    assert source in str(error) and graph["inputs"]["data"]["file"] not in str(error)


@pytest.mark.parametrize("target,port,source,kind,fragment", [
    (1, "csv", "b.rows", "form", "raw file"),
    (1, "csv", "b.header", "log_entry", "computation log"),
    (0, "left", "input.data", "raw_input", "reader"),
    (0, "left", "c.header", "log_entry", "computation log"),
    (0, "left", "out.csv", "writer_file", "writer file"),
])
def test_resolved_source_explains_wrong_role(graph, catalog, target, port, source, kind, fragment):
    writer = dict(catalog["prices", "2.0.0", "table.merge"], operator_id="table.write",
                  inputs={"values": "form"}, outputs={"csv": "text"})
    catalog["prices", "2.0.0", "table.write"] = writer
    graph["nodes"].append(dict(id="out", inputs={"values": "b.rows"}, params={},
                               operator=dict(graph["nodes"][0]["operator"], operator_id="table.write")))
    graph["nodes"][target]["inputs"][port] = source
    error = _error(graph, catalog)
    assert error.details["actual_source"] == {"ref": source, "kind": kind}
    assert fragment in str(error) and source in str(error)
    assert source not in error.details["sources"]
    assert graph["inputs"]["data"]["file"] not in json.dumps(error.details, ensure_ascii=False)


@pytest.mark.parametrize("source", [None, 5, {}, "a.secret", "input.secret", "missing.rows", "b.Rows"])
def test_unknown_sources_have_no_inferred_role(graph, catalog, source):
    graph["nodes"][0]["inputs"]["left"] = source
    graph["outputs"]["result"] = source
    error = _error(graph, catalog)
    assert "actual_source" not in error.details
    more, _ = _collected(graph, catalog)
    assert len(more) == 1 and "actual_source" not in more[0]


def test_history_and_unavailable_releases_preserve_original_references(graph, catalog):
    graph["outputs"]["header"] = "b.header"
    assert normalize(graph, catalog, history=True)["outputs"] == graph["outputs"]
    original = graph["nodes"][1]["operator"]
    original.update(library_version="0.9.0")
    assert _error(graph, catalog).details == dict(node="c", field="operator", operator=original)


@pytest.mark.usefixtures('provisioned')
def test_declared_inputs_and_outputs_on_all_surfaces(analysts, record_property):
    alice, _ = analysts
    example = alice.cli("discover")["example"]
    g = example["graph"]
    base = alice.http("save", graph=json.dumps(g))["revision"]
    history = alice.mcp("list")
    failures = {}
    for name, field, value, expected in (
        ("summary", "params", {"groups": "hidden_value"}, "params"),
        ("chart", "inputs", {}, "inputs"),
        ("chart", "inputs", {"groups": "grouped.Form"}, "inputs.groups"),
        ("grouped", "inputs", {"csv": "csv"}, "inputs.csv"),
        ("grouped", "inputs", {"csv": "grouped.form"}, "inputs.csv"),
        ("grouped", "params", {"group": "x", "value": "y", "format": "hidden_value"}, "params"),
        (None, "outputs", {"file": "grouped.form"}, "graph.outputs.file"),
    ):
        draft = deepcopy(g)
        target = draft if name is None else next(n for n in draft["nodes"] if n["id"] == name)
        target[field] = value
        errors = [call("save", graph=json.dumps(draft), error="invalid_graph")
                  for call in (alice.cli, alice.http, alice.mcp)]
        details = _same_error(errors)
        assert "hidden_value" not in json.dumps(errors)
        error = errors[0]
        assert details["field"] == expected
        if name is None:
            assert details["writer_outputs"] == ["chart.svg", "summary.report"]
            assert details["actual_source"] == {"ref": "grouped.form", "kind": "form"}
        else:
            assert details["node"] == name and details["operator"] == target["operator"]
            assert set(details["inputs"]) == ({"csv"} if name == "grouped" else {"groups"})
            assert set(details["parameters"]) == ({"group", "value"} if name == "grouped" else set())
            if expected.startswith("inputs."):
                assert details["sources"] == (["input.csv"] if name == "grouped" else ["grouped.form"])
        if value.get("csv") == "grouped.form":
            assert details["actual_source"] == {"ref": "grouped.form", "kind": "form"}
            assert details["node_example"] == {"inputs": {"csv": "input.csv"}}
        failures[str(name) + "." + expected + "." + str(len(failures))] = error
    assert alice.cli("list") == history
    stored = {**g, "inputs": {"csv": {"type": "text"}}}
    assert alice.http("show", revision=base)["graph"] == stored
    assert alice.mcp("save", graph=json.dumps(g))["revision"] == base == analysis._digest(stored)
    cap = _build(alice.http, revision=base, inputs=json.dumps(example["inputs"]))["capsule_id"]
    run = alice.cli("run", capsule=cap)
    assert run["status"] == "succeeded" and set(run["result"]) == set(g["outputs"])
    record_property("graph_errors", json.dumps(dict(errors=failures, run=run["run_id"], revision=base,
                                                     capsule=cap, file_sha256=run["file_sha256"])))


@pytest.mark.skipif(not os.getenv("OPERONSI_RESEARCH_GRAPH_INDEX"), reason="Requires pinned model proposals")
def test_recorded_mcp_graphs_keep_their_validation_decisions(analysts, tmp_path, record_property):
    from operonsi.libraries import install_library
    from test_delivered_operator_inventory import _delivered, _wheels

    index = Path(os.environ["OPERONSI_RESEARCH_GRAPH_INDEX"])
    assert sha256(index.read_bytes()).hexdigest() == os.environ["OPERONSI_RESEARCH_GRAPH_SHA256"]
    calls = json.loads(index.read_bytes())["calls"]
    wheels = list(_wheels(tmp_path))
    declarations = _delivered(wheels)
    for wheel in wheels:
        if wheel.name.startswith("operonsi_library-"):
            install_library(tmp_path / "data", wheel)
    alice, _ = analysts
    catalog = {analysis._identity(d): d for d in alice.mcp("discover")["operators"]}
    assert declarations.keys() <= catalog.keys()
    errors, saved, skipped = {}, {}, []
    for key, call in sorted(calls.items()):
        if call["arm"] != "mcp":
            continue
        assert re.fullmatch(r"q[0-9]{2}-mcp", key)
        folder = index.parent / "pilot-check" / key
        raw = (folder / "observation.json").read_bytes()
        assert sha256(raw).hexdigest() == call["observation_sha256"]
        obs = json.loads(raw)
        assert obs["call_id"] == call["id"] and obs["status"] == call["status"]
        if obs["answer"] != "GRAPH":
            assert obs["status"] == "no_execution"
            skipped.append(key)
            continue
        text = (folder / "submitted.txt").read_bytes().decode()
        assert analysis._digest(text) == obs["submission_sha256"]
        request = dict(graph=text, create_only=True)
        assert analysis._digest(request) == obs["mcp"][1]["request_sha256"]
        if obs["status"] == "succeeded":
            saved[key] = alice.mcp("save", **request)["revision"]
            assert saved[key] == obs["revision"] == obs["graph_sha256"]
            continue
        assert obs["error"]["code"] == "invalid_graph" and obs["mcp"][-1]["tool"] == "analysis__save"
        before = alice.mcp("list")
        error = alice.mcp("save", error="invalid_graph", **request)
        assert error["message"].startswith(obs["error"]["message"])
        details = error["details"]
        graph = json.loads(text)
        if "node" in details:
            node, = [n for n in graph["nodes"] if n["id"] == details["node"]]
            assert node["operator"] == details["operator"]
            binding = analysis._identity(node["operator"])
            if details["field"] == "operator":
                assert binding not in catalog
            else:
                assert all(details[k] == catalog[binding][k] for k in ("inputs", "parameters"))
        else:
            assert details["field"].startswith("graph.outputs.")
            assert details["writer_outputs"] == sorted(
                f"{n['id']}.{port}" for n in graph["nodes"]
                for port, kind in catalog[analysis._identity(n["operator"])]["outputs"].items() if kind == "text")
        nodes = {n["id"]: n for n in graph["nodes"]}
        for detail in details.get("additional_errors", []):
            if "node" in detail:
                target = nodes[detail["node"]]
                assert target["operator"] == detail["operator"]
                binding = analysis._identity(target["operator"])
                if detail["field"] == "operator":
                    assert binding not in catalog
                else:
                    assert all(detail[k] == catalog[binding][k] for k in ("inputs", "parameters"))
                    for source in detail.get("sources", []):
                        owner, port = source.split(".")
                        if owner == "input":
                            assert port in graph["inputs"] and detail["expected"] == "text"
                        else:
                            spec = catalog[analysis._identity(nodes[owner]["operator"])]
                            assert spec["outputs"][port] == detail["expected"] == "form"
            else:
                assert detail["field"].startswith("graph.outputs.")
                for ref in detail["writer_outputs"]:
                    owner, port = ref.split(".")
                    assert catalog[analysis._identity(nodes[owner]["operator"])]["outputs"][port] == "text"
        assert alice.mcp("list") == before
        errors[key] = error
    assert errors and saved and len(errors) + len(saved) + len(skipped) == 20
    assert not alice.mcp("list")["capsules"]
    record_property("recorded_graphs", json.dumps(dict(errors=errors, saved=saved, skipped=skipped,
        wheels={w.name: sha256(w.read_bytes()).hexdigest() for w in wheels}, execution=False)))

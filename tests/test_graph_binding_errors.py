"""Rejected graph edits remain explicit under docs/protocol/graph.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re

import pytest

from operon import analysis
from operon.graphs.bindings import BindingError, normalize
from test_analysis_surfaces import analysts
from test_graph_bindings import catalog, graph


def _error(graph, catalog):
    before = deepcopy((graph, catalog))
    with pytest.raises(BindingError) as caught:
        normalize(graph, catalog)
    assert before == (graph, catalog)
    return caught.value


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


@pytest.mark.parametrize("bad", ["input.missing", "a.rows", None, "b.header", "input.csv.more"])
def test_reader_uses_logical_inputs_only(graph, catalog, bad):
    graph["nodes"][1]["inputs"]["csv"] = bad
    error = _error(graph, catalog)
    assert error.details["sources"] == ["input.data"] and error.details["expected"] == "text"
    assert graph["inputs"]["data"]["file"] not in str(error) + json.dumps(error.details)


@pytest.mark.parametrize("source", ["input.data", "b.rows", "c.header", "a.unknown", "a", None])
def test_result_with_no_writer(graph, catalog, source):
    graph["outputs"]["sample"] = source
    error = _error(graph, catalog)
    assert error.details == dict(field="graph.outputs.sample", writer_outputs=[])
    assert "leave graph.outputs empty" in str(error)


def test_history_and_unavailable_releases_preserve_original_references(graph, catalog):
    graph["outputs"]["header"] = "b.header"
    assert normalize(graph, catalog, history=True)["outputs"] == graph["outputs"]
    original = graph["nodes"][1]["operator"]
    original.update(library_version="0.9.0")
    assert _error(graph, catalog).details == dict(node="c", field="operator", operator=original)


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
        ("grouped", "params", {"group": "x", "value": "y", "format": "hidden_value"}, "params"),
        (None, "outputs", {"file": "grouped.form"}, "graph.outputs.file"),
    ):
        draft = deepcopy(g)
        target = draft if name is None else next(n for n in draft["nodes"] if n["id"] == name)
        target[field] = value
        errors = [call("save", graph=json.dumps(draft), error="invalid_graph")
                  for call in (alice.cli, alice.http, alice.mcp)]
        assert errors[0] == errors[2]
        assert errors[1]["detail"] == errors[0]["details"] and errors[1]["message"] == errors[0]["message"]
        assert "hidden_value" not in json.dumps(errors)
        error = errors[0]
        details = error["details"]
        assert details["field"] == expected
        if name is None:
            assert details["writer_outputs"] == ["chart.svg", "summary.report"]
        else:
            assert details["node"] == name and details["operator"] == target["operator"]
            assert set(details["inputs"]) == ({"csv"} if name == "grouped" else {"groups"})
            assert set(details["parameters"]) == ({"group", "value"} if name == "grouped" else set())
            if expected.startswith("inputs."):
                assert details["sources"] == (["input.csv"] if name == "grouped" else ["grouped.form"])
        failures[str(name) + "." + expected] = error
    assert alice.cli("list") == history
    assert alice.http("show", revision=base)["graph"] == g
    assert alice.mcp("save", graph=json.dumps(g))["revision"] == base == analysis._digest(g)
    cap = alice.http("build", revision=base, inputs=json.dumps(example["inputs"]))["capsule_id"]
    run = alice.cli("run", capsule=cap)
    assert run["status"] == "succeeded" and set(run["result"]) == set(g["outputs"])
    record_property("graph_errors", json.dumps(dict(errors=failures, run=run["run_id"], revision=base,
                                                     capsule=cap, file_sha256=run["file_sha256"])))


@pytest.mark.skipif(not os.getenv("OPERON_RESEARCH_GRAPH_INDEX"), reason="Requires pinned model proposals")
def test_recorded_mcp_graphs_keep_their_validation_decisions(analysts, tmp_path, record_property):
    from operon.libraries import install_library
    from test_delivered_operator_inventory import _delivered, _wheels

    index = Path(os.environ["OPERON_RESEARCH_GRAPH_INDEX"])
    assert sha256(index.read_bytes()).hexdigest() == os.environ["OPERON_RESEARCH_GRAPH_SHA256"]
    calls = json.loads(index.read_bytes())["calls"]
    wheels = list(_wheels(tmp_path))
    declarations = _delivered(wheels)
    for wheel in wheels:
        if wheel.name.startswith("operon_library-"):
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
        assert alice.mcp("list") == before
        errors[key] = error
    assert errors and saved and len(errors) + len(saved) + len(skipped) == 20
    assert not alice.mcp("list")["capsules"]
    record_property("recorded_graphs", json.dumps(dict(errors=errors, saved=saved, skipped=skipped,
        wheels={w.name: sha256(w.read_bytes()).hexdigest() for w in wheels}, execution=False)))

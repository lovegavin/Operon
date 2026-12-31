"""Verify prediction and sequence methods through the graph surfaces in docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os

import pytest

from csv_workflow import cross_system, csv_text, frozen_replay, three_interfaces
from operonsi import analysis
from operonsi.capsules import validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_forecast_library as library
from test_analysis_checkpoints import _fail_at
from test_analysis_delegation import pair
from test_analysis_surfaces import analysts, provisioned
from test_forecast_evidence import FIELDS, fixture, verify
from test_official_form_formats import _node, official, workspace


EXAMPLES = {"interval": "median", "binary_set": "missing_truth", "local_level": "gap",
            "viterbi": "aligned", "changepoints": "huge_offset"}


def graph_and_inputs(cases=EXAMPLES):
    readers, methods, writers = [], [], []
    files, raw, outputs = {}, {}, {}
    for name in sorted(cases):
        inputs, params = fixture(name, cases[name])
        bindings = {}
        for port, table in inputs.items():
            source = "input_" + name if port == "form" else port
            files[source] = dict(type="text", file=source + ".csv")
            raw[source] = csv_text(table)
            readers.append(dict(_node("read_table", "input." + source, format="csv_header", info_columns="sid"),
                                id="read_" + source))
            bindings[port] = "read_" + source + ".form"
        ref = dict(library_id="operonsi-forecast", library_version="1.0.0", operator_id="forecast." + name)
        methods.append(dict(id=name, operator=ref, inputs=bindings, params=params))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    readers.sort(key=lambda node: node["id"])
    return dict(graph_id="prediction", inputs=files, nodes=readers + methods + writers, outputs=outputs), raw


def check_values(name, case, params, inputs, outputs, text):
    original = fixture(name, case)[0]
    assert original.keys() == inputs.keys()
    for port, form in inputs.items():
        source = original[port]
        assert form == dict(source, axis_info={"sample": ["sid"]},
                            info=dict(sid=source["info"]["sid"], missing_code=None))
    evidence = verify(name, case, inputs, params, outputs)
    header, *rows = csv.reader(StringIO(text, newline=""), strict=True)
    assert header == [*FIELDS[name].split(), "sid"]
    assert [r[-1] for r in rows] == outputs["summary"]["output_ids"]
    assert [[float(x) if x else None for x in r[:-1]] for r in rows] == outputs["form"]["data"]
    return evidence["deviation"]


def _check(graph, cases=EXAMPLES):
    def check(record):
        assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
        assert record["revision"] == analysis._digest(graph)
        assert record["result_sha256"] == analysis._digest(record["result"])
        assert record["file_sha256"].keys() == record["result"].keys() == graph["outputs"].keys()
        values, errors = {}, {}
        for s, node in zip(record["steps"], graph["nodes"], strict=True):
            assert s["id"] == node["id"] and s["operator"] == node["operator"] and s["status"] == "succeeded"
            assert s["port_sha256"] == {k: analysis._digest(v) for k, v in s["outputs"].items()}
            values[node["id"]] = s["outputs"]
        for node in graph["nodes"]:
            name = node["id"]
            if name not in library.METHODS:
                continue
            inputs = {k: values[v.split(".")[0]]["form"] for k, v in node["inputs"].items()}
            text = record["result"][name]
            assert values["write_" + name] == {"csv": text}
            assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
            errors[name] = check_values(name, cases[name], node["params"], inputs, values[name], text)
        assert errors.keys() == library.METHODS.keys()
        return errors

    return check


def _build(ws, graph, raw):
    rev = ws.save(json.dumps(graph))["revision"]
    return ws.build(rev, json.dumps(raw))["capsule_id"]


def test_forecast_frozen(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs()
    terms = ("operonsi-forecast", "info.missing_code", "编号", "sample_key", "info.encoders")
    record_property("forecast_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph), terms, "OPERONSI_FORECAST_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_forecast_interfaces(analysts, official, tmp_path, record_property):
    cases = dict.fromkeys(library.METHODS, "original")
    graph, raw = graph_and_inputs(cases)
    record_property("forecast_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph, cases)))


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_forecast_failure_before_export(workspace, tmp_path, name, record_property):
    graph, raw = graph_and_inputs({name: "original"})
    method = next(n for n in graph["nodes"] if n["id"] == name)
    if name == "interval":
        method["params"]["alpha"] = .1
        error = "No finite"
    elif name == "local_level":
        method["params"]["process_variance"] = 0
        error = "positive variances"
    else:
        table = fixture(name, "original")[0]["form"]
        if name == "binary_set":
            table["data"][-1][1] = 1.25
            error = "probabilities"
        elif name == "changepoints":
            table["data"][1][0] = None
            error = "complete series"
        else:
            table["data"][0][0] = -.5
            error = "integer symbols"
        raw["input_" + name] = csv_text(table)
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    cap = _build(workspace, graph, raw)
    path = workspace.capsules / cap / "plan.json"
    original = path.read_bytes()
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    failed = workspace.result(cap, exc.value.details["run_id"], include_failed=True)["record"]
    assert failed["status"] == "failed" and error in failed["error"]["message"]
    assert [s["id"] for s in failed["steps"]] == [n["id"] for n in graph["nodes"][:-1]]
    assert [s["status"] for s in failed["steps"]] == ["succeeded"] * len(raw) + ["failed"]
    assert "result" not in failed and "file_sha256" not in failed
    assert path.read_bytes() == original and not list(workspace.base.parent.glob(".rt-*"))
    record_property("forecast_failure", validation.canonical(dict(
        name=name, expected=error, acceptance=False, record=failed)).decode())


def test_forecast_delegated(pair, official, tmp_path, record_property):
    out, peer, _ = pair
    ws = out.workspace
    for wheel in (official[0], library.build(tmp_path / "wheels")):
        install_library(ws.data, wheel)
    cases = dict(EXAMPLES, viterbi="rare", binary_set="median")
    graph, raw = graph_and_inputs(cases)
    cap = _build(ws, graph, raw)
    original = ws.run(cap, retain_forms=True)
    run = out.prepare(cap, peer.target, "prediction-check", retain_forms=True)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    assert peer.execute(request)["state"] == "succeeded"
    assert out.prepare(cap, peer.target, "prediction-check", retain_forms=True) == run
    assert peer.usage()["usage"]["accepted_runs"] == 1
    result = out.collect(run, peer.target, peer.fetch(request))
    assert result == ws.result(cap, run) and result["run_id"] != original["run_id"]
    assert result["capsule_id"] == cap and result["steps"] == original["steps"]
    assert result["result"] == original["result"]
    check = _check(graph, cases)
    assert check(original) == check(result)
    record_property("forecast_delegated", validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, baseline=original, delegated=result, accepted=1)).decode())


def test_forecast_revision_and_resume(workspace, tmp_path, monkeypatch, record_property):
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    graph, raw = graph_and_inputs()
    cap = _build(workspace, graph, raw)
    original = workspace.run(cap, retain_forms=True)
    _check(graph)(original)
    node, = (n for n in graph["nodes"] if n["id"] == "interval")
    node["params"]["alpha"] = .25
    changed = _build(workspace, graph, raw)
    revised = workspace.run(changed, retain_forms=True)
    _check(graph)(revised)
    assert changed != cap and revised["revision"] != original["revision"]
    changed_steps = [a["id"] for a, b in zip(original["steps"], revised["steps"], strict=True) if a != b]
    assert changed_steps == ["interval", "write_interval"]
    assert [k for k in original["result"] if original["result"][k] != revised["result"][k]] == ["interval"]
    with monkeypatch.context() as patch:
        _fail_at(patch, 12)
        with pytest.raises(analysis.AnalysisError) as exc:
            workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    old = exc.value.details["run_id"]
    failed = workspace.result(cap, old, include_failed=True)["record"]
    assert "result" not in failed and failed["steps"][:11] == original["steps"][:11]
    with monkeypatch.context() as patch:
        calls = _fail_at(patch, 100)
        resumed = workspace.run(cap, retain_forms=True, resume_from=old)
        assert calls == [n["operator"]["operator_id"] for n in original["steps"][11:]]
    assert resumed["resume_from"] == old and resumed["reused_steps"] == 11
    assert resumed["steps"] == original["steps"] and resumed["result"] == original["result"]
    assert workspace.result(cap, old, include_failed=True)["record"] == failed
    replay = workspace.run(cap, retain_forms=True)
    assert replay == dict(original, run_id=replay["run_id"])
    assert len({old, resumed["run_id"], replay["run_id"], original["run_id"], revised["run_id"]}) == 5
    record_property("forecast_revision", validation.canonical(dict(
        acceptance=False, original=original, revised=revised, changed=changed_steps,
        interrupted=failed, resumed=resumed, executed=calls, replay=replay)).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_FORECAST_PEER"), reason="Requires the opposite system's frozen inputs")
def test_forecast_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs()
    record_property("forecast_peer", cross_system(tmp_path, "OPERONSI_FORECAST_PEER", library, graph, raw, _check(graph)))

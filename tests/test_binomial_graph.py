"""Binomial intervals and immutable runs under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os

import pytest

from csv_workflow import cross_system, csv_text, frozen_replay, three_interfaces
from operonsi import analysis
from operonsi.capsules import validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_binomial_library as library
from test_analysis_checkpoints import _fail_at
from test_analysis_delegation import pair
from test_analysis_surfaces import analysts, provisioned
from test_official_form_formats import _node, official, workspace
from test_binomial_evidence import EXTREME, fixture, verify
from test_influence_graph import check_csv


def table():
    form = fixture("standard")[0]["form"]
    form["axis_info"] = {"sample": ["sid"]}
    form["info"] = {key: form["info"][key] for key in ("missing_code", "sid", "representation")}
    return form


def settings(method="clopper_pearson"):
    return fixture("extreme", method)[1]


def graph_and_inputs(method="clopper_pearson"):
    ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
               operator_id="binomial.interval")
    nodes = [_node("read_table", "input.observations", format="csv_header", info_columns="sid",
                   representation="counts"),
             dict(id="interval", operator=ref, inputs={"form": "read_table.form"}, params=settings(method)),
             _node("to_csv", "interval.form")]
    graph = dict(graph_id="binomial_limits", inputs={"observations": dict(type="text", file="counts.csv")},
                 nodes=nodes, outputs={"interval": "to_csv.csv"})
    return graph, {"observations": csv_text(table())}


def check_values(form, params, outputs, text):
    check_csv(text, outputs["form"])
    return verify("csv", form, params, outputs)["deviation"]


def _check(graph):
    def check(record):
        assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
        assert record["revision"] == analysis._digest(graph)
        assert record["result_sha256"] == analysis._digest(record["result"])
        assert record["file_sha256"].keys() == record["result"].keys() == {"interval"}
        for step, node in zip(record["steps"], graph["nodes"], strict=True):
            assert step["status"] == "succeeded" and step["operator"] == node["operator"] and step["id"] == node["id"]
            assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
        reader, interval, writer = record["steps"]
        assert reader["outputs"]["form"] == table()
        text = record["result"]["interval"]
        assert writer["outputs"] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"]["interval"]
        params = graph["nodes"][1]["params"]
        assert params["confidence"] == EXTREME
        return {"interval": check_values(table(), params, interval["outputs"], text)}

    return check


def _build(ws, graph, raw):
    revision = ws.save(json.dumps(graph))["revision"]
    return ws.build(revision, json.dumps(raw))["capsule_id"]


def test_binomial_frozen_after_uninstall(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs()
    terms = ("operonsi-binomial", "info.missing_code", "样本", "confirm_binomial", "info.encoders")
    record_property("binomial_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph), terms, "OPERONSI_BINOMIAL_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_binomial_interfaces(analysts, official, tmp_path, record_property):
    graph, raw = graph_and_inputs("jeffreys")
    record_property("binomial_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph)))


@pytest.mark.parametrize("change, reason", [("missing", "integer counts"), ("duplicate", "distinct"),
                                            ("over", "integer counts"), ("unconfirmed", "confirmation"),
                                            ("property", "representation=counts"), ("zero", "integer counts"),
                                            ("confidence", "confidence"), ("same", "distinct")])
def test_binomial_invalid_graph(workspace, tmp_path, change, reason, record_property):
    graph, raw = graph_and_inputs()
    form = table()
    params = graph["nodes"][1]["params"]
    if change == "duplicate":
        form["info"]["sid"][0] = "1"
    elif change == "missing":
        form["data"][2][1] = None
    elif change == "over":
        form["data"][1][0] = 8
    elif change == "zero":
        form["data"][0][1] = 0
    elif change == "property":
        graph["nodes"][0]["params"].pop("representation")
    elif change == "confidence":
        params["confidence"] = 1
    elif change == "same":
        params["trials"] = params["successes"]
    else:
        params["confirm_binomial"] = False
    raw["observations"] = csv_text(form)
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    cap = _build(workspace, graph, raw)
    plan = workspace.capsules / cap / "plan.json"
    before = plan.read_bytes()
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    record = workspace.result(cap, exc.value.details["run_id"], include_failed=True)["record"]
    assert [s["id"] for s in record["steps"]] == ["read_table", "interval"]
    assert [s["status"] for s in record["steps"]] == ["succeeded", "failed"]
    assert reason in record["error"]["message"] and record["status"] == "failed"
    assert "result" not in record and "file_sha256" not in record
    assert plan.read_bytes() == before and not list(workspace.base.parent.glob(".rt-*"))
    record_property("binomial_invalid", validation.canonical(dict(
        acceptance=False, case=change, expected=reason, record=record)).decode())


def test_binomial_delegated(pair, official, tmp_path, record_property):
    out, peer, _ = pair
    ws = out.workspace
    for wheel in (official[0], library.build(tmp_path / "wheels")):
        install_library(ws.data, wheel)
    graph, raw = graph_and_inputs("wilson")
    cap = _build(ws, graph, raw)
    baseline = ws.run(cap, retain_forms=True)
    deviations = _check(graph)(baseline)
    run = out.prepare(cap, peer.target, "binomial-check", retain_forms=True)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    assert peer.execute(request)["state"] == "succeeded"
    assert out.prepare(cap, peer.target, "binomial-check", retain_forms=True) == run
    assert peer.usage()["usage"]["accepted_runs"] == 1
    result = out.collect(run, peer.target, peer.fetch(request))
    assert result == ws.result(cap, run) and result["run_id"] != baseline["run_id"]
    assert result["capsule_id"] == cap and result["steps"] == baseline["steps"]
    assert result["result"] == baseline["result"] and _check(graph)(result) == deviations
    record_property("binomial_delegated", validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, baseline=baseline, delegated=result,
        deviations=deviations, accepted=1)).decode())


def test_binomial_revision_and_resume(workspace, tmp_path, monkeypatch, record_property):
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    runs = []
    for method in ("agresti_coull", "wald"):
        graph, raw = graph_and_inputs(method)
        cap = _build(workspace, graph, raw)
        record = workspace.run(cap, retain_forms=True)
        _check(graph)(record)
        runs.append(record)
    a, b = runs
    assert a["revision"] != b["revision"] and a["capsule_id"] != b["capsule_id"]
    changed = [x["id"] for x, y in zip(a["steps"], b["steps"], strict=True) if x != y]
    assert changed == ["interval", "to_csv"]
    assert a["result_sha256"] != b["result_sha256"]
    cap = a["capsule_id"]
    with monkeypatch.context() as patch:
        called = _fail_at(patch, 3)
        with pytest.raises(analysis.AnalysisError) as exc:
            workspace.run(cap, retain_forms=True)
        assert exc.value.code == "step_failed" and called[-1] == "operonsi-seed.to_csv"
    old = exc.value.details["run_id"]
    failed = workspace.result(cap, old, include_failed=True)["record"]
    assert "result" not in failed and failed["steps"][:2] == a["steps"][:2]
    with monkeypatch.context() as patch:
        called = _fail_at(patch, 100)
        resumed = workspace.run(cap, retain_forms=True, resume_from=old)
        assert called == [s["operator"]["operator_id"] for s in a["steps"][2:]]
    assert resumed["resume_from"] == old and resumed["reused_steps"] == 2
    assert resumed["steps"] == a["steps"] and resumed["result"] == a["result"]
    assert workspace.result(cap, old, include_failed=True)["record"] == failed
    replay = workspace.run(cap, retain_forms=True)
    assert len({old, resumed["run_id"], replay["run_id"], a["run_id"], b["run_id"]}) == 5
    assert replay == dict(a, run_id=replay["run_id"])
    assert all(workspace.result(r["capsule_id"], r["run_id"]) == r for r in runs)
    record_property("binomial_revision", validation.canonical(dict(
        acceptance=False, original=a, revised=b, changed=changed, injected_failure=failed,
        resumed=resumed, executed=called, replay=replay)).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_BINOMIAL_PEER"), reason="Requires a pinned opposite-system export")
def test_binomial_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs()
    record_property("binomial_peer", cross_system(
        tmp_path, "OPERONSI_BINOMIAL_PEER", library, graph, raw, _check(graph)))

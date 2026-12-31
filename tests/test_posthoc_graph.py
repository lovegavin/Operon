"""Directional rank branches and immutable runs under docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os

import pytest

from csv_workflow import cross_system, frozen_replay, three_interfaces
from operonsi import analysis
from operonsi.capsules import validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_posthoc_library as library
from test_analysis_checkpoints import _fail_at
from test_analysis_delegation import pair
from test_analysis_surfaces import analysts, provisioned
from test_official_form_formats import _node, official, workspace
from test_posthoc_evidence import fixture, verify


def table():
    form = fixture("ordered")[0]["form"]
    form["axis_info"] = {"sample": ["sid", "arm"]}
    form["info"] = {key: form["info"][key] for key in ("missing_code", "sid", "arm")}
    return form


def csv_text(form):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["sid", "arm", "height", "weight"])
    for sid, arm, row in zip(form["info"]["sid"], form["info"]["arm"], form["data"], strict=True):
        writer.writerow([sid, arm, *row])
    return stream.getvalue()


def settings(name, side="less"):
    return fixture("ordered", side if name == "conover" else "two-sided", "holm")[1]


def graph_and_inputs(side="less"):
    nodes = [_node("read_table", "input.observations", format="csv_header", info_columns="sid,arm")]
    outputs = {}
    for name in library.METHODS:
        ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
                   operator_id="posthoc."+name)
        nodes.append(dict(id=name, operator=ref, inputs={"form": "read_table.form"}, params=settings(name, side)))
    for name in library.METHODS:
        nodes.append(dict(_node("to_csv", name+".form"), id="write_"+name))
        outputs[name] = "write_"+name+".csv"
    graph = dict(graph_id="rank_comparisons", inputs={"observations": dict(type="text", file="groups.csv")},
                 nodes=nodes, outputs=outputs)
    return graph, {"observations": csv_text(table())}


def check_values(name, form, params, outputs, text):
    import pandas as pd

    check = verify(name, "ordered", form, params, outputs)
    output = outputs["form"]
    fields = output["axis_info"]["sample"]
    labels = output["labels"]["feature"]
    frame = pd.read_csv(StringIO(text), dtype={k: str for k in fields}, keep_default_na=False,
                        float_precision="round_trip")
    assert list(frame) == sorted(labels, key=labels.get)+fields
    for k in fields:
        assert frame.pop(k).tolist() == output["info"][k]
    assert frame.values.tolist() == output["data"]
    return check["deviation"]


def _check(graph):
    def check(record):
        assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
        assert record["revision"] == analysis._digest(graph)
        assert record["result_sha256"] == analysis._digest(record["result"])
        assert record["file_sha256"].keys() == record["result"].keys() == library.METHODS.keys()
        values, deviations = {}, {}
        for step, node in zip(record["steps"], graph["nodes"], strict=True):
            assert step["status"] == "succeeded" and step["operator"] == node["operator"] and step["id"] == node["id"]
            assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
            values[step["id"]] = step["outputs"]
        assert values["read_table"]["form"] == table()
        for node in graph["nodes"][1:3]:
            name = node["id"]
            text = record["result"][name]
            assert values["write_" + name] == {"csv": text}
            assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
            deviations[name] = check_values(name, table(), node["params"], values[name], text)
        return deviations

    return check


def _build(ws, graph, raw):
    revision = ws.save(json.dumps(graph))["revision"]
    return ws.build(revision, json.dumps(raw))["capsule_id"]


def test_posthoc_frozen_after_uninstall(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs()
    terms = ("operonsi-posthoc", "info.missing_code", "样本", "group_order", "info.encoders")
    record_property("posthoc_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph), terms, "OPERONSI_POSTHOC_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_posthoc_interfaces(analysts, official, tmp_path, record_property):
    graph, raw = graph_and_inputs("greater")
    record_property("posthoc_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph)))


@pytest.mark.parametrize("change, reason", [("missing", "complete finite"), ("duplicate", "Duplicate sample"),
                                            ("order", "every observed"), ("unconfirmed", "independent"),
                                            ("blank_group", "nonempty text"), ("constant", "No rank variation")])
def test_posthoc_invalid_graph(workspace, tmp_path, change, reason, record_property):
    graph, raw = graph_and_inputs()
    form = table()
    if change == "duplicate":
        form["info"]["sid"][0] = "1"
    elif change == "blank_group":
        form["info"]["arm"][-1] = ""
    elif change == "missing":
        form["data"][2][1] = None
    elif change == "constant":
        for row in form["data"]:
            row[0] = 1
    elif change == "order":
        graph["nodes"][1]["params"]["group_order"] = "A,B"
    else:
        graph["nodes"][1]["params"]["confirm_independent"] = False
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
    assert [s["id"] for s in record["steps"]] == ["read_table", "conover"]
    assert [s["status"] for s in record["steps"]] == ["succeeded", "failed"]
    assert reason in record["error"]["message"] and record["status"] == "failed"
    assert "result" not in record and "file_sha256" not in record
    assert plan.read_bytes() == before and not list(workspace.base.parent.glob(".rt-*"))
    record_property("posthoc_invalid", validation.canonical(dict(
        acceptance=False, case=change, expected=reason, record=record)).decode())


def test_posthoc_delegated(pair, official, tmp_path, record_property):
    out, peer, _ = pair
    ws = out.workspace
    for wheel in (official[0], library.build(tmp_path / "wheels")):
        install_library(ws.data, wheel)
    graph, raw = graph_and_inputs("two-sided")
    cap = _build(ws, graph, raw)
    baseline = ws.run(cap, retain_forms=True)
    deviations = _check(graph)(baseline)
    run = out.prepare(cap, peer.target, "posthoc-check", retain_forms=True)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    assert peer.execute(request)["state"] == "succeeded"
    assert out.prepare(cap, peer.target, "posthoc-check", retain_forms=True) == run
    assert peer.usage()["usage"]["accepted_runs"] == 1
    result = out.collect(run, peer.target, peer.fetch(request))
    assert result == ws.result(cap, run) and result["run_id"] != baseline["run_id"]
    assert result["capsule_id"] == cap and result["steps"] == baseline["steps"]
    assert result["result"] == baseline["result"] and _check(graph)(result) == deviations
    record_property("posthoc_delegated", validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, baseline=baseline, delegated=result,
        deviations=deviations, accepted=1)).decode())


def test_posthoc_revision_and_resume(workspace, tmp_path, monkeypatch, record_property):
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    runs = []
    for side in ("less", "greater"):
        graph, raw = graph_and_inputs(side)
        cap = _build(workspace, graph, raw)
        record = workspace.run(cap, retain_forms=True)
        _check(graph)(record)
        runs.append(record)
    a, b = runs
    assert a["revision"] != b["revision"] and a["capsule_id"] != b["capsule_id"]
    changed = [x["id"] for x, y in zip(a["steps"], b["steps"], strict=True) if x != y]
    assert changed == ["conover", "write_conover"]
    assert a["result_sha256"] != b["result_sha256"]
    cap = a["capsule_id"]
    with monkeypatch.context() as patch:
        called = _fail_at(patch, 3)
        with pytest.raises(analysis.AnalysisError) as exc:
            workspace.run(cap, retain_forms=True)
        assert exc.value.code == "step_failed" and called[-1] == "posthoc.dunn"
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
    record_property("posthoc_revision", validation.canonical(dict(
        acceptance=False, original=a, revised=b, changed=changed, injected_failure=failed,
        resumed=resumed, executed=called, replay=replay)).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_POSTHOC_PEER"), reason="Requires a pinned opposite-system export")
def test_posthoc_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs()
    record_property("posthoc_peer", cross_system(
        tmp_path, "OPERONSI_POSTHOC_PEER", library, graph, raw, _check(graph)))

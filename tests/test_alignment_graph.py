"""ID joins and immutable runs under docs/protocol/capsule-run.md."""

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
from scripts import build_alignment_library as library
from test_analysis_checkpoints import _fail_at
from test_analysis_delegation import pair
from test_analysis_surfaces import analysts, provisioned
from test_official_form_formats import _node, official, workspace
from test_alignment_evidence import verify


def tables(how):
    ids = ["001", "1", "甲,站", "9007199254740992", "9007199254740993", "A "]
    other = [ids[i] for i in (3, 2, 4, 1, 5, 0)]
    if how != "exact":
        other[1] = "extra"
    values = {}
    for side, keys in (("left", ids), ("right", other)):
        labels = {"sample": {str(i): i for i in range(len(keys))}, "feature": {"score": 0, "amount": 1}}
        data = [[float(i + (0 if side == "left" else 10)), None if i == 0 else -i / 8]
                for i in range(len(keys))]
        data[2][1] = 2**53 + 1
        data[3][1] = 16777217.0
        values[side] = dict(dims=["sample", "feature"], labels=labels, data=data,
                            axis_info={"sample": ["sid"]}, info=dict(sid=keys, missing_code=None))
    return values


def settings(how):
    return dict(how=how, left_key="sid", right_key="sid", prefix="R.")


def graph_and_inputs(how="left"):
    ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
               operator_id="alignment.join")
    readers = [dict(_node("read_table", "input." + side, format="csv_header",
                         columns="score,amount", info_columns="sid"), id="read_" + side)
               for side in ("left", "right")]
    method = dict(id="join", operator=ref, inputs={"left": "read_left.form", "right": "read_right.form"},
                  params=settings(how))
    graph = dict(graph_id="sample_join", inputs={k: dict(type="text", file=k + ".csv") for k in ("left", "right")},
                 nodes=[*readers, method, _node("to_csv", "join.form")], outputs={"join": "to_csv.csv"})
    return graph, {k: csv_text(form) for k, form in tables(how).items()}


def check_values(inputs, params, outputs, text):
    how = params["how"]
    assert validation.canonical(inputs) == validation.canonical(tables(how))
    error = verify("CSV", inputs, params, outputs)["deviation"]
    header, *rows = csv.reader(StringIO(text, newline=""), strict=True)
    assert header == ["score", "amount", "R.score", "R.amount", "sid"]
    form = outputs["form"]
    assert [r[-1] for r in rows] == form["info"]["sid"]
    assert [r[:-1] for r in rows] == [["" if x is None else str(x) for x in r] for r in form["data"]]
    assert rows[-3][2] == "10.0" and rows[-2][2] == "12.0" and rows[-2][3] == str(2**53 + 1)
    if how == "left":
        assert rows[2][2:4] == ["", ""] and rows[2][-1] == "甲,站"
    elif how == "inner":
        assert len(rows) == 5 and "甲,站" not in form["info"]["sid"]
    return error


def _check(graph):
    def check(record):
        assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
        assert record["revision"] == analysis._digest(graph)
        assert record["result_sha256"] == analysis._digest(record["result"])
        assert record["file_sha256"].keys() == record["result"].keys() == {"join"}
        for step, node in zip(record["steps"], graph["nodes"], strict=True):
            assert step["status"] == "succeeded" and step["operator"] == node["operator"] and step["id"] == node["id"]
            assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
        left, right, join, writer = record["steps"]
        inputs = {"left": left["outputs"]["form"], "right": right["outputs"]["form"]}
        text = record["result"]["join"]
        assert writer["outputs"] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"]["join"]
        return {"join": check_values(inputs, graph["nodes"][2]["params"], join["outputs"], text)}

    return check


def _build(ws, graph, raw):
    revision = ws.save(json.dumps(graph))["revision"]
    return ws.build(revision, json.dumps(raw))["capsule_id"]


def test_alignment_frozen_after_uninstall(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs()
    terms = ("operonsi-alignment", "info.missing_code", "样本", "left_key", "info.encoders")
    record_property("alignment_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph), terms, "OPERONSI_ALIGNMENT_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_alignment_interfaces(analysts, official, tmp_path, record_property):
    graph, raw = graph_and_inputs("inner")
    record_property("alignment_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph)))


@pytest.mark.parametrize("change,reason", [("duplicate", "distinct nonempty"), ("blank", "distinct nonempty"),
                                           ("exact", "identical ID sets"), ("prefix", "Duplicate output feature"),
                                           ("key", "unencoded"), ("disjoint", "No matching IDs")])
def test_alignment_invalid_graph(workspace, tmp_path, change, reason, record_property):
    graph, raw = graph_and_inputs("inner")
    params = graph["nodes"][2]["params"]
    right = tables("inner")["right"]
    if change == "duplicate":
        right["info"]["sid"][0] = "001"
    elif change == "blank":
        right["info"]["sid"][0] = " "
    elif change == "exact":
        params["how"] = "exact"
    elif change == "prefix":
        params.pop("prefix")
    elif change == "key":
        params["right_key"] = "score"
    else:
        right["info"]["sid"] = ["other" + s for s in right["info"]["sid"]]
    raw["right"] = csv_text(right)
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    cap = _build(workspace, graph, raw)
    plan = workspace.capsules / cap / "plan.json"
    before = plan.read_bytes()
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    record = workspace.result(cap, exc.value.details["run_id"], include_failed=True)["record"]
    assert [s["id"] for s in record["steps"]] == ["read_left", "read_right", "join"]
    assert [s["status"] for s in record["steps"]] == ["succeeded", "succeeded", "failed"]
    assert reason in record["error"]["message"] and record["status"] == "failed"
    assert "result" not in record and "file_sha256" not in record
    assert plan.read_bytes() == before and not list(workspace.base.parent.glob(".rt-*"))
    record_property("alignment_invalid", validation.canonical(dict(
        acceptance=False, case=change, expected=reason, record=record)).decode())


def test_alignment_delegated(pair, official, tmp_path, record_property):
    out, peer, _ = pair
    ws = out.workspace
    for wheel in (official[0], library.build(tmp_path / "wheels")):
        install_library(ws.data, wheel)
    graph, raw = graph_and_inputs("exact")
    cap = _build(ws, graph, raw)
    baseline = ws.run(cap, retain_forms=True)
    deviations = _check(graph)(baseline)
    run = out.prepare(cap, peer.target, "alignment-check", retain_forms=True)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    assert peer.execute(request)["state"] == "succeeded"
    assert out.prepare(cap, peer.target, "alignment-check", retain_forms=True) == run
    assert peer.usage()["usage"]["accepted_runs"] == 1
    result = out.collect(run, peer.target, peer.fetch(request))
    assert result == ws.result(cap, run) and result["run_id"] != baseline["run_id"]
    assert result["capsule_id"] == cap and result["steps"] == baseline["steps"]
    assert result["result"] == baseline["result"] and _check(graph)(result) == deviations
    record_property("alignment_delegated", validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, baseline=baseline, delegated=result,
        deviations=deviations, accepted=1)).decode())


def test_alignment_revision_and_resume(workspace, tmp_path, monkeypatch, record_property):
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    runs = []
    for method in ("left", "inner"):
        graph, raw = graph_and_inputs(method)
        cap = _build(workspace, graph, raw)
        record = workspace.run(cap, retain_forms=True)
        _check(graph)(record)
        runs.append(record)
    a, b = runs
    assert a["revision"] != b["revision"] and a["capsule_id"] != b["capsule_id"]
    changed = [x["id"] for x, y in zip(a["steps"], b["steps"], strict=True) if x != y]
    assert changed == ["join", "to_csv"]
    assert a["result_sha256"] != b["result_sha256"]
    cap = a["capsule_id"]
    with monkeypatch.context() as patch:
        called = _fail_at(patch, 3)
        with pytest.raises(analysis.AnalysisError) as exc:
            workspace.run(cap, retain_forms=True)
        assert exc.value.code == "step_failed" and called[-1] == "alignment.join"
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
    record_property("alignment_revision", validation.canonical(dict(
        acceptance=False, original=a, revised=b, changed=changed, injected_failure=failed,
        resumed=resumed, executed=called, replay=replay)).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_ALIGNMENT_PEER"), reason="Requires a pinned opposite-system export")
def test_alignment_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs()
    record_property("alignment_peer", cross_system(
        tmp_path, "OPERONSI_ALIGNMENT_PEER", library, graph, raw, _check(graph)))

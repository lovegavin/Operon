"""Annotation expansion and immutable runs under docs/protocol/capsule-run.md."""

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
from scripts import build_annotation_library as library
from test_analysis_checkpoints import _fail_at
from test_analysis_delegation import pair
from test_analysis_surfaces import analysts, provisioned
from test_official_form_formats import _node, official, workspace
from test_annotation_evidence import verify


def table():
    info = dict(missing_code=None, sid=["001", "1", "甲,站", "A", "A ", "9007199254740993"],
                tags=["A#2|A|A", "||", "0|001|1", "", ' a|"b,c"|d ', "甲||乙"])
    labels = dict(sample={str(i): i for i in range(6)}, feature={"value": 0, "score": 1})
    data = [[2**53 + 1, None], [0.0, -1.0], [1.0, -0.0], [2.0, None], [3.0, 4.5], [5.0, 2**80 + 5]]
    return dict(dims=["sample", "feature"], data=data, info=info, labels=labels,
                axis_info={"sample": ["sid", "tags"]})


def settings(mode):
    return dict(axis="sample", field="tags", separator="|", empty=mode)


def _csv(f):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["sid", "tags", "value", "score"])
    writer.writerows([sid, tags, *row] for sid, tags, row in zip(
        f["info"]["sid"], f["info"]["tags"], f["data"], strict=True))
    return stream.getvalue()


def graph_and_inputs(mode="keep"):
    ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
               operator_id="annotation.expand")
    reader = _node("read_table", "input.data", format="csv_header", columns="value,score", info_columns="sid,tags")
    method = dict(id="expand", operator=ref, inputs={"form": "read_table.form"}, params=settings(mode))
    graph = dict(graph_id="split_items", inputs={"data": dict(type="text", file="items.csv")},
                 nodes=[reader, method, _node("to_csv", "expand.form")], outputs={"expand": "to_csv.csv"})
    return graph, {"data": _csv(table())}


def check_values(inputs, params, outputs, text):
    import pandas as pd

    assert validation.canonical(inputs) == validation.canonical({"form": table()})
    error = verify("CSV", inputs, params, outputs)["deviation"]
    result = pd.read_csv(StringIO(text, newline=""), dtype=str, keep_default_na=False)
    assert list(result) == ["value", "score", "sid", "tags"]
    form = outputs["form"]
    assert result["sid"].tolist() == form["info"]["sid"]
    assert result["tags"].tolist() == form["info"]["tags"]
    assert result[["value", "score"]].values.tolist() == [
        ["" if x is None else str(x) for x in row] for row in form["data"]]
    first = [str(2**53 + 1), "", "001"]
    assert result.iloc[:3].values.tolist() == [first + [item] for item in ("A#2", "A", "A")]
    assert result.iloc[-1].tolist() == ["5.0", str(2**80 + 5), "9007199254740993", "乙"]
    keep = params["empty"] == "keep"
    assert len(result) == (16 if keep else 11)
    assert sum(result["tags"] == "") == (5 if keep else 0)
    assert outputs["summary"]["item_index"][-1] == 2
    return error


def _check(graph):
    def check(record):
        assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
        assert record["revision"] == analysis._digest(graph)
        assert record["result_sha256"] == analysis._digest(record["result"])
        assert record["file_sha256"].keys() == record["result"].keys() == {"expand"}
        for step, node in zip(record["steps"], graph["nodes"], strict=True):
            assert step["status"] == "succeeded" and step["operator"] == node["operator"] and step["id"] == node["id"]
            assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
        reader, method, writer = record["steps"]
        inputs = {"form": reader["outputs"]["form"]}
        text = record["result"]["expand"]
        assert writer["outputs"] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"]["expand"]
        return {"expand": check_values(inputs, graph["nodes"][1]["params"], method["outputs"], text)}

    return check


def _build(ws, graph, raw):
    revision = ws.save(json.dumps(graph))["revision"]
    return ws.build(revision, json.dumps(raw))["capsule_id"]


def test_annotation_frozen_after_uninstall(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs()
    terms = ("operonsi-annotation", "info.missing_code", "样本", "separator", "info.encoders")
    record_property("annotation_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph), terms, "OPERONSI_ANNOTATION_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_annotation_interfaces(analysts, official, tmp_path, record_property):
    graph, raw = graph_and_inputs("drop")
    record_property("annotation_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph)))


@pytest.mark.parametrize("change,reason", [("axis", "sample or feature"), ("key", "Bind the selected"),
                                           ("wrong", "Bind the selected"), ("separator", "nonempty literal"),
                                           ("empty", "No items remain"), ("mode", "keep or drop")])
def test_annotation_invalid_graph(workspace, tmp_path, change, reason, record_property):
    graph, raw = graph_and_inputs("drop")
    params = graph["nodes"][1]["params"]
    if change == "axis":
        params["axis"] = "rows"
    elif change == "key":
        params["field"] = "value"
    elif change == "wrong":
        params["axis"] = "feature"
    elif change == "separator":
        params["separator"] = ""
    elif change == "mode":
        params["empty"] = "ignore"
    else:
        f = table()
        f["info"]["tags"] = ["", "", "|", "||", "", ""]
        raw["data"] = _csv(f)
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    cap = _build(workspace, graph, raw)
    plan = workspace.capsules / cap / "plan.json"
    before = plan.read_bytes()
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    record = workspace.result(cap, exc.value.details["run_id"], include_failed=True)["record"]
    assert [s["id"] for s in record["steps"]] == ["read_table", "expand"]
    assert [s["status"] for s in record["steps"]] == ["succeeded", "failed"]
    assert reason in record["error"]["message"] and record["status"] == "failed"
    assert "result" not in record and "file_sha256" not in record
    assert plan.read_bytes() == before and not list(workspace.base.parent.glob(".rt-*"))
    record_property("annotation_invalid", validation.canonical(dict(
        acceptance=False, case=change, expected=reason, record=record)).decode())


def test_annotation_delegated(pair, official, tmp_path, record_property):
    out, peer, _ = pair
    ws = out.workspace
    for wheel in (official[0], library.build(tmp_path / "wheels")):
        install_library(ws.data, wheel)
    graph, raw = graph_and_inputs("drop")
    cap = _build(ws, graph, raw)
    baseline = ws.run(cap, retain_forms=True)
    deviations = _check(graph)(baseline)
    run = out.prepare(cap, peer.target, "annotation-check", retain_forms=True)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    assert peer.execute(request)["state"] == "succeeded"
    assert out.prepare(cap, peer.target, "annotation-check", retain_forms=True) == run
    assert peer.usage()["usage"]["accepted_runs"] == 1
    result = out.collect(run, peer.target, peer.fetch(request))
    assert result == ws.result(cap, run) and result["run_id"] != baseline["run_id"]
    assert result["capsule_id"] == cap and result["steps"] == baseline["steps"]
    assert result["result"] == baseline["result"] and _check(graph)(result) == deviations
    record_property("annotation_delegated", validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, baseline=baseline, delegated=result,
        deviations=deviations, accepted=1)).decode())


def test_annotation_revision_and_resume(workspace, tmp_path, monkeypatch, record_property):
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    runs = []
    for method in ("keep", "drop"):
        graph, raw = graph_and_inputs(method)
        cap = _build(workspace, graph, raw)
        record = workspace.run(cap, retain_forms=True)
        _check(graph)(record)
        runs.append(record)
    a, b = runs
    assert a["revision"] != b["revision"] and a["capsule_id"] != b["capsule_id"]
    changed = [x["id"] for x, y in zip(a["steps"], b["steps"], strict=True) if x != y]
    assert changed == ["expand", "to_csv"]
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
    record_property("annotation_revision", validation.canonical(dict(
        acceptance=False, original=a, revised=b, changed=changed, injected_failure=failed,
        resumed=resumed, executed=called, replay=replay)).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_ANNOTATION_PEER"), reason="Requires a pinned opposite-system export")
def test_annotation_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs()
    record_property("annotation_peer", cross_system(
        tmp_path, "OPERONSI_ANNOTATION_PEER", library, graph, raw, _check(graph)))

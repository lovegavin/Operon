"""Verify three-table joins, audit, revision and exchange under docs/protocol/capsule-run.md."""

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
from scripts import build_partial_library as library
from test_analysis_delegation import pair
from test_analysis_surfaces import analysts, provisioned
from test_official_form_formats import _node, official, workspace
from test_partial_evidence import NAME, PORTS, fixture, verify


def graph_and_inputs(case):
    tables, params = fixture(case, csv=True)
    readers = [dict(_node("read_table", "input." + k, format="csv_header", info_columns="sid"),
                    id="read_" + k) for k in sorted(PORTS)]
    ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
               operator_id="partial.pearson")
    method = dict(id=NAME, operator=ref, inputs={k: "read_" + k + ".form" for k in PORTS}, params=params)
    writer = dict(_node("to_csv", NAME + ".form"), id="write_" + NAME)
    graph = dict(graph_id="partial_join", inputs={k: dict(type="text", file=k + ".csv") for k in PORTS},
                 nodes=[*readers, method, writer], outputs={NAME: "write_" + NAME + ".csv"})
    return graph, {k: csv_text(tables[k]) for k in PORTS}


def check_tables(case, inputs, values, text):
    import pandas as pd

    tables, params = fixture(case, csv=True)
    for k, original in tables.items():
        info = dict(sid=original["info"]["sid"], missing_code=None)
        assert inputs[k] == dict(original, axis_info={"sample": ["sid"]}, info=info)
    check = verify(case, inputs, params, values)
    if case == "redundant":
        assert inputs["left"]["info"]["sid"] == inputs["right"]["info"]["sid"][::-1]
        assert values["summary"]["design_rank"] == 2 and values["summary"]["df"] == 6
        assert [row[3] for row in values["form"]["data"]] == [6, 6]
    form = values["form"]
    names = [params["left_label"], params["right_label"]]
    csv = pd.read_csv(StringIO(text), dtype=dict.fromkeys(names, str), keep_default_na=False,
                      float_precision="round_trip")
    assert list(csv) == ["r", "t", "p", "df", *names]
    for col in names:
        assert csv.pop(col).tolist() == form["info"][col]
    assert csv.values.tolist() == form["data"]
    return check


def _check(graph, case):
    def check(record):
        assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
        assert record["revision"] == analysis._digest(graph)
        assert record["result_sha256"] == analysis._digest(record["result"])
        assert record["file_sha256"].keys() == record["result"].keys() == {NAME}
        values = {}
        for step, node in zip(record["steps"], graph["nodes"], strict=True):
            assert step["status"] == "succeeded" and step["operator"] == node["operator"] and step["id"] == node["id"]
            assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
            values[step["id"]] = step["outputs"]
        inputs = {k: values["read_" + k]["form"] for k in PORTS}
        text = record["result"][NAME]
        assert values["write_" + NAME] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"][NAME]
        return {NAME: check_tables(case, inputs, values[NAME], text)["deviation"]}

    return check


def test_partial_frozen_after_uninstall(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs("redundant")
    terms = ("partial.pearson", "Pearson", "info.missing_code", "偏相关", "controls")
    record_property("partial_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph, "redundant"),
        terms, "OPERONSI_PARTIAL_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_partial_interfaces(analysts, official, tmp_path, record_property):
    graph, raw = graph_and_inputs("mean_shared")
    record_property("partial_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph, "mean_shared")))


@pytest.mark.parametrize("change,reason", [("duplicate", "distinct nonempty text sample IDs"),
                                           ("unmatched", "Sample ID sets do not match"),
                                           ("label", "Feature mismatch")])
def test_partial_invalid_join(workspace, tmp_path, change, reason, record_property):
    graph, raw = graph_and_inputs("ordered")
    if change == "label":
        graph["nodes"][3]["params"].pop("pairing")
    else:
        controls = fixture("ordered", csv=True)[0]["controls"]
        ids = controls["info"]["sid"]
        ids[1] = ids[0] if change == "duplicate" else "unmatched"
        raw["controls"] = csv_text(controls)
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    revision = workspace.save(json.dumps(graph))["revision"]
    cap = workspace.build(revision, json.dumps(raw))["capsule_id"]
    path = workspace.capsules / cap / "plan.json"
    before = path.read_bytes()
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    record = workspace.result(cap, exc.value.details["run_id"], include_failed=True)["record"]
    assert [(s["id"], s["status"]) for s in record["steps"]] == [
        *(("read_" + key, "succeeded") for key in sorted(PORTS)), (NAME, "failed")]
    assert reason in record["error"]["message"] and record["status"] == "failed"
    assert "result" not in record and "file_sha256" not in record
    assert path.read_bytes() == before and not list(workspace.base.parent.glob(".rt-*"))
    record_property("partial_invalid_join", validation.canonical(dict(
        acceptance=False, case=change, expected=reason, record=record)).decode())


def test_partial_delegated(pair, official, tmp_path, record_property):
    out, peer, _ = pair
    ws = out.workspace
    for wheel in (official[0], library.build(tmp_path / "wheels")):
        install_library(ws.data, wheel)
    graph, raw = graph_and_inputs("by_label")
    revision = ws.save(json.dumps(graph))["revision"]
    cap = ws.build(revision, json.dumps(raw))["capsule_id"]
    baseline = ws.run(cap, retain_forms=True)
    deviations = _check(graph, "by_label")(baseline)
    run = out.prepare(cap, peer.target, "partial-join", retain_forms=True)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    assert peer.execute(request)["state"] == "succeeded"
    assert out.prepare(cap, peer.target, "partial-join", retain_forms=True) == run
    assert peer.usage()["usage"]["accepted_runs"] == 1
    result = out.collect(run, peer.target, peer.fetch(request))
    assert result == ws.result(cap, run) and result["run_id"] != baseline["run_id"]
    assert result["capsule_id"] == cap and result["steps"] == baseline["steps"]
    assert result["result"] == baseline["result"] and _check(graph, "by_label")(result) == deviations
    record_property("partial_delegated", validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, baseline=baseline, delegated=result,
        deviations=deviations, accepted=1)).decode())


def test_partial_revision(workspace, tmp_path, record_property):
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    runs = []
    for case in ("missing", "complete"):
        graph, raw = graph_and_inputs(case)
        rev = workspace.save(json.dumps(graph))["revision"]
        cap = workspace.build(rev, json.dumps(raw))["capsule_id"]
        record = workspace.run(cap, retain_forms=True)
        _check(graph, case)(record)
        runs.append(record)
    a, b = runs
    assert a["revision"] != b["revision"] and a["capsule_id"] != b["capsule_id"]
    assert a["steps"][:3] == b["steps"][:3] and a["result_sha256"] != b["result_sha256"]
    assert a["steps"][3]["outputs"]["summary"]["imputed"] == 5
    assert b["steps"][3]["outputs"]["summary"]["n"] == 6
    replay = workspace.run(a["capsule_id"], retain_forms=True)
    assert replay["run_id"] != a["run_id"] and replay == dict(a, run_id=replay["run_id"])
    assert all(workspace.result(r["capsule_id"], r["run_id"]) == r for r in runs)
    record_property("partial_revision", validation.canonical(dict(
        acceptance=False, original=a, revised=b, replay=replay)).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_PARTIAL_PEER"), reason="Requires a pinned opposite-system export")
def test_partial_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs("redundant")
    record_property("partial_peer", cross_system(
        tmp_path, "OPERONSI_PARTIAL_PEER", library, graph, raw, _check(graph, "redundant")))

"""Probability branches, recomputation and explicit resume under docs/protocol/capsule-run.md."""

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
from scripts import build_partial_library as partial
from scripts import build_probability_library as library
from test_analysis_checkpoints import _fail_at
from test_analysis_delegation import pair
from test_analysis_surfaces import analysts, provisioned
from test_influence_graph import check_csv
from test_official_form_formats import _node, official, workspace
from test_partial_graph import check_tables, graph_and_inputs as partial_graph
from test_probability_evidence import CASES, CORRECTION, FISHER, IDS, P, STOREY, verify


def table():
    rows = [[i-3, x, x or 1e-9, (i+1)/9] for i, x in enumerate(P)]
    return dict(dims=["sample", "feature"], data=rows, axis_info={"sample": ["sid"]},
                info=dict(sid=IDS.copy(), missing_code=None),
                labels={"sample": {str(i): i for i in range(len(IDS))},
                        "feature": {"score": 0, "P": 1, "first": 2, "second": 3}})


def settings(name, method="bh", column="P"):
    if name == FISHER:
        return dict(sample_key="sid", columns="second, first", confirm_independent=True)
    params = dict(sample_key="sid", confirm_raw=True, column=column)
    if name == STOREY:
        params["lambda"] = 0.5
    else:
        params.update(method=method, alpha=0.05, missing="reject")
    return params


def _method(name, parent, params):
    ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
               operator_id="probability." + name)
    return dict(id=name, operator=ref, inputs={"form": parent + ".form"}, params=params)


def graph_and_inputs(method="bh"):
    nodes = [_node("read_table", "input.tests", format="csv_header", info_columns="sid"),
             _method(FISHER, "read_table", settings(FISHER)),
             _method(STOREY, "read_table", settings(STOREY)),
             _method(CORRECTION, FISHER, settings(CORRECTION, method, "p"))]
    outputs = {}
    for name in (FISHER, STOREY, CORRECTION):
        nodes.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    graph = dict(graph_id="probabilities", inputs={"tests": dict(type="text", file="tests.csv")},
                 nodes=nodes, outputs=outputs)
    return graph, {"tests": csv_text(table())}


def check_values(name, form, params, outputs, csv):
    index = CASES[STOREY].index((0.5, "multicolumn")) if name == STOREY else 0
    check = verify(name, {"form": form}, params, outputs, index)
    check_csv(csv, outputs["form"])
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
        for node in graph["nodes"][1:4]:
            name = node["id"]
            source = values[node["inputs"]["form"].split(".")[0]]["form"]
            text = record["result"][name]
            assert values["write_" + name] == {"csv": text}
            assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
            deviations[name] = check_values(name, source, node["params"], values[name], text)
        return deviations

    return check


def _build(ws, graph, raw):
    revision = ws.save(json.dumps(graph))["revision"]
    return ws.build(revision, json.dumps(raw))["capsule_id"]


def test_probability_frozen_after_uninstall(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs()
    terms = ("operonsi-probability", "info.missing_code", "样本", "sample_key", "info.encoders")
    record_property("probability_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph), terms, "OPERONSI_PROBABILITY_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_probability_interfaces(analysts, official, tmp_path, record_property):
    graph, raw = graph_and_inputs("by")
    record_property("probability_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph)))


@pytest.mark.parametrize("change, reason", [("zero", "Fisher requires"), ("duplicate", "distinct nonempty"),
                                            ("repeat", "Conflicting representation"), ("unconfirmed", "confirmation"),
                                            ("statistic", "wrong p-value column")])
def test_probability_invalid_graph(workspace, tmp_path, change, reason, record_property):
    graph, raw = graph_and_inputs()
    attempted = ["read_table", FISHER]
    if change in ("duplicate", "zero"):
        form = table()
        if change == "duplicate":
            form["info"]["sid"][0] = IDS[1]
        else:
            form["data"][3][2] = 0.0
        raw = {"tests": csv_text(form)}
    elif change == "repeat":
        graph["nodes"][2]["inputs"]["form"] = CORRECTION + ".form"
        graph["nodes"][2]["params"]["column"] = "adjusted_p"
        attempted.extend([CORRECTION, "write_" + FISHER, STOREY])
    elif change == "statistic":
        attempted.extend([STOREY, CORRECTION])
        graph["nodes"][3]["params"]["column"] = "chi2"
    else:
        graph["nodes"][1]["params"]["confirm_independent"] = False
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    cap = _build(workspace, graph, raw)
    plan = workspace.capsules / cap / "plan.json"
    before = plan.read_bytes()
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    record = workspace.result(cap, exc.value.details["run_id"], include_failed=True)["record"]
    assert [s["id"] for s in record["steps"]] == attempted
    assert [s["status"] for s in record["steps"]] == ["succeeded"]*(len(attempted)-1) + ["failed"]
    assert reason in record["error"]["message"] and record["status"] == "failed"
    assert "result" not in record and "file_sha256" not in record
    assert plan.read_bytes() == before and not list(workspace.base.parent.glob(".rt-*"))
    record_property("probability_invalid", validation.canonical(dict(
        acceptance=False, case=change, expected=reason, record=record)).decode())


def test_probability_delegated(pair, official, tmp_path, record_property):
    out, peer, _ = pair
    ws = out.workspace
    for wheel in (official[0], library.build(tmp_path / "wheels")):
        install_library(ws.data, wheel)
    graph, raw = graph_and_inputs("holm")
    cap = _build(ws, graph, raw)
    baseline = ws.run(cap, retain_forms=True)
    deviations = _check(graph)(baseline)
    run = out.prepare(cap, peer.target, "probability-check", retain_forms=True)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    assert peer.execute(request)["state"] == "succeeded"
    assert out.prepare(cap, peer.target, "probability-check", retain_forms=True) == run
    assert peer.usage()["usage"]["accepted_runs"] == 1
    result = out.collect(run, peer.target, peer.fetch(request))
    assert result == ws.result(cap, run) and result["run_id"] != baseline["run_id"]
    assert result["capsule_id"] == cap and result["steps"] == baseline["steps"]
    assert result["result"] == baseline["result"] and _check(graph)(result) == deviations
    record_property("probability_delegated", validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, baseline=baseline, delegated=result,
        deviations=deviations, accepted=1)).decode())


def test_probability_revision_and_resume(workspace, tmp_path, monkeypatch, record_property):
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    runs = []
    for method in ("bh", "bonferroni"):
        graph, raw = graph_and_inputs(method)
        cap = _build(workspace, graph, raw)
        record = workspace.run(cap, retain_forms=True)
        _check(graph)(record)
        runs.append(record)
    a, b = runs
    assert a["revision"] != b["revision"] and a["capsule_id"] != b["capsule_id"]
    changed = [x["id"] for x, y in zip(a["steps"], b["steps"], strict=True) if x != y]
    assert changed == [CORRECTION, "write_" + CORRECTION]
    assert a["result_sha256"] != b["result_sha256"]
    cap = a["capsule_id"]
    with monkeypatch.context() as patch:
        called = _fail_at(patch, 4)
        with pytest.raises(analysis.AnalysisError) as exc:
            workspace.run(cap, retain_forms=True)
        assert exc.value.code == "step_failed" and called[-1] == "probability." + CORRECTION
    old = exc.value.details["run_id"]
    failed = workspace.result(cap, old, include_failed=True)["record"]
    assert "result" not in failed and failed["steps"][:3] == a["steps"][:3]
    with monkeypatch.context() as patch:
        called = _fail_at(patch, 100)
        resumed = workspace.run(cap, retain_forms=True, resume_from=old)
        assert called == [s["operator"]["operator_id"] for s in a["steps"][3:]]
    assert resumed["resume_from"] == old and resumed["reused_steps"] == 3
    assert resumed["steps"] == a["steps"] and resumed["result"] == a["result"]
    assert workspace.result(cap, old, include_failed=True)["record"] == failed
    replay = workspace.run(cap, retain_forms=True)
    assert len({old, resumed["run_id"], replay["run_id"], a["run_id"], b["run_id"]}) == 5
    assert replay == dict(a, run_id=replay["run_id"])
    assert all(workspace.result(r["capsule_id"], r["run_id"]) == r for r in runs)
    record_property("probability_revision", validation.canonical(dict(
        acceptance=False, original=a, revised=b, changed=changed, injected_failure=failed,
        resumed=resumed, executed=called, replay=replay)).decode())


def test_probability_after_partial(workspace, tmp_path, record_property):
    import pandas as pd

    for builder in (library, partial):
        install_library(workspace.data, builder.build(tmp_path / "wheels"))
    install(workspace.data)
    graph, raw = partial_graph("redundant")
    params = dict(settings(CORRECTION, "holm", "p"), sample_key="left_id")
    graph["nodes"].extend([_method(CORRECTION, "pearson", params),
                           dict(_node("to_csv", CORRECTION + ".form"), id="adjusted")])
    graph["outputs"]["corrected"] = "adjusted.csv"
    cap = _build(workspace, graph, raw)
    record = workspace.run(cap, retain_forms=True)
    steps = {s["id"]: s["outputs"] for s in record["steps"]}
    inputs = {k: steps["read_" + k]["form"] for k in raw}
    base = check_tables("redundant", inputs, steps["pearson"], record["result"]["pearson"])
    form = steps["pearson"]["form"]
    check = verify(CORRECTION, {"form": form}, params, steps[CORRECTION], 0)
    result = pd.read_csv(StringIO(record["result"]["corrected"]), float_precision="round_trip")
    assert list(result) == ["r", "t", "p", "df", "adjusted_p", "significant", "left_id", "right_id"]
    for key in ("left_id", "right_id"):
        assert result.pop(key).tolist() == form["info"][key]
    assert result.values.tolist() == steps[CORRECTION]["form"]["data"]
    record_property("probability_partial", validation.canonical(dict(
        acceptance=False, record=record, deviations=[base["deviation"], check["deviation"]])).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_PROBABILITY_PEER"), reason="Requires a pinned opposite-system export")
def test_probability_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs()
    record_property("probability_peer", cross_system(
        tmp_path, "OPERONSI_PROBABILITY_PEER", library, graph, raw, _check(graph)))

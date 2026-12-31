"""Verify log-link fits through the graph surfaces in docs/protocol/capsule-run.md."""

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
from scripts import build_glm_library as library
from test_analysis_checkpoints import _fail_at
from test_analysis_delegation import pair
from test_analysis_surfaces import analysts, provisioned
from test_glm_evidence import COUNTS, FIELDS, fixture, verify
from test_official_form_formats import _node, official, workspace


def graph_and_inputs(case="missing_group"):
    sources = {"counts": "poisson", "positive": "gamma"}
    readers, fits, writers = [], [], []
    files, raw, outputs = {}, {}, {}
    for source, model in sources.items():
        files[source] = dict(type="text", file=source + ".csv")
        raw[source] = csv_text(fixture(model, case)[0]["form"])
        readers.append(dict(_node("read_table", "input." + source, format="csv_header", info_columns="sid"),
                            id="read_" + source))
    for name in sorted(library.METHODS):
        source = "counts" if name in COUNTS else "positive"
        inputs, params = fixture(name, case)
        assert csv_text(inputs["form"]) == raw[source]
        ref = dict(library_id="operonsi-glm", library_version="1.0.0", operator_id="glm." + name)
        fits.append(dict(id=name, operator=ref, inputs={"form": "read_" + source + ".form"}, params=params))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    return dict(graph_id="log_models", inputs=files, nodes=readers + fits + writers, outputs=outputs), raw


def check_values(name, case, params, form, outputs, text):
    original = fixture(name, case)[0]["form"]
    assert form == dict(original, axis_info={"sample": ["sid"]},
                        info=dict(sid=original["info"]["sid"], missing_code=None))
    evidence = verify(name, case, {"form": form}, params, outputs)
    header, *rows = csv.reader(StringIO(text, newline=""), strict=True)
    assert header == [*FIELDS, params["output_key"]]
    assert [r[-1] for r in rows] == outputs["summary"]["terms"]
    assert [[float(x) if x else None for x in r[:-1]] for r in rows] == outputs["form"]["data"]
    if case in ("missing_group", "missing_x"):
        assert outputs["summary"]["excluded_ids"] == ["甲", "r9", "r17", "r24"]
        assert outputs["summary"]["n"] == 68
    assert all((r[3] == "") == (r[-1] in outputs["summary"]["p_underflow"]) for r in rows)
    return evidence["deviation"]


def _check(graph, case="missing_group"):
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
            form = values[node["inputs"]["form"].split(".")[0]]["form"]
            text = record["result"][name]
            assert values["write_" + name] == {"csv": text}
            assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
            errors[name] = check_values(name, case, node["params"], form, values[name], text)
        assert errors.keys() == library.METHODS.keys()
        return errors

    return check


def _build(ws, graph, raw):
    rev = ws.save(json.dumps(graph))["revision"]
    return ws.build(rev, json.dumps(raw))["capsule_id"]


def test_glm_frozen(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs()
    terms = ("operonsi-glm", "info.missing_code", "剔除", "log_p", "categorical", "max_iter")
    record_property("glm_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph), terms, "OPERONSI_GLM_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_glm_interfaces(analysts, official, tmp_path, record_property):
    graph, raw = graph_and_inputs("complete")
    record_property("glm_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph, "complete")))


@pytest.mark.parametrize("name", sorted(library.METHODS))
@pytest.mark.parametrize("change", ["invalid_response", "iteration"])
def test_glm_failure_before_export(workspace, tmp_path, name, change, record_property):
    graph, raw = graph_and_inputs("complete")
    node, = (n for n in graph["nodes"] if n["id"] == name)
    # Isolate one model so a sibling on the same data cannot fail first.
    graph["nodes"] = [graph["nodes"][int(name not in COUNTS)], node,
                      next(n for n in graph["nodes"] if n["id"] == "write_" + name)]
    source = "counts" if name in COUNTS else "positive"
    graph["inputs"] = {source: graph["inputs"][source]}
    raw = {source: raw[source]}
    graph["outputs"] = {name: graph["outputs"][name]}
    if change == "iteration":
        node["params"]["max_iter"] = 1
        error = "did not converge"
    else:
        f = fixture(name, "complete")[0]["form"]
        f["data"][0][1] = 1.5 if name in COUNTS else 0
        raw[source] = csv_text(f)
        error = "integer counts" if name in COUNTS else "strictly positive"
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
    assert [s["id"] for s in failed["steps"]] == ["read_" + source, name]
    assert [s["status"] for s in failed["steps"]] == ["succeeded", "failed"]
    assert "result" not in failed and "file_sha256" not in failed
    assert path.read_bytes() == original and not list(workspace.base.parent.glob(".rt-*"))
    record_property("glm_failure", validation.canonical(dict(
        case=change, name=name, expected=error, acceptance=False, record=failed)).decode())


def test_glm_delegated(pair, official, tmp_path, record_property):
    out, peer, _ = pair
    ws = out.workspace
    for wheel in (official[0], library.build(tmp_path / "wheels")):
        install_library(ws.data, wheel)
    graph, raw = graph_and_inputs("missing_x")
    cap = _build(ws, graph, raw)
    original = ws.run(cap, retain_forms=True)
    run = out.prepare(cap, peer.target, "regression-check", retain_forms=True)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    assert peer.execute(request)["state"] == "succeeded"
    assert out.prepare(cap, peer.target, "regression-check", retain_forms=True) == run
    assert peer.usage()["usage"]["accepted_runs"] == 1
    result = out.collect(run, peer.target, peer.fetch(request))
    assert result == ws.result(cap, run) and result["run_id"] != original["run_id"]
    assert result["capsule_id"] == cap and result["steps"] == original["steps"]
    assert result["result"] == original["result"]
    check = _check(graph, "missing_x")
    assert check(original) == check(result)
    record_property("glm_delegated", validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, baseline=original, delegated=result, accepted=1)).decode())


def test_glm_revision_and_resume(workspace, tmp_path, monkeypatch, record_property):
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    graph, raw = graph_and_inputs()
    cap = _build(workspace, graph, raw)
    original = workspace.run(cap, retain_forms=True)
    _check(graph)(original)
    node, = (n for n in graph["nodes"] if n["id"] == "gamma")
    node["params"]["confidence"] = 0.90
    changed = _build(workspace, graph, raw)
    revised = workspace.run(changed, retain_forms=True)
    _check(graph)(revised)
    assert changed != cap and revised["revision"] != original["revision"]
    changed_steps = [a["id"] for a, b in zip(original["steps"], revised["steps"], strict=True) if a != b]
    assert changed_steps == ["gamma", "write_gamma"]
    assert [k for k in original["result"] if original["result"][k] != revised["result"][k]] == ["gamma"]
    with monkeypatch.context() as patch:
        _fail_at(patch, 8)
        with pytest.raises(analysis.AnalysisError) as exc:
            workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    old = exc.value.details["run_id"]
    failed = workspace.result(cap, old, include_failed=True)["record"]
    assert "result" not in failed and failed["steps"][:7] == original["steps"][:7]
    with monkeypatch.context() as patch:
        calls = _fail_at(patch, 100)
        resumed = workspace.run(cap, retain_forms=True, resume_from=old)
        assert calls == [n["operator"]["operator_id"] for n in original["steps"][7:]]
    assert resumed["resume_from"] == old and resumed["reused_steps"] == 7
    assert resumed["steps"] == original["steps"] and resumed["result"] == original["result"]
    assert workspace.result(cap, old, include_failed=True)["record"] == failed
    replay = workspace.run(cap, retain_forms=True)
    assert replay == dict(original, run_id=replay["run_id"])
    assert len({old, resumed["run_id"], replay["run_id"], original["run_id"], revised["run_id"]}) == 5
    record_property("glm_revision", validation.canonical(dict(
        acceptance=False, original=original, revised=revised, changed=changed_steps,
        interrupted=failed, resumed=resumed, executed=calls, replay=replay)).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_GLM_PEER"), reason="Requires the opposite system's frozen inputs")
def test_glm_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs()
    record_property("glm_peer", cross_system(tmp_path, "OPERONSI_GLM_PEER", library, graph, raw, _check(graph)))

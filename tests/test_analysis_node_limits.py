"""Long graph execution and receipt boundaries under docs/protocol/capsule-run.md."""

from pathlib import Path
import json

import pytest

from operonsi import analysis, analysis_delegation, workspace_actions
from operonsi.capsules import validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_forecast_library as library
from test_analysis_checkpoints import _fail_at
from test_forecast_evidence import verify
from test_official_form_formats import _node, official, workspace


def _chain(count):
    nodes = [dict(_node("read_table", "input.raw", format="csv_header", info_columns="sid"), id="read")]
    operator = dict(library_id="operonsi-forecast", library_version="1.0.0", operator_id="forecast.local_level")
    for i in range(count-2):
        nodes.append(dict(id="fit_" + str(i), operator=operator, inputs={"form": nodes[-1]["id"] + ".form"},
                          params=dict(sample_key="sid", value="filtered_mean" if i else "x",
                                      process_variance=.125, observation_variance=.25)))
    nodes.append(_node("to_csv", nodes[-1]["id"] + ".form"))
    return dict(graph_id="deep", inputs=dict(raw=dict(type="text", file="level.csv")),
                nodes=nodes, outputs=dict(table="to_csv.csv"))


def test_full_length_chain_resume_and_exchange(workspace, tmp_path, monkeypatch, record_property):
    n = analysis.MAX_ANALYSIS_NODES
    assert n == 64
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    graph = _chain(n)
    revision = workspace.save(json.dumps(graph))["revision"]
    assert workspace.show(revision)["graph"] == dict(graph, inputs={"raw": {"type": "text"}})
    portable = workspace.export_graph(json.dumps(graph))["document"]
    assert "level.csv" not in portable
    assert workspace.import_graph(portable)["graph"]["nodes"] == graph["nodes"]
    too_many = _chain(n+1)
    for method in (workspace.save, workspace.export_graph):
        with pytest.raises(analysis.AnalysisError, match="At most 64") as exc:
            method(json.dumps(too_many))
        assert exc.value.code == "invalid_graph"
    with pytest.raises(analysis.AnalysisError, match="At most 64"):
        workspace.import_graph(json.dumps(dict(too_many, inputs={"raw": {"type": "text"}})))
    rows = workspace.list()["graphs"]
    assert len(rows) == 1 and rows[0]["node_count"] == n and rows[0]["revision"] == revision
    cap = workspace.build(revision, json.dumps({"raw": "sid,x\n001,2\n1,4\n甲,-1\n"}))["capsule_id"]
    baseline = workspace.run(cap, retain_forms=True)
    assert len(baseline["steps"]) == n and baseline["result"]["table"]
    deviations = []
    for i in range(1, n-1):
        inputs = {"form": baseline["steps"][i-1]["outputs"]["form"]}
        outputs = baseline["steps"][i]["outputs"]
        evidence = verify("local_level", str(i), inputs, graph["nodes"][i]["params"], outputs)
        deviations.append(evidence["deviation"])
    with monkeypatch.context() as patch:
        _fail_at(patch, n)
        with pytest.raises(analysis.AnalysisError) as exc:
            workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    prior = exc.value.details["run_id"]
    failed = workspace.result(cap, prior, include_failed=True)["record"]
    assert "result" not in failed and failed["steps"][:-1] == baseline["steps"][:-1]
    with monkeypatch.context() as patch:
        calls = _fail_at(patch, n+1)
        replay = workspace.run(cap, retain_forms=True, resume_from=prior)
    assert calls == ["operonsi-seed.to_csv"] and replay["reused_steps"] == n-1
    assert replay["steps"] == baseline["steps"] and replay["result"] == baseline["result"]
    assert workspace.result(cap, prior, include_failed=True)["record"] == failed
    assert workspace.result(cap, replay["run_id"]) == replay
    assert not list(workspace.base.parent.glob(".rt-*"))
    record_property("node_limit", validation.canonical(dict(
        acceptance=False, graph=graph, original=baseline, interrupted=failed, resumed=replay,
        deviations=deviations, rejected_nodes=n+1, executed=calls)).decode())


def test_consistent_progress_and_resume_limits():
    n = analysis.MAX_ANALYSIS_NODES
    studio = (Path(__file__).resolve().parents[1] / "src/web/v0/studio/app.js").read_text(encoding="utf8")
    assert f"const MAX_ANALYSIS_NODES = {n};" in studio
    assert workspace_actions.MAX_ANALYSIS_NODES == analysis_delegation.MAX_ANALYSIS_NODES == n
    cap, run, source = "cap_" + "c"*64, "run_" + "a"*32, "run_" + "b"*32
    for count in (17, n, n+1):
        prior = dict(count=count-1, run_id=source, sha256="0"*64)
        request = dict(target="peer", run_id=run, capsule_id=cap, resume=prior)
        graph = _chain(count)
        live = dict(completed=count-1, total=count, reused=count-1,
                    current=count, operator=graph["nodes"][-1]["operator"])
        assert analysis_delegation._valid_progress(live, request, graph) == (count <= n)
        group = analysis._group_graph("group", "value")
        group["nodes"] = [dict(group["nodes"][0], id=f"read_{i}") for i in range(count)]
        args = dict(graph=json.dumps(group))
        row = dict(graph_id="checked", revision="0"*64, current=True, name="checked",
                   node_count=count, edge_count=count, input_count=1, output_count=0)
        history = dict(graphs=[row], capsules=[], jobs=[])
        if count <= n:
            assert analysis._valid_resume(prior, run)
            assert analysis_delegation._check_request(request, "peer") == (cap, run)
            workspace_actions.validate("save", args)
            workspace_actions.validate_result("list", {}, history)
        else:
            with pytest.raises(analysis.AnalysisError):
                workspace_actions.validate("save", args)
            with pytest.raises(analysis.AnalysisError):
                workspace_actions.validate_result("list", {}, history)
            prior["count"] = count
            assert not analysis._valid_resume(prior, run)
            with pytest.raises(analysis.AnalysisError):
                analysis_delegation._check_request(request, "peer")

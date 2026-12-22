"""Synthetic CSV checks for the fixed execution path in docs/protocol/capsule-run.md."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from operon.capsules import interpreter


@pytest.fixture
def plan():
    operators = {}
    for name in ("table.group", "report.summary", "chart.bar"):
        folder = Path(__file__).resolve().parents[1] / "library" / "tables" / name
        metadata = json.loads((folder / "operator.json").read_bytes())
        operators[name, "1.0.0"] = metadata, (folder / "operator.py").read_bytes().decode()
    graph = {
        "graph_id": "sales",
        "inputs": {"sales": {"type": "text", "file": "monthly.csv"}},
        "nodes": [
            {"id": "report", "operator": {"name": "report.summary", "version": "1.0.0"},
             "params": {}, "inputs": {"groups": "totals.groups"}},
            {"id": "plot", "operator": {"name": "chart.bar", "version": "1.0.0"},
             "params": {}, "inputs": {"groups": "totals.groups"}},
            {"id": "totals", "operator": {"name": "table.group", "version": "1.0.0"},
             "params": {"group": "store", "value": "price"}, "inputs": {"csv": "input.sales"}},
        ],
        "outputs": {"chart": "plot.svg", "summary": "report.report"},
    }
    return graph, {"sales": "store,price\nA,2\nB,1\nA,4\nA,\n"}, operators


def _digest(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def test_real_fanout_isolated_reruns_and_digests(plan, monkeypatch, tmp_path):
    graph, inputs, operators = plan
    real_run = subprocess.run
    calls = []

    def observe(argv, **options):
        directory = Path(options["cwd"])
        assert directory.is_dir() and directory.parent.parent == tmp_path
        assert len(list(directory.parent.iterdir())) == len(operators)
        assert options["env"] == {"HOME": str(directory), "TMPDIR": str(directory)}
        assert argv[:5] == [sys.executable, "-I", "-B", "-S", "-c"]
        assert options["timeout"] > 0
        calls.append((directory, json.loads(options["input"])))
        return real_run(argv, **options)

    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", observe)
    monkeypatch.chdir(tmp_path)
    first = interpreter.execute(*plan, tmp_path)
    assert first["status"] == "succeeded", first
    assert not list(tmp_path.iterdir())
    assert interpreter.execute(*plan, tmp_path) == first
    assert not list(tmp_path.iterdir())
    assert len(calls) == len({directory for directory, _ in calls}) == 6
    assert calls[0][0].parent != calls[3][0].parent
    steps = first["steps"]
    assert [step["id"] for step in steps] == ["totals", "plot", "report"]
    groups = [{"group": "A", "count": 2, "sum": 6, "mean": 3},
              {"group": "B", "count": 1, "sum": 1, "mean": 1}]
    assert steps[0]["outputs"] == {"groups": groups}
    assert calls[0][1]["inputs"] == {"csv": inputs["sales"]}
    assert calls[0][1]["params"] == graph["nodes"][2]["params"]
    for index, step in enumerate(steps):
        assert step["status"] == "succeeded"
        assert step["operator"]["version"] == "1.0.0"
        metadata, source = operators[step["operator"]["name"], "1.0.0"]
        assert calls[index][1]["source"] == source
        if index:
            assert calls[index][1]["inputs"] == {"groups": groups}
            assert calls[index][1]["params"] == {}
        assert step["source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
        assert step["metadata_sha256"] == _digest(metadata)
        assert step["outputs_sha256"] == _digest(step["outputs"])
    assert first["result"] == {"chart": steps[1]["outputs"]["svg"],
                               "summary": steps[2]["outputs"]["report"]}
    assert "<svg" in first["result"]["chart"] and '"A"' in first["result"]["summary"]
    assert first["result_sha256"] == _digest(first["result"])


@pytest.mark.parametrize("change", ["metadata", "source", "identity", "assets", "environment"])
def test_reject_before_assembly(plan, change, tmp_path):
    _, _, operators = plan
    key = ("chart.bar", "1.0.0")
    metadata, source = operators[key]
    if change == "metadata":
        metadata["outputs"]["svg"] = "json"
    elif change == "source":
        operators[key] = metadata, source + "\n# edited\n"
    elif change == "identity":
        operators["chart.bar", "1.0.1"] = operators.pop(key)
    else:
        metadata[change] = ["unsupported"]
    with pytest.raises(ValueError):
        interpreter.check_trusted(operators)
    result = interpreter.execute(*plan, tmp_path / "cache")
    assert result["status"] == "failed" and result["steps"] == []
    assert result["error"]["code"] == "invalid_plan" and "result" not in result
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("change", ["extra", "wrong_type", "params", "ports"])
def test_invalid_bindings(plan, tmp_path, change):
    graph, inputs, _ = plan
    if change == "extra":
        inputs["other"] = "unexpected"
    elif change == "wrong_type":
        inputs["sales"] = 1
    elif change == "params":
        graph["nodes"][0]["params"]["other"] = 1
    else:
        graph["nodes"][1]["inputs"]["groups"] = "input.sales"
    response = interpreter.execute(*plan, tmp_path / "cache")
    assert response["status"] == "failed" and response["steps"] == []
    assert not list(tmp_path.iterdir())


def test_last_environment_failure_cleans_and_runs_nothing(plan, monkeypatch, tmp_path):
    real_prepare = interpreter._prepare
    prepared = []

    def prepare(directory, metadata):
        prepared.append(directory)
        if len(prepared) == 3:
            raise OSError("cannot prepare final environment")
        return real_prepare(directory, metadata)

    monkeypatch.setattr(interpreter, "_prepare", prepare)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("step started early"))
    result = interpreter.execute(*plan, tmp_path)
    assert result["status"] == "failed" and result["steps"] == [] and len(prepared) == 3
    assert result["error"]["code"] == "environment_failed" and "result" not in result
    assert not list(tmp_path.iterdir())


def test_failed_second_use_stops_all_downstream_steps(plan, tmp_path):
    graph, inputs, _ = plan
    graph["inputs"]["other"] = {"type": "text", "file": "other.csv"}
    graph["nodes"].append({**graph["nodes"][2], "id": "zzz", "inputs": {"csv": "input.other"}})
    inputs["other"] = "store,price\nX,not-a-number\n"
    result = interpreter.execute(*plan, tmp_path)
    assert result["status"] == "failed" and "result" not in result
    assert [(s["id"], s["status"]) for s in result["steps"]] == [
        ("totals", "succeeded"), ("zzz", "failed")]
    assert "outputs" not in result["steps"][1]
    assert "expected a number" in result["error"]["message"]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("response", [b'{}', b'{"svg":12}', b'{"svg":"ok","extra":1}', b'bad'])
def test_invalid_worker_response_stops_graph(plan, tmp_path, monkeypatch, response):
    real_run = subprocess.run

    def simulate(argv, **kwargs):
        if json.loads(kwargs["input"])["params"]:
            return real_run(argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout=response)

    monkeypatch.setattr(subprocess, "run", simulate)
    result = interpreter.execute(*plan, tmp_path)
    assert result["status"] == "failed" and "result" not in result
    assert result["error"]["code"] == "step_failed" and len(result["steps"]) == 2
    assert not list(tmp_path.iterdir())


def test_timeout_cleans_run_cache(plan, tmp_path, monkeypatch):
    monkeypatch.setattr(interpreter, "_TIMEOUT_SECONDS", 0)
    result = interpreter.execute(*plan, tmp_path)
    assert result["status"] == "failed" and "result" not in result
    assert result["error"]["code"] == "step_timeout" and len(result["steps"]) == 1
    assert not list(tmp_path.iterdir())

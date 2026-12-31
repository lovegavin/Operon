"""Synthetic CSV checks for the fixed execution path in docs/protocol/capsule-run.md."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from operonsi.capsules import interpreter, python_runtime
from runtime_assets import install, runtime_path


@pytest.fixture(scope="module")
def runtime_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("declared-runtime")
    install(root)
    return root


@pytest.fixture
def plan():
    from operonsi.analysis import _catalog
    operators = _catalog()
    del operators["tables", "1.4.2", "table.m49_region"]
    graph = {
        "graph_id": "sales",
        "inputs": {"sales": {"type": "text", "file": "monthly.csv"}},
        "nodes": [
            {"id": "report", "operator": _table("report.summary"),
             "params": {}, "inputs": {"groups": "totals.form"}},
            {"id": "plot", "operator": _table("chart.bar"),
             "params": {}, "inputs": {"groups": "totals.form"}},
            {"id": "totals", "operator": _table("table.group"),
             "params": {"group": "store", "value": "price"}, "inputs": {"csv": "input.sales"}},
        ],
        "outputs": {"chart": "plot.svg", "summary": "report.report"},
    }
    return graph, {"sales": "store,price\nA,2\nB,1\nA,4\nA,\n"}, operators


def _table(operator):
    return {"library_id": "tables", "library_version": "1.4.2", "operator_id": operator}


def _digest(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def test_real_fanout_isolated_reruns_and_digests(plan, monkeypatch, tmp_path, runtime_root, record_property):
    from zipfile import ZipFile

    platform = "windows" if sys.platform == "win32" else "linux"
    with ZipFile(runtime_path()) as archive:
        binary = hashlib.sha256(archive.read(platform + "/" + python_runtime._EXECUTABLE)).hexdigest()
    graph, inputs, operators = plan
    real_run = subprocess.run
    calls, probes, checks = [], [], []

    def observe(argv, **options):
        directory = Path(options["env"]["HOME"])
        assert directory.is_dir() and directory.parent.parent == tmp_path
        assert len(list(directory.parent.iterdir())) == len(operators)
        expected = {"HOME": str(directory), "TMPDIR": str(directory)}
        if sys.platform == "win32":
            expected["SystemRoot"] = os.environ["SystemRoot"]
        assert options["env"] == expected and options["timeout"] > 0
        executable = python_runtime.executable(directory)
        assert argv[:5] == [str(executable), "-I", "-B", "-S", "-c"]
        assert not executable.samefile(sys.executable)
        assert hashlib.sha256(executable.read_bytes()).hexdigest() == binary
        if argv[-1] == python_runtime._PROBE:
            probes.append(directory)
        elif argv[-1] == python_runtime._IMPORTS:
            assert directory == probes[-1]
            checks.append(directory)
        else:
            assert argv[-1] == interpreter._WORKER
            assert checks == probes
            assert set(probes[-3:]) == set(directory.parent.iterdir())
            request = json.loads(options["input"])
            assert request["python_version"] == "3.12.16"
            calls.append((directory, request))
        return real_run(argv, **options)

    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", observe)
    monkeypatch.chdir(tmp_path)
    first = interpreter.execute(*plan, tmp_path, data=runtime_root)
    assert first["status"] == "succeeded", first
    assert not list(tmp_path.iterdir())
    assert interpreter.execute(*plan, tmp_path, data=runtime_root) == first
    assert not list(tmp_path.iterdir())
    assert len(calls) == len({directory for directory, _ in calls}) == 6
    assert calls[0][0].parent != calls[3][0].parent
    assert len(probes) == 6 and set(probes) == {directory for directory, _ in calls}
    record_property("isolated_fanout", json.dumps(dict(probes=len(probes), calls=len(calls),
                    version="3.12.16", executable_sha256=binary, runtime_sha256=hashlib.sha256(runtime_path().read_bytes()).hexdigest())))
    steps = first["steps"]
    assert [step["id"] for step in steps] == ["totals", "plot", "report"]
    groups = [{"group": "A", "count": 2, "sum": 6, "mean": 3},
              {"group": "B", "count": 1, "sum": 1, "mean": 1}]
    assert steps[0]["outputs"] == {"groups": groups}
    form = calls[1][1]["inputs"]["groups"]
    assert form == {"dims": ["sample", "feature"], "labels": {"sample": {"A": 0, "B": 1},
                    "feature": {"count": 0, "sum": 1, "mean": 2}}, "data": [[2, 6, 3], [1, 1, 1]],
                    "info": {"missing_code": None}, "axis_info": {}}
    assert calls[0][1]["inputs"] == {"csv": inputs["sales"]}
    assert calls[0][1]["params"] == graph["nodes"][2]["params"]
    for index, step in enumerate(steps):
        assert step["status"] == "succeeded"
        name = ("table.group", "chart.bar", "report.summary")[index]
        assert step["operator"] == _table(name)
        metadata, source = operators["tables", "1.4.2", name]
        assert calls[index][1]["source"] == source
        if index:
            assert calls[index][1]["inputs"] == {"groups": form}
            assert calls[index][1]["params"] == {}
        assert step["source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
        assert step["metadata_sha256"] == _digest(metadata)
        full = step["outputs"] if index else {**step["outputs"], "form": form}
        assert step["outputs_sha256"] == _digest(full)
        assert step["port_sha256"] == {k: _digest(v) for k, v in full.items()}
    assert first["result"] == {"chart": steps[1]["outputs"]["svg"],
                               "summary": steps[2]["outputs"]["report"]}
    assert "<svg" in first["result"]["chart"] and '"A"' in first["result"]["summary"]
    assert first["result_sha256"] == _digest(first["result"])


@pytest.mark.parametrize("change", ["metadata", "source", "identity", "library", "operator", "assets", "environment"])
def test_reject_before_assembly(plan, change, tmp_path):
    _, _, operators = plan
    key = ("tables", "1.4.2", "chart.bar")
    metadata, source = operators[key]
    if change == "metadata":
        metadata["outputs"]["svg"] = "json"
    elif change == "source":
        operators[key] = metadata, source + "\n# edited\n"
    elif change == "identity":
        operators["tables", "1.0.3", "chart.bar"] = operators.pop(key)
    elif change == "library":
        metadata["library_id"] = "other"
    elif change == "operator":
        metadata["operator_id"] = "report.summary"
    else:
        metadata[change] = ["unsupported"]
    with pytest.raises(ValueError):
        interpreter.check_trusted(operators)
    result = interpreter.execute(*plan, tmp_path / "cache")
    assert result["status"] == "failed" and result["steps"] == []
    assert result["error"]["code"] == "invalid_plan" and "result" not in result
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("ref", [
    {"name": "table.group", "version": "1.0.1"},
    {**_table("table.group"), "version": "1.0.1"},
    {**_table("table.group"), "library_id": "other"},
    {**_table("table.group"), "library_version": "1.0.3"},
    _table("report.summary"),
])
def test_mismatched_run_identity_cannot_be_verified_or_reused(plan, tmp_path, monkeypatch, ref, runtime_root):
    graph, inputs, operators = plan
    record = interpreter.execute(*plan, tmp_path, data=runtime_root)
    record.update(capsule_id="cap_" + "0" * 64, revision=_digest(graph), run_id="run_" + "0" * 32)
    interpreter.verify_record(record, graph, operators)
    record["steps"][0]["operator"] = ref
    with pytest.raises(ValueError, match="inconsistent run step"):
        interpreter.verify_record(record, graph, operators)
    monkeypatch.setattr(interpreter, "_run", lambda *a: pytest.fail("unexpected step"))
    result = interpreter.execute(graph, inputs, operators, tmp_path, data=runtime_root, reuse=record["steps"][:1])
    assert result["status"] == "failed" and not result["steps"]
    assert result["error"]["code"] == "resume_unavailable"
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


def test_last_environment_failure_cleans_and_runs_nothing(plan, monkeypatch, tmp_path, runtime_root):
    real_prepare = interpreter._prepare
    prepared = []

    def prepare(directory, metadata, data):
        prepared.append(directory)
        if len(prepared) == 3:
            raise OSError("cannot prepare final environment")
        return real_prepare(directory, metadata, data)

    monkeypatch.setattr(interpreter, "_prepare", prepare)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("step started early"))
    result = interpreter.execute(*plan, tmp_path, data=runtime_root)
    assert result["status"] == "failed" and result["steps"] == [] and len(prepared) == 3
    assert result["error"]["code"] == "environment_failed" and "result" not in result
    assert not list(tmp_path.iterdir())


def test_failed_second_use_stops_all_downstream_steps(plan, tmp_path, runtime_root):
    graph, inputs, _ = plan
    graph["inputs"]["other"] = {"type": "text", "file": "other.csv"}
    graph["nodes"].append({**graph["nodes"][2], "id": "zzz", "inputs": {"csv": "input.other"}})
    inputs["other"] = "store,price\nX,not-a-number\n"
    result = interpreter.execute(*plan, tmp_path, data=runtime_root)
    assert result["status"] == "failed" and "result" not in result
    assert [(s["id"], s["status"]) for s in result["steps"]] == [
        ("totals", "succeeded"), ("zzz", "failed")]
    assert "outputs" not in result["steps"][1]
    assert "expected a number" in result["error"]["message"]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("response", [
    b'{}', b'{"svg":12}', b'{"svg":"ok","extra":1}', b'bad',
    b'{"svg":"discarded","svg":"kept"}',
    b'{"svg":' + b'[' * 1500 + b']' * 1500 + b'}',
], ids=["missing", "wrong_type", "extra", "malformed", "duplicate", "deep"])
def test_invalid_worker_response_stops_graph(plan, tmp_path, monkeypatch, response, runtime_root):
    real_run = subprocess.run

    def simulate(argv, **kwargs):
        if argv[-1] in (python_runtime._PROBE, python_runtime._IMPORTS) or json.loads(kwargs["input"])["params"]:
            return real_run(argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout=response)

    monkeypatch.setattr(subprocess, "run", simulate)
    result = interpreter.execute(*plan, tmp_path, data=runtime_root)
    assert result["status"] == "failed" and "result" not in result
    assert result["error"]["code"] == "step_failed" and len(result["steps"]) == 2
    assert not list(tmp_path.iterdir())


def _expire_worker(monkeypatch):
    launch = subprocess.run

    def expire(argv, **options):
        if argv[-1] == interpreter._WORKER:
            options["timeout"] = 0
        return launch(argv, **options)

    monkeypatch.setattr(subprocess, "run", expire)


def test_timeout_cleans_run_cache(plan, tmp_path, monkeypatch, runtime_root):
    _expire_worker(monkeypatch)
    result = interpreter.execute(*plan, tmp_path, data=runtime_root)
    assert result["status"] == "failed" and "result" not in result
    assert result["error"]["code"] == "step_timeout" and len(result["steps"]) == 1
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("completed", [0, 1, 2])
@pytest.mark.parametrize("failure", ["io", "timeout"])
def test_failed_cancellation_check_keeps_a_readable_prefix(plan, completed, failure, tmp_path):
    from operonsi.analysis import AnalysisError, Workspace, _publish
    from operonsi.capsules.frozen import freeze, verify

    workspace = Workspace(tmp_path, {"username": "user", "created_at": "fixture"})
    frozen = freeze(*plan)
    capsule, run = frozen["capsule_id"], "run_" + "b" * 32
    directory = workspace.capsules / capsule
    _publish(directory / "plan.json", frozen)
    before = (directory / "plan.json").read_bytes()
    cache = workspace.base / "cache"
    checks = iter(range(completed + 1))

    def check():
        if next(checks) == completed:
            if failure == "timeout":
                raise subprocess.TimeoutExpired("check", 1)
            raise OSError("cannot read cancellation state")
        return False

    install(workspace.data)
    envelope = workspace._execute(capsule, run, *verify(frozen), cache, cancelled=check, data=workspace.data)
    record = envelope["record"]
    assert record["status"] == "failed" and "result" not in record
    assert len(record["steps"]) == completed and all(s["status"] == "succeeded" for s in record["steps"])
    assert not list(cache.iterdir()) and (directory / "plan.json").read_bytes() == before
    _publish(directory / "runs" / (run + ".json"), envelope)
    with pytest.raises(AnalysisError) as caught:
        workspace.result(capsule, run)
    assert caught.value.code == "cancellation_check_failed"
    assert caught.value.details["failed_step"] is None


def test_recover_after_cache_error_without_the_operator_library(plan, tmp_path, monkeypatch):
    from operonsi import analysis

    graph, inputs, _ = plan
    workspace = analysis.Workspace(tmp_path, {"username": "user", "created_at": "fixture"})
    install(workspace.data)
    revision = workspace.save(json.dumps(graph))["revision"]
    capsule = workspace.build(revision, json.dumps(inputs))["capsule_id"]
    path = workspace.capsules / capsule / "plan.json"
    before = path.read_bytes()
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "uninstalled")
    cache = workspace.base / "cache"
    cache.touch()
    with pytest.raises(analysis.AnalysisError) as caught:
        workspace.run(capsule)
    assert caught.value.code == "environment_failed"
    failed = caught.value.details["run_id"]
    cache.unlink()
    replay = workspace.run(capsule)
    assert replay["status"] == "succeeded" and replay["run_id"] != failed
    assert workspace.result(capsule, replay["run_id"]) == replay
    with pytest.raises(analysis.AnalysisError) as caught:
        workspace.result(capsule, failed)
    assert caught.value.code == "environment_failed"
    assert path.read_bytes() == before and not list(cache.iterdir())
    assert set(workspace.list()["capsules"][0]["runs"]) == {failed, replay["run_id"]}


def test_retry_cleanup_if_run_directory_is_temporarily_locked(plan, tmp_path, monkeypatch, runtime_root):
    original = interpreter.tempfile.TemporaryDirectory.cleanup
    attempts = []

    def locked(self):
        attempts.append(self.name)
        if len(attempts) == 1:
            raise PermissionError("run directory is still in use")
        original(self)

    monkeypatch.setattr(interpreter.tempfile.TemporaryDirectory, "cleanup", locked)
    record = interpreter.execute(*plan, tmp_path, data=runtime_root)
    assert record["status"] == "succeeded"
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("cause", ["environment", "step", "timeout"])
def test_cleanup_error_preserves_original_failure(plan, tmp_path, monkeypatch, cause, runtime_root):
    graph, inputs, operators = plan
    real_cleanup = interpreter.tempfile.TemporaryDirectory.cleanup

    def cleanup_error(self):
        real_cleanup(self)
        raise OSError("cleanup could not finish")

    monkeypatch.setattr(interpreter.tempfile.TemporaryDirectory, "cleanup", cleanup_error)
    if cause == "environment":
        def fail_prepare(directory, metadata, data):
            directory.mkdir()
            raise OSError("cannot prepare")

        monkeypatch.setattr(interpreter, "_prepare", fail_prepare)
        expected = "environment_failed", "cannot prepare"
    elif cause == "step":
        inputs["sales"] = "store,price\nA,invalid\n"
        expected = "step_failed", "expected a number"
    else:
        _expire_worker(monkeypatch)
        expected = "step_timeout", "exceeded"
    record = interpreter.execute(*plan, tmp_path, data=runtime_root)
    assert record["status"] == "failed" and "result" not in record
    assert record["error"]["code"] == expected[0] and expected[1] in record["error"]["message"]
    assert "cleanup could not finish" in record["error"]["message"]
    assert not list(tmp_path.iterdir())
    record.update(capsule_id="cap_" + "0" * 64, revision=_digest(graph), run_id="run_" + "0" * 32)
    interpreter.verify_record(record, graph, operators)

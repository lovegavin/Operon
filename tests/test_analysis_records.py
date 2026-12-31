"""Stored execution evidence for docs/protocol/capsule-run.md."""

from copy import deepcopy
import json

import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter
from runtime_assets import install
from test_frozen_interpreter import _expire_worker, runtime_root


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    workspace = analysis.Workspace(tmp_path_factory.mktemp("account"),
                                   {"username": "reader", "created_at": "fixture"})
    install(workspace.data)
    example = analysis.discover()["example"]
    revision = workspace.save(json.dumps(example["graph"]))["revision"]
    capsule = workspace.build(revision, json.dumps(example["inputs"]))["capsule_id"]
    directory = workspace.capsules / capsule
    plan = frozen.verify(json.loads((directory / "plan.json").read_bytes()))
    run = workspace.run(capsule, retain_forms=True)["run_id"]
    record = json.loads((directory / "runs" / (run + ".json")).read_bytes())["record"]
    assert record["status"] == "succeeded"
    return plan, record


def test_preview_reads_only_verified_plan_and_redacts_contents(tmp_path, monkeypatch):
    workspace = analysis.Workspace(tmp_path, {"username": "reader", "created_at": "fixture"})
    graph = analysis.discover()["example"]["graph"]
    graph["name"] = "Private name"
    graph["nodes"][0]["params"]["value"] = "Private column"
    csv = "group,Private column\r\n保密,1\r\n"
    revision = workspace.save(json.dumps(graph))["revision"]
    capsule = workspace.build(revision, json.dumps({"csv": csv}))["capsule_id"]
    path = workspace.capsules / capsule / "plan.json"
    before = path.read_bytes()

    def forbidden(*args, **kwargs):
        pytest.fail("preview must not publish, assemble, execute or query a library")

    monkeypatch.setattr(analysis, "_create", forbidden)
    monkeypatch.setattr(analysis, "_catalog", forbidden)
    monkeypatch.setattr(interpreter, "_prepare", forbidden)
    monkeypatch.setattr(interpreter, "execute", forbidden)
    preview = workspace.preview(capsule)
    assert preview["plan_bytes"] == len(before)
    assert preview["inputs"] == [{"id": "csv", "bytes": len(csv.encode())}]
    assert preview["operators"] == sorted([node["operator"] for node in graph["nodes"]], key=lambda op: op["operator_id"])
    assert not any(word in str(preview) for word in ("Private", "保密", "data.csv", "def run(", str(tmp_path)))
    assert path.read_bytes() == before and list(path.parent.iterdir()) == [path]
    plan = json.loads(before)
    plan["files"]["graph.json"] += "Private"
    path.write_bytes(analysis._encode(plan))
    with pytest.raises(analysis.AnalysisError) as error:
        workspace.preview(capsule)
    assert error.value.code == "invalid_plan" and "Private" not in str(error.value)


def test_check_stored_success_without_replay_or_library(sample, monkeypatch):
    (graph, _, operators), record = sample
    before = deepcopy(sample)

    def forbidden(*args, **kwargs):
        pytest.fail("verification must not assemble, execute or query a library")

    monkeypatch.setattr(analysis, "_catalog", forbidden)
    monkeypatch.setattr(interpreter, "_prepare", forbidden)
    monkeypatch.setattr(interpreter.subprocess, "run", forbidden)
    assert interpreter.verify_record(record, graph, operators) is None
    assert sample == before


@pytest.mark.parametrize("change", [
    lambda r: r.update(status="pending"),
    lambda r: r.update(error={}),
    lambda r: r.pop("run_id"),
    lambda r: r.update(steps=None),
    lambda r: r["steps"].pop(),
    lambda r: r["steps"].append(r["steps"][-1]),
    lambda r: r["steps"].reverse(),
    lambda r: r["steps"][0].update(id="other"),
    lambda r: r["steps"][0]["operator"].update(version="2.0.0"),
    lambda r: r["steps"][0].update(source_sha256="0" * 64),
    lambda r: r["steps"][0].update(metadata_sha256="0" * 64),
    lambda r: r["steps"][0].update(outputs_sha256="0" * 64),
    lambda r: r["steps"][0].update(status="failed"),
    lambda r: r["steps"][0].update(outputs=None),
    lambda r: r["steps"][0].update(extra=True),
    lambda r: r["steps"][0]["outputs"].update(groups=float("nan")),
    lambda r: r["steps"][0]["outputs"].update(groups=object()),
    lambda r: r.update(result_sha256="0" * 64),
    lambda r: r.pop("file_sha256"),
    lambda r: r["file_sha256"].pop("chart"),
    lambda r: r["file_sha256"].update(report=analysis._digest(r["result"]["report"])),
    lambda r: r["file_sha256"].update(extra="0" * 64),
])
def test_reject_inconsistent_success(sample, change):
    (graph, _, operators), stored = sample
    record = deepcopy(stored)
    change(record)
    with pytest.raises(ValueError):
        interpreter.verify_record(record, graph, operators)


@pytest.mark.parametrize("outputs", [{}, {"svg": "ok", "extra": True}, {"svg": 42}])
def test_reject_wrong_ports_even_with_matching_digests(sample, outputs):
    (graph, _, operators), stored = sample
    record = deepcopy(stored)
    step = record["steps"][1]
    assert step["id"] == "chart"
    step.update(outputs=outputs, outputs_sha256=analysis._digest(outputs))
    record["result"]["chart"] = outputs.get("svg")
    record["result_sha256"] = analysis._digest(record["result"])
    with pytest.raises(ValueError, match="output"):
        interpreter.verify_record(record, graph, operators)


@pytest.mark.parametrize("change", [
    lambda result: result.update(chart=result["report"]),
    lambda result: result.pop("report"),
    lambda result: result.update(groups=[{"count": True}]),
])
def test_reject_rehashed_result_not_wired_to_steps(sample, change):
    (graph, _, operators), stored = sample
    record = deepcopy(stored)
    change(record["result"])
    record["result_sha256"] = analysis._digest(record["result"])
    with pytest.raises(ValueError, match="result"):
        interpreter.verify_record(record, graph, operators)


def _execute(plan, tmp_path, runtime_root):
    graph, _, _ = plan
    record = interpreter.execute(*plan, tmp_path, data=runtime_root)
    record.update(capsule_id="cap_" + "0" * 64, run_id="run_" + "0" * 32,
                  revision=analysis._digest(graph))
    return record


def test_real_failed_second_step_stops_the_record(sample, tmp_path, runtime_root):
    (graph, inputs, operators), _ = deepcopy(sample)
    graph["inputs"]["bad"] = {"file": "bad.csv", "type": "text"}
    graph["nodes"].append({**graph["nodes"][0], "id": "second", "inputs": {"csv": "input.bad"}})
    inputs["bad"] = "group,value\nX,not-a-number\n"
    plan = frozen.verify(frozen.freeze(graph, inputs, analysis._catalog()))
    graph, _, operators = plan
    record = _execute(plan, tmp_path, runtime_root)
    assert record["error"]["code"] == "step_failed"
    first, failed = record["steps"]
    assert first["status"] == "succeeded" and failed["status"] == "failed"
    interpreter.verify_record(record, graph, operators)
    for change in (
        {"steps": []}, {"steps": [first]}, {"steps": [first, failed, failed]},
        {"steps": [first, {**failed, "outputs": {}}]},
        {"steps": [{**first, "outputs_sha256": "bad"}, failed]},
        {"steps": [first, {**failed, "source_sha256": "bad"}]},
        {"error": {"message": "bad", "code": "unknown"}},
        {"error": {"message": [], "code": "step_failed"}},
        {"error": {"message": "bad", "code": "environment_failed"}},
        {"result": {}}, {"result_sha256": "bad"},
    ):
        with pytest.raises(ValueError):
            interpreter.verify_record({**record, **change}, graph, operators)


@pytest.mark.parametrize("code", ["invalid_plan", "environment_failed", "step_timeout", "cleanup_failed"])
def test_failure_stage_matches_executed_prefix(sample, code, tmp_path, monkeypatch, runtime_root):
    plan, _ = deepcopy(sample)
    graph, inputs, operators = plan
    if code == "invalid_plan":
        inputs.clear()
    elif code == "environment_failed":
        tmp_path = tmp_path / "not-a-directory"
        tmp_path.touch()
    elif code == "step_timeout":
        _expire_worker(monkeypatch)
    else:
        temporary = interpreter.tempfile.TemporaryDirectory
        cleanup = temporary.cleanup

        def cleanup_error(self):
            cleanup(self)
            raise OSError("cleanup failed")

        monkeypatch.setattr(temporary, "cleanup", cleanup_error)
    record = _execute(plan, tmp_path, runtime_root)
    assert record["error"]["code"] == code
    assert len(record["steps"]) == {"step_timeout": 1, "cleanup_failed": 3}.get(code, 0)
    interpreter.verify_record(record, graph, operators)
    record["error"]["code"] = "environment_failed" if record["steps"] else "cleanup_failed"
    with pytest.raises(ValueError):
        interpreter.verify_record(record, graph, operators)


def test_workspace_rejects_rehashed_but_inconsistent_result(tmp_path):
    workspace = analysis.Workspace(tmp_path, {"username": "reader", "created_at": "fixture"})
    install(workspace.data)
    example = analysis.discover()["example"]
    revision = workspace.save(json.dumps(example["graph"]))["revision"]
    capsule = workspace.build(revision, json.dumps(example["inputs"]))["capsule_id"]
    run = workspace.run(capsule)["run_id"]
    path = workspace.capsules / capsule / "runs" / (run + ".json")
    record = json.loads(path.read_bytes())["record"]
    record["result"]["report"] = "inconsistent"
    record["result_sha256"] = analysis._digest(record["result"])
    path.write_bytes(analysis._encode({"record": record, "sha256": analysis._digest(record)}))
    with pytest.raises(analysis.AnalysisError) as error:
        workspace.result(capsule, run)
    assert error.value.code == "integrity_error"


@pytest.mark.parametrize("change", [
    lambda result: result["groups"][0].update(mean=0.0),
    lambda result: result["groups"][1].update(count=True),
    lambda result: result["groups"][0].update(group=" "),
    lambda result: result["groups"].reverse(),
    lambda result: result["groups"].append(result["groups"][-1]),
    lambda result: result.update(groups=[None]),
    lambda result: result.update(report=" "),
    lambda result: result.update(chart="not an SVG"),
    lambda result: result.update(chart='<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'),
    lambda result: result.update(chart='<svg xmlns="http://www.w3.org/2000/svg" fill="url(#x)"/>'),
])
def test_export_rejects_invalid_files_even_with_consistent_digests(sample, tmp_path, change):
    (graph, inputs, operators), record = deepcopy(sample)
    workspace = analysis.Workspace(tmp_path, {"username": "reader", "created_at": "fixture"})
    capsule, run = record["capsule_id"], record["run_id"]
    directory = workspace.capsules / capsule
    analysis._publish(directory / "plan.json", frozen.freeze(graph, inputs, operators))
    reader = record["steps"][0]
    edited = {**record["result"], "groups": reader["outputs"]["groups"]}
    change(edited)
    reader["outputs"]["groups"] = edited.pop("groups")
    reader["port_sha256"]["groups"] = analysis._digest(reader["outputs"]["groups"])
    reader["outputs_sha256"] = analysis._digest(reader["outputs"])
    record["result"] = edited
    record["file_sha256"] = interpreter._file_digests(edited)
    for name, ref in graph["outputs"].items():
        owner, port = ref.split(".")
        step = next(step for step in record["steps"] if step["id"] == owner)
        step["outputs"][port] = record["result"][name]
        step["outputs_sha256"] = analysis._digest(step["outputs"])
        step["port_sha256"][port] = analysis._digest(step["outputs"][port])
    record["result_sha256"] = analysis._digest(record["result"])
    analysis._publish(directory / "runs" / (run + ".json"), {"record": record, "sha256": analysis._digest(record)})
    assert workspace.result(capsule, run) == record
    with pytest.raises(analysis.AnalysisError) as error:
        workspace.export(capsule, run)
    assert error.value.code == "integrity_error"


def test_export_rejects_mixed_group_sources(tmp_path):
    workspace = analysis.Workspace(tmp_path, {"username": "reader", "created_at": "fixture"})
    install(workspace.data)
    example = analysis.discover()["example"]
    graph = example["graph"]
    graph["nodes"].append({**graph["nodes"][0], "id": "second"})
    graph["nodes"][1]["inputs"]["groups"] = "second.form"
    revision = workspace.save(json.dumps(graph))["revision"]
    capsule = workspace.build(revision, json.dumps(example["inputs"]))["capsule_id"]
    run = workspace.run(capsule)["run_id"]
    assert workspace.result(capsule, run)["status"] == "succeeded"
    with pytest.raises(analysis.AnalysisError) as error:
        workspace.export(capsule, run)
    assert error.value.code == "unsupported_export"

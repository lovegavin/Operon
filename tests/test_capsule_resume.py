from __future__ import annotations

import json

import pytest

from operon.capsule import service as capsule_service
from operon.capsule.errors import CapsuleError
from operon.capsule.service import CapsuleService


class _FakeBindings:
    @staticmethod
    def validate_graph_bindings(graph, *, installed=None, library_root=None, **kwargs):
        return []


@pytest.fixture()
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(capsule_service, "_binding_module", lambda: _FakeBindings)
    return CapsuleService(
        tmp_path / "store",
        created_by="tester",
        library_check=lambda operators: {"ok": True, "missing": [], "detail": "test library"},
    )


def _source(root):
    root.mkdir(parents=True, exist_ok=True)
    (root / "graph.json").write_text(
        json.dumps({"nodes": [{"id": "load", "operator": "acf.read"}]}), encoding="utf-8")
    operator = root / "operators" / "acf"
    operator.mkdir(parents=True)
    (operator / "operator.json").write_text(
        json.dumps({"name": "acf", "version": "1.0.0", "commands": [{"name": "read"}]}),
        encoding="utf-8")
    (root / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "params.json").write_text("{}\n", encoding="utf-8")
    (root / "inputs").mkdir()
    (root / "environment.lock.json").write_text("{}\n", encoding="utf-8")
    return root


def _build(service, tmp_path):
    return service.build(_source(tmp_path / "source"))


def _record(service, capsule_id, run_id):
    path = service.runs_dir(capsule_id) / run_id / "run.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _events(service, run_id):
    text = service.history_events(run_id).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _run_id(service, capsule_id):
    runs = service.runs(capsule_id)
    assert runs
    return str(runs[0])


def test_failed_run_resumes_under_same_id(service, tmp_path):
    built = _build(service, tmp_path)
    capsule_id = str(built["capsule_id"])

    def crash(_payload):
        raise RuntimeError("executor crashed")

    with pytest.raises(CapsuleError):
        service.run(capsule_id, execute=True, runner=crash)
    run_id = _run_id(service, capsule_id)
    assert _record(service, capsule_id, run_id)["status"] == "failed"

    result = service.resume(capsule_id, run_id, runner=lambda payload: {"status": "succeeded"})
    assert result["resumed"] is True
    assert result["run_id"] == run_id
    assert result["status"] == "succeeded"
    assert result["attempts"] == 2
    assert _record(service, capsule_id, run_id)["executed"] is True
    states = [event["state"] for event in _events(service, run_id)]
    assert states == ["run_started", "failed", "run_started", "succeeded"]


def test_resume_is_idempotent_after_success(service, tmp_path):
    built = _build(service, tmp_path)
    capsule_id = str(built["capsule_id"])
    service.run(capsule_id, execute=True, runner=lambda payload: {"status": "succeeded"})
    run_id = _run_id(service, capsule_id)
    before = [event["state"] for event in _events(service, run_id)]

    def must_not_run(_payload):
        raise AssertionError("completed run must not execute again")

    result = service.resume(capsule_id, run_id, runner=must_not_run)
    assert result["resumed"] is False
    assert [event["state"] for event in _events(service, run_id)] == before


def test_interrupted_run_resumes(service, tmp_path):
    built = _build(service, tmp_path)
    capsule_id = str(built["capsule_id"])
    service.run(capsule_id)
    run_id = _run_id(service, capsule_id)
    assert _record(service, capsule_id, run_id)["status"] == "prepared"

    service.mark_interrupted(capsule_id, run_id)
    assert _record(service, capsule_id, run_id)["status"] == "interrupted"
    result = service.resume(capsule_id, run_id, runner=lambda payload: {"status": "succeeded"})
    assert result["status"] == "succeeded"
    states = [event["state"] for event in _events(service, run_id)]
    assert states == ["run_started", "interrupted", "run_started", "succeeded"]


def test_mark_runs_interrupted_scans_store(service, tmp_path):
    built = _build(service, tmp_path)
    capsule_id = str(built["capsule_id"])
    service.run(capsule_id)
    marked = service.mark_runs_interrupted()
    assert marked
    assert all(item["status"] == "interrupted" for item in marked)


def test_root_run_module_only_offers_history():
    from operon import root_modules

    entry = next(module for module in root_modules.MODULES if module["name"] == "run")
    assert set(entry["kinds"]) == {"status", "journal"}

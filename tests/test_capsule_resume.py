from __future__ import annotations

import json

import pytest

from operonsi.capsule import service as capsule_service
from operonsi.capsule.errors import CapsuleError
from operonsi.capsule.service import CapsuleService
from legacy_gateway_fixture import stored_history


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


@pytest.mark.parametrize("status", ["prepared", "running", "failed", "interrupted", "succeeded"])
def test_archive_resume_never_changes_receipts_or_repeats_a_step(service, tmp_path, status):
    capsule_id = _build(service, tmp_path)["capsule_id"]
    run_id = stored_history(service, capsule_id, status=status)

    def snapshot():
        return {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    before = snapshot()
    for execute in (True, False):
        with pytest.raises(CapsuleError) as caught:
            service.resume(capsule_id, run_id, execute=execute, runner=lambda _: pytest.fail("Re-execution"))
        assert caught.value.code == "history_read_only"
    assert _record(service, capsule_id, run_id)["status"] == status
    assert snapshot() == before


def test_mark_runs_interrupted_scans_store(service, tmp_path):
    built = _build(service, tmp_path)
    capsule_id = str(built["capsule_id"])
    run_id = stored_history(service, capsule_id, status="prepared")
    marked = service.mark_runs_interrupted()
    assert len(marked) == 1 and marked[0]["status"] == "interrupted"
    assert [event["state"] for event in _events(service, run_id)] == ["run_started", "interrupted"]
    assert not service.mark_runs_interrupted()


def test_root_run_module_only_offers_history():
    from operonsi import root_modules

    entry = next(module for module in root_modules.MODULES if module["name"] == "run")
    assert set(entry["kinds"]) == {"status", "journal"}

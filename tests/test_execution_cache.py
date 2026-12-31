"""Historical cache decisions are readable but never supply a new capsule run."""

import json
from types import SimpleNamespace

import pytest

from operonsi.analysis_queue import work_once
from operonsi.capsules import interpreter
from src.web.execution import ExecutionService
from test_analysis_queue import build, failure, local, snapshot, stored
from test_execution_resume_product import archived_job, KEY, LOCAL


@pytest.mark.parametrize("decision", [
    {"eligible": True, "hit": True},
    {"eligible": False, "reasons": ["side-effects-not-none"]},
    {"eligible": False, "reasons": ["randomness-not-bound"]},
    {"eligible": False, "reasons": ["environment-unverified"]},
    {"eligible": False, "reasons": ["missing-cache-contract"]},
])
def test_stored_cache_evidence_keeps_its_original_meaning(tmp_path, decision):
    record = archived_job(tmp_path, "complete", children=[
        {"unit_id": "stage_1", "id": "previous", "target": LOCAL, "status": "complete"}])
    folder = record.parent / "stage_1"
    folder.mkdir()
    sidecar = folder / "cache-decision.json"
    sidecar.write_text(json.dumps(decision), encoding="utf-8")
    before = (sidecar.stat().st_mtime_ns, sidecar.read_bytes(), record.read_bytes())
    history = ExecutionService(SimpleNamespace(directory=tmp_path))
    assert history.details(KEY)["cache_decisions"] == {"stage_1": decision}
    assert (sidecar.stat().st_mtime_ns, sidecar.read_bytes(), record.read_bytes()) == before
    assert not (tmp_path / "exchange").exists()


@pytest.mark.parametrize("invalid", [False, True])
def test_fresh_environment_on_each_run_after_restart(local, monkeypatch, invalid):
    accounts, _, queue, ws, capsule = local
    if invalid:
        capsule = build(ws, csv="group,value\nA,not-a-number\n")
    historical = accounts.data_root / "previous"
    historical.mkdir()
    record = archived_job(historical, "complete")
    cache = historical / "exchange"
    cache.mkdir()
    (cache / "index.json").write_bytes(b'{"verified":true,"result":"old"}')
    before = record.read_bytes(), snapshot(cache)
    original = (ws.capsules / capsule / "plan.json").read_bytes()
    prepared, launched = [], []
    prepare, execute = interpreter._prepare, interpreter._run

    def trace_prepare(directory, *args):
        assert not directory.exists()
        prepared.append(directory)
        return prepare(directory, *args)

    def trace_step(env, *args):
        assert len(prepared) % 3 == 0
        assert all(p.is_dir() for p in prepared[-3:])
        assert env["HOME"] in {str(p) for p in prepared[-3:]}
        launched.append(env["HOME"])
        return execute(env, *args)

    monkeypatch.setattr(interpreter, "_prepare", trace_prepare)
    monkeypatch.setattr(interpreter, "_run", trace_step)
    ids = set()
    for index in range(2):
        assert ExecutionService(SimpleNamespace(directory=historical)).details(KEY)["status"] == "complete"
        request = f"fresh{index}"
        if index:
            run = queue.submit(capsule, request)["run_id"]
            assert work_once(accounts)
        elif invalid:
            run = failure("step_failed", ws.run, capsule, request).details["run_id"]
        else:
            run = ws.run(capsule, request)["run_id"]
        ids.add(run)
        result = stored(ws, capsule, run)
        assert result["status"] == ("failed" if invalid else "succeeded")
        assert len(result["steps"]) == (1 if invalid else 3)
        assert all(not p.parent.exists() for p in prepared)
        assert not list((ws.base / "cache").iterdir())
        assert (ws.capsules / capsule / "plan.json").read_bytes() == original
    assert len(ids) == 2 and len(prepared) == 6 and len(set(prepared)) == 6
    assert len(set(launched)) == len(launched) == (2 if invalid else 6)
    assert len({p.parent for p in prepared}) == 2
    assert (record.read_bytes(), snapshot(cache)) == before

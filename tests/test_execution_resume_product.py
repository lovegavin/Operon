"""Archived coordinators cannot resume graphs outside docs/protocol/capsule-run.md."""

import json
from types import SimpleNamespace

import pytest

from operonsi.documents import CommandError
from operonsi.remote.client import RemoteError
from src.web.admission import process_identity
from src.web.execution import ExecutionService
from src.web.execution_plan import ACTIVE


KEY = "exec-" + "a" * 32
LOCAL = {"kind": "local"}
PEER = {"kind": "ssh", "profile_id": "saved-host"}


def archived_job(directory, status="running", *, owner=None, children=()):
    folder = directory / "executions" / KEY
    folder.mkdir(parents=True)
    units = [{"id": "stage_1", "node_ids": ["a"], "target": LOCAL, "depends_on": []},
             {"id": "stage_2", "node_ids": ["b"], "target": PEER, "depends_on": ["stage_1"]}]
    job = {"id": KEY, "name": "previous", "status": status, "created_at": "2026-01-01",
           "finished_at": None, "error": None, "graph": {"nodes": [
               {"kind": "operator", "id": name} for name in ("a", "b")]},
           "execution_plan": {"units": units}, "owner": owner or {}, "children": list(children),
           "completed_units": ["stage_1"], "receipts": {"stage_1": "prior"},
           "logs_complete": False, "progress": {"phase": status}}
    path = folder / "job.json"
    path.write_text(json.dumps(job), encoding="utf-8")
    return path


@pytest.mark.parametrize("status", sorted(ACTIVE | {"complete", "failed", "cancelled"}))
@pytest.mark.parametrize("live", [True, False])
def test_open_and_read_history_never_takes_ownership_or_starts_a_stage(tmp_path, monkeypatch, status, live):
    record = archived_job(tmp_path, status, owner=process_identity() if live else {})
    before = record.stat().st_mtime_ns, record.read_bytes()
    starts = []
    monkeypatch.setattr(ExecutionService, "_start", lambda _, key: starts.append(key), raising=False)
    for _ in range(2):
        history = ExecutionService(SimpleNamespace(directory=tmp_path))
        assert not starts
        assert history.history_count() == 1
        assert history.history() == [history.summary(KEY)]
        details = history.details(KEY)
        assert details["status"] == status
        assert details["completed_units"] == ["stage_1"]
        assert details["receipts"] == {"stage_1": "prior"}
        history.shutdown()
    assert (record.stat().st_mtime_ns, record.read_bytes()) == before
    assert not (tmp_path / "exchange").exists()


def test_launch_refuses_even_a_local_graph_before_preparation(tmp_path, monkeypatch):
    history = ExecutionService(SimpleNamespace(directory=tmp_path))
    monkeypatch.setattr(history, "prepare", lambda graph: pytest.fail("prepared a retired graph"))
    with pytest.raises(CommandError) as exc:
        history.launch({})
    assert exc.value.code == "capsule_required" and exc.value.status == 410
    assert not list(history.directory.iterdir())


def test_request_cancel_waits_for_each_child_and_can_retry_without_resubmission(tmp_path):
    calls = []
    replies = iter([RemoteError("offline"), {"status": "running"}, {"status": "cancelled"}])

    def stop(key):
        calls.append(("local", key))
        return {"status": "cancelled"}

    def call(profile, method, params):
        calls.append((profile, method, params["job_id"]))
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    # Host-local job identifiers can coincide on two different roots.
    record = archived_job(tmp_path, children=[
        {"unit_id": "stage_1", "target": LOCAL, "id": "same", "status": "running"},
        {"unit_id": "stage_2", "target": PEER, "id": "same", "status": "running"}])
    service = SimpleNamespace(directory=tmp_path, cancel=stop, remotes=SimpleNamespace(call=call))
    for index in range(3):
        history = ExecutionService(service)
        assert len(calls) == (index + 1 if index else 0)
        result = history.cancel(KEY)
        assert calls == [("local", "same")] + [("saved-host", "cancel", "same")] * (index + 1)
        assert result["children"][0]["status"] == "cancelled"
        if index < 2:
            assert result["cancel_pending"] and result["status"] in ACTIVE
            assert result["children"][1]["status"] == "running"
        else:
            assert result["status"] == "cancelled" and not result["cancel_pending"]
            assert result["children"][1]["status"] == "cancelled"
        history.shutdown()
    stored = json.loads(record.read_text(encoding="utf-8"))
    assert stored["status"] == "cancelled" and stored["finished_at"]
    assert ExecutionService(service).cancel(KEY)["status"] == "cancelled"
    assert len(calls) == 4


def test_stopped_owner_no_children_cancel_is_explicit(tmp_path):
    path = archived_job(tmp_path, status="queued")
    history = ExecutionService(SimpleNamespace(directory=tmp_path))
    assert history.cancel(KEY)["status"] == "cancelled"
    assert json.loads(path.read_text(encoding="utf-8"))["cancel_requested"]


def test_active_owner_keeps_authority_until_it_acknowledges(tmp_path):
    archived_job(tmp_path, status="preparing", owner=process_identity())
    history = ExecutionService(SimpleNamespace(directory=tmp_path))
    result = history.cancel(KEY)
    assert result["status"] == "preparing" and result["cancel_requested"]
    assert result["finished_at"] is None

"""Listing historical jobs must not open connections or copy previous results."""

from types import SimpleNamespace

import pytest

from operonsi.documents import CommandError
from src.web.execution import ExecutionService
from test_remote_self_connection import _manager, _profile


@pytest.mark.parametrize("connected", [True, False])
@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_historical_launch_never_connects_or_transfers_files(tmp_path, connected, mode):
    manager, holder = _manager(tmp_path, {"history": []})
    key = manager.save(_profile())["id"]
    if connected:
        manager.connect(key, {})
        holder["connection"].calls.clear()
    manager.service.remotes = manager
    history = ExecutionService(manager.service)
    graph = SimpleNamespace(runtime={"execution": {"mode": mode, "kind": "ssh", "profile_id": key}})
    with pytest.raises(CommandError) as rejected:
        history.launch(graph)
    assert rejected.value.code == "capsule_required"
    assert not history.history() and not manager.history()
    if connected:
        assert not holder["connection"].calls
    else:
        assert not holder
    assert not (manager.service.directory / "exchange").exists()
    manager.close()


@pytest.mark.parametrize("status", ["queued", "running", "complete", "failed", "cancelled"])
def test_history_and_status_do_not_start_a_sync(tmp_path, monkeypatch, status):
    manager, _ = _manager(tmp_path, {"history": []})
    profile = manager.save(_profile())["id"]
    entry = {"id": "old", "name": "previous", "status": status, "created_at": "2026-01-01"}
    key = manager.wrap_job(profile, dict(entry))["id"]
    calls = []
    folder = manager.service.directory / "results" / key
    folder.mkdir(parents=True)
    local = folder / "notes.txt"
    local.write_bytes(b"local only")

    def call(peer, method, params):
        calls.append((peer, method, params))
        return dict(entry)

    def forbidden(*args, **kwargs):
        pytest.fail("unrequested remote copy")

    monkeypatch.setattr(manager, "call", call)
    monkeypatch.setattr(manager, "request_sync", forbidden, raising=False)
    assert manager.history()[0]["status"] == status
    assert not calls
    assert manager.job(key)["status"] == status
    assert calls == [(profile, "job", {"job_id": "old"})]
    assert local.read_bytes() == b"local only"
    assert not (manager.service.directory / "exchange").exists()
    manager.close()

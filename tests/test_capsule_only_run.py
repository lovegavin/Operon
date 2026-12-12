"""Capsules are the only execution unit, including a session graph run.

``operon run``, the canvas Run button and the MCP run action all post the
session document to ``/api/agent/sessions/{session}/run``.  That endpoint must
freeze the graph into an ephemeral capsule, dispatch it through
``dispatch_capsule(target="self")`` and never hand the graph to the executor.
"""

from __future__ import annotations

import json
import time
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def gateway(tmp_path):
    app = create_app(Settings(tmp_path, tmp_path / ".studio", ROOT / "frontend/dist",
                              testing=True, code_root=ROOT, desktop=True))
    with TestClient(app) as client:
        data = client.get("/api/bootstrap").json()
        client.headers["X-Studio-Token"] = data["token"]
        workspace = {"schema_version": 1, "active_id": "page_a",
                     "documents": [{"id": "page_a", "graph": data["demo"]}]}
        state = client.post("/api/agent/sessions", json={"workspace": workspace}).json()
        yield client, app, state


def _graph(client, session_id):
    return deepcopy(client.get(f"/api/agent/sessions/{session_id}").json()["workspace"]["documents"][0]["graph"])


def _run(client, session_id, **extra):
    return client.post(f"/api/agent/sessions/{session_id}/run",
                       json={"document_id": "page_a", "expected_revision": 0, **extra})


def _wait_job(client, job_id, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/agent/jobs/{job_id}").json()
        if job.get("status") in {"complete", "completed", "failed", "cancelled"}:
            return job
        time.sleep(0.2)
    raise AssertionError(f"job {job_id} did not finish in {timeout}s")


def test_session_run_builds_ephemeral_capsule_and_dispatches(gateway, monkeypatch):
    client, app, state = gateway
    application = app.state.application
    import operon.dispatch as dispatch_module

    calls = []
    real_dispatch = dispatch_module.dispatch_capsule

    def spy(root, capsule_id, **kwargs):
        calls.append({"root": Path(root), "capsule_id": capsule_id, **kwargs})
        return real_dispatch(root, capsule_id, **kwargs)

    monkeypatch.setattr(dispatch_module, "dispatch_capsule", spy)
    launches = []
    monkeypatch.setattr(application.jobs, "launch", lambda *a, **k: launches.append("jobs.launch"))
    monkeypatch.setattr(application.executions, "launch", lambda *a, **k: launches.append("executions.launch"))

    response = _run(client, state["id"])
    assert response.status_code == 200, response.text
    job = response.json()
    assert job["capsule"]["id"].startswith("sbx1_")
    assert calls, "the session run never reached dispatch_capsule"
    assert calls[0]["target"] == "self"
    assert calls[0]["execute"] is True
    assert launches == [], "the session graph was handed to a direct executor"

    capsule_id = calls[0]["capsule_id"]
    stored = json.loads((application.capsules.root / capsule_id / "plan" / "graph.json").read_text(encoding="utf-8"))
    origin = stored.get("origin")
    assert origin["kind"] == "session-run"
    finished = _wait_job(client, job["id"])
    assert finished["status"] in {"complete", "completed"}, finished


def test_canvas_jobs_endpoint_freezes_the_graph_too(gateway, monkeypatch):
    client, app, state = gateway
    application = app.state.application
    import operon.dispatch as dispatch_module

    calls = []
    real_dispatch = dispatch_module.dispatch_capsule

    def spy(root, capsule_id, **kwargs):
        calls.append(capsule_id)
        return real_dispatch(root, capsule_id, **kwargs)

    monkeypatch.setattr(dispatch_module, "dispatch_capsule", spy)
    response = client.post("/api/jobs", json=_graph(client, state["id"]))
    assert response.status_code in (200, 202), response.text
    assert calls, "the canvas run bypassed the capsule dispatcher"
    assert response.json()["capsule"]["id"] in calls


def test_internal_gate_rejects_graphs_without_a_capsule(gateway):
    client, app, state = gateway
    from operon.documents import CommandError

    graph = _graph(client, state["id"])
    application = app.state.application
    with pytest.raises(CommandError) as raised:
        application.jobs._launch(graph)
    assert raised.value.code == "capsule_required"
    with pytest.raises(CommandError) as raised:
        application.jobs._submit({"graph": graph})
    assert raised.value.code == "capsule_required"


def test_capsule_build_failure_is_422_and_executes_nothing(gateway, monkeypatch):
    client, app, state = gateway
    application = app.state.application
    from operon.capsule import session_run
    from operon.documents import CommandError

    def boom(application, graph, *, request_id=None, allow_version_mismatch=False):
        raise session_run._failed("no compatible library binding", {"request_id": request_id})

    monkeypatch.setattr(session_run, "build_session_capsule", boom)
    started = []
    monkeypatch.setattr(application.service, "launch", lambda *a, **k: started.append(a))
    monkeypatch.setattr(application.executions, "launch", lambda *a, **k: started.append(a))

    response = _run(client, state["id"])
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "capsule_build_failed"
    assert started == []


def test_cli_run_round_trips_through_the_capsule_endpoint(gateway, monkeypatch, capsys):
    client, app, state = gateway
    from operon import cli

    class Shim:
        def __init__(self, *args, **kwargs):
            pass

        def session(self, requested=None):
            return requested or state["id"]

        def request(self, path, payload=None, *, method=None):
            assert path == f"/sessions/{state['id']}/run"
            response = client.post("/api/agent" + path, json=payload)
            assert response.status_code == 200, response.text
            return response.json()

        def close(self):
            pass

    monkeypatch.setattr(cli, "Client", Shim)
    monkeypatch.setattr("operon.installation_maintenance.require_idle", lambda: None)
    profile = type("P", (), {"workspace": Path("/tmp"), "data_dir": Path("/tmp/operon-data")})()
    monkeypatch.setattr("src.web.profile.resolve_profile", lambda *a, **k: profile)
    code = cli.main(["run", "--session", state["id"], "--expected-revision", "0", "--document", "page_a", "--json"])
    assert code in (0, None)
    out = capsys.readouterr().out
    job = json.loads(out)
    assert job["capsule"]["id"].startswith("sbx1_")

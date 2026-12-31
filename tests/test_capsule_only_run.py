"""Historical graph writes must not bypass docs/protocol/capsule-run.md."""

import pytest

from operonsi import cli
from operonsi.documents import CommandError
from operonsi.user_config import UserConfig
from test_studio_capsule_history import _login, _snapshot, archive, studio


SESSION = "/api/agent/sessions/{session}/run"
READ_SCOPED = ("/api/v1/plans/compile", "/api/v1/plans/binding-options")
RUN_SCOPED = ("/api/v1/jobs", "/api/v1/plans", "/api/v1/plan-exports",
              "/api/v1/canvas-plans/prepare", "/api/v1/canvas-plans/execute", "/api/v1/canvas-plans/cancel")
POSTS = ("/api/jobs", SESSION, *READ_SCOPED, *RUN_SCOPED)


def _agent(client, *scopes):
    result = client.post("/api/agent/connect", headers={"x-operonsi-bridge": client.app.state.bridge.secret},
                         json={"name": "history", "scopes": list(scopes)})
    assert result.status_code == 200
    return {"authorization": "Bearer " + result.json()["token"]}


@pytest.mark.parametrize("role", ["owner", "admin", "agent"])
def test_disabled_job_writes_authenticate_without_parsing_or_dispatch(studio, archive, role, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("attempted to run or freeze a historical document")

    app = studio.app.state.application
    for target, name in ((app.plans, "compile"), (app.plans, "submit"), (app.canvas_plans, "start"),
                         (app.canvas_plans, "execute"), (app.plan_exports, "submit")):
        monkeypatch.setattr(target, name, forbidden)
    jobs = app.jobs
    for method in ("launch", "_launch", "submit", "_submit"):
        monkeypatch.setattr(jobs, method, forbidden)
    before = _snapshot(archive)
    bearer = _login(studio, role)
    UserConfig(archive).update(lambda config: config.update(agent_scopes=["run"]))
    scoped = _agent(studio, "run")
    read = _agent(studio, "context")
    for template in POSTS:
        url = template.format(session="absent")
        assert studio.post(url, content=b"{invalid").status_code in (401, 403)
        headers = bearer
        if url in RUN_SCOPED:
            assert studio.post(url, headers=read, content=b"{invalid").status_code == 403
            headers = scoped
        if url in READ_SCOPED:
            assert studio.post(url, headers=scoped, content=b"{invalid").status_code == 403
            headers = read
        for body in (b"{invalid", b'{"tree_fp":"old","workflow_id":"missing"}', b'{"graph":{}}'):
            response = studio.post(url, headers=headers, content=body)
            assert response.status_code == 410, response.text
            assert response.json()["code"] == "capsule_required"
            assert all(f"analysis.{verb}" in response.json()["message"] for verb in ("save", "build", "run"))
    assert _snapshot(archive) == before
    assert studio.get("/api/jobs", headers=bearer).status_code == 200
    assert studio.get("/api/v1/jobs", headers=read).status_code == 200
    assert studio.get("/api/v1/jobs", headers=scoped).status_code == 403


def test_no_graph_submission_in_openapi(studio):
    from operonsi.action_registry import ACTIONS, route_owner, scanned_routes

    hidden = {route.path for route in studio.app.routes if "POST" in getattr(route, "methods", ())
              and not route.include_in_schema}
    assert set(POSTS) <= hidden
    retired = {row["path"] for row in scanned_routes() if row["method"] == "POST" and route_owner(row) == "retired"}
    assert set(POSTS) <= retired
    assert not any(action.method == "POST" and set(action.http_paths).intersection(POSTS)
                   for action in ACTIONS.values())


def test_internal_gate_rejects_graphs_without_a_capsule(studio, archive, monkeypatch):
    app = studio.app.state.application
    jobs = app.jobs

    def forbidden(*args, **kwargs):
        pytest.fail("A retired call tried to select an executor, compile or submit work")

    for target, name in ((app, "compile_plan"), (app.service, "launch"), (app.executions, "launch"),
                         (app.workflows, "graph"), (app, "prepare")):
        monkeypatch.setattr(target, name, forbidden)
    before = _snapshot(archive)
    requests = set(app.requests.iterdir())
    for method in (jobs.launch, jobs.submit, jobs._launch, jobs._submit):
        for payload in ({"graph": {}}, {"workflow_id": "absent", "tree_fp": "old"},
                        {"capsule": {"token": "invalid", "capsule_id": "plan:old"}, "graph": {}}):
            with pytest.raises(CommandError) as raised:
                method(payload)
            assert raised.value.code == "capsule_required" and raised.value.status == 410
    assert _snapshot(archive) == before
    assert set(app.requests.iterdir()) == requests


@pytest.mark.parametrize("args", [["run", "graph.json"], ["run", "--document", "test", "--expected-revision", "0"],
                                  ["run", "--workflow", "old", "--tree", "archived"]])
def test_old_cli_cannot_submit_a_graph(args):
    with pytest.raises(SystemExit) as caught:
        cli.parser().parse_args(args)
    assert caught.value.code == 2
    assert cli.parser().parse_args(["jobs", "list"]).command == "jobs"

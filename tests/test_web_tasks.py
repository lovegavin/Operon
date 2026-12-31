"""Background Studio tasks: quick submit, durable record, account visibility."""

from __future__ import annotations

import threading
import time
import json

from fastapi.testclient import TestClient

from operonsi.accounts import Accounts
from src.web.v0 import commands as bridge
from src.web.v0 import create_app


def _client_and_accounts(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="owner-pass-1")
    accounts.create("viewer", "agent", password="viewer-pass-1")
    return TestClient(create_app(root)), accounts


def _headers(client, username, password):
    response = client.post(
        "/api/auth/login", json={"account": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def _build(revision="a" * 64):
    return {"command": "analysis.build", "args": {
        "revision": revision, "inputs": json.dumps({"csv": "group,value\nA,3\n"}),
    }}


def _wait(client, headers, task_id, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/tasks/{task_id}", headers=headers)
        assert response.status_code == 200, response.text
        task = response.json()["task"]
        if task["state"] not in ("queued", "running"):
            return task
        time.sleep(0.02)
    raise AssertionError("background task did not finish")


def test_task_submit_returns_immediately_and_keeps_result(tmp_path, monkeypatch):
    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")

    entered = threading.Event()
    release = threading.Event()
    seen = []

    def fake_execute(root, spec, args, token=None, ticket=None, stdin=None):
        seen.append(
            {
                "root": root,
                "command": spec.id,
                "args": dict(args),
                "token": token,
                "ticket": ticket,
                "stdin": stdin,
            }
        )
        entered.set()
        if not release.wait(5):
            raise AssertionError("test did not release task")
        return {
            "ok": True,
            "exit_code": 0,
            "receipt_id": "rcp1_deadbeef00000000",
            "result": {"capsule_id": "cap1_x"},
            "console": {"stdout": "{}", "stderr": ""},
        }

    monkeypatch.setattr(bridge, "execute", fake_execute)
    response = client.post(
        "/api/tasks",
        headers=owner,
        json=_build(),
    )
    assert response.status_code == 200, response.text
    task = response.json()["task"]
    assert task["state"] == "queued"
    assert task["kind"] == "capsule-build"
    assert task["target"] == "local"
    assert task["account"] == "owner"
    assert entered.wait(5)
    assert seen and seen[0]["root"] == tmp_path
    assert seen[0]["command"] == "analysis.build"
    assert seen[0]["args"] == _build()["args"]
    assert seen[0]["ticket"] is None

    listed = client.get("/api/tasks", headers=owner).json()["tasks"]
    assert [item["task_id"] for item in listed] == [task["task_id"]]
    assert listed[0]["state"] == "running"

    release.set()
    final = _wait(client, owner, task["task_id"])
    assert final["state"] == "succeeded"
    assert final["exit_code"] == 0
    assert final["receipt_id"] == "rcp1_deadbeef00000000"
    assert final["result"] == {"capsule_id": "cap1_x"}

    viewer = _headers(client, "viewer", "viewer-pass-1")
    assert client.get("/api/tasks", headers=viewer).json()["tasks"] == []
    hidden = client.get(f"/api/tasks/{task['task_id']}", headers=viewer)
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "task_unknown"


def test_command_progress_is_bound_to_the_task_worker(tmp_path, monkeypatch):
    from operonsi import command_tasks

    monkeypatch.delenv("OPERONSI_COMMAND_TASK_ID", raising=False)
    first, _ = _client_and_accounts(tmp_path)
    owner = _headers(first, "owner", "owner-pass-1")
    entered = threading.Event()
    release = threading.Event()
    worker_event = {"phase": "build_phase", "key": "owner-step", "label": "Owner step"}

    def execute(root, spec, args, **options):
        command_tasks.progress_from_environment(root / "data", worker_event)
        entered.set()
        assert release.wait(10)
        return {"ok": True, "exit_code": 0, "result": {}, "console": {}}

    monkeypatch.setattr(bridge, "execute", execute)
    task = first.post("/api/tasks", headers=owner, json=_build()).raise_for_status().json()["task"]
    try:
        assert entered.wait(10)
        other = {"phase": "build_phase", "key": "unrelated", "label": "Unrelated step"}
        assert command_tasks.progress_from_environment(tmp_path / "data", other) is None
    finally:
        release.set()
    final = _wait(first, owner, task["task_id"])
    assert final["state"] == "succeeded"
    assert {s["key"] for s in final["steps"] if s["key"].startswith("build:")} == {"build:owner-step"}


def test_task_ticket_required_does_not_create_record(tmp_path):
    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    response = client.post(
        "/api/tasks",
        headers=owner,
        json={"command": "library-installer.deploy-assets", "args": {}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema"] == "tasks/1"
    assert body["ok"] is False
    assert body["error"]["code"] == "ticket_required"
    assert client.get("/api/tasks", headers=owner).json()["tasks"] == []


def test_task_submission_agent_capsule_build_is_checked_by_graph_ownership(tmp_path):
    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    viewer = _headers(client, "viewer", "viewer-pass-1")

    accepted = client.post(
        "/api/tasks",
        headers=viewer,
        json=_build(),
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["ok"] is True
    missing = _wait(client, viewer, accepted.json()["task"]["task_id"], timeout=10)
    assert missing["state"] == "failed"
    assert missing["error"]["code"] == "not_found"

    from operonsi.analysis import discover

    saved = client.post("/api/execute", headers=owner, json={
        "command": "analysis.save", "args": {"graph": json.dumps(discover()["example"]["graph"])},
    }).raise_for_status().json()["result"]
    revision = saved["revision"]
    foreign = client.post("/api/tasks", headers=viewer, json=_build(revision))
    denied = _wait(client, viewer, foreign.raise_for_status().json()["task"]["task_id"], timeout=10)
    assert denied["state"] == "failed" and denied["error"] == missing["error"]
    assert not list((tmp_path / "data/analysis").glob("*/capsules/*/plan.json"))

    own = client.post("/api/tasks", headers=owner, json=_build(revision))
    built = _wait(client, owner, own.raise_for_status().json()["task"]["task_id"], timeout=10)
    assert built["state"] == "succeeded", built
    assert built["result"]["revision"] == revision
    assert "group,value" not in json.dumps(built)


class _FakeRemoteAdapter:
    admin = True
    calls = []
    plans = [{"plan_id": "d" * 64, "entries": []}]

    def __init__(self, root, data_root=None):
        self.root = root

    def list(self):
        return [{"name": "peer"}] if type(self).admin else []

    def execute_named(self, name, method, params=None, timeout=None):
        type(self).calls.append((name, method, dict(params or {})))
        if method == "root.inventory":
            return {
                "admin": type(self).admin,
                "role": "admin" if type(self).admin else "agent",
                "account": "peer-account",
            }
        if method == "asset.plan.list":
            return {"plans": type(self).plans}
        if method == "asset.plan.save":
            return {"plan": (params or {}).get("plan")}
        if method == "asset.plan.delete":
            return {"removed": 1}
        raise AssertionError("unexpected remote method " + method)


def _fake_remote(monkeypatch, admin=True, plans=None):
    from operonsi import root_remote

    _FakeRemoteAdapter.admin = admin
    _FakeRemoteAdapter.calls = []
    _FakeRemoteAdapter.plans = (
        [{"plan_id": "d" * 64, "entries": []}] if plans is None else plans
    )
    monkeypatch.setattr(root_remote, "RemoteAdapter", _FakeRemoteAdapter)
    return _FakeRemoteAdapter


def test_viewer_cannot_view_or_edit_local_asset_plans(tmp_path):
    """An agent starts with an empty, private view of the local plan library."""
    client, _ = _client_and_accounts(tmp_path)
    viewer = _headers(client, "viewer", "viewer-pass-1")
    listed = client.get("/api/asset-plans", headers=viewer)
    assert listed.status_code == 200
    assert listed.json()["plans"] == []
    rejected = client.post(
        "/api/asset-plans/save",
        headers=viewer,
        json={"target": "local", "plan": {"plan_id": "asp1_local"}},
    )
    assert rejected.status_code == 404


def _strict_capsule_plan(tmp_path, plan_id, username, capsule_id):
    from operonsi.assets import plan as asset_plan
    from operonsi.root_remote import RemoteAdapter

    document = {
        "schema": "asset-plan",
        "source": {"type": "library", "name": capsule_id, "library_version": "1.0.0"},
        "entries": [],
        "created_by": {"username": username, "root_id": RemoteAdapter(tmp_path, tmp_path / "data").local_root_id()},
        "capsule_id": capsule_id,
    }
    document = asset_plan.finalize_plan(document, created_at="2026-12-16T04:00:00+00:00")
    plan_id = document["plan_id"]
    directory = tmp_path / "data" / "asset-plans"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (plan_id + ".json")).write_text(json.dumps(document), encoding="utf-8")
    return document


def test_agent_sees_only_owned_capsule_plans_and_cannot_edit_global_plans(tmp_path):
    from operonsi.assets import plan as asset_plan

    client, accounts = _client_and_accounts(tmp_path)
    accounts.create("other", "agent", password="other-pass-1")
    owner = _headers(client, "owner", "owner-pass-1")
    viewer = _headers(client, "viewer", "viewer-pass-1")
    other = _headers(client, "other", "other-pass-1")
    own = _strict_capsule_plan(tmp_path, "1" * 64, "viewer", "cap1_0123456789ab")
    other_plan = _strict_capsule_plan(tmp_path, "2" * 64, "other", "cap1_ba9876543210")
    library_document = asset_plan.finalize_plan({
        "schema": "asset-plan",
        "source": {"type": "library", "name": "demo", "library_version": "1.0.0"},
        "entries": [],
    }, created_at="2026-12-16T04:00:00+00:00")
    published = asset_plan.publish_plan(
        tmp_path / "data",
        library_document,
        origin={"kind": "library", "name": "demo", "library_version": "1.0.0"},
        publisher="owner",
    )
    global_plan = json.loads(published.read_text(encoding="utf-8"))

    visible = client.get("/api/asset-plans", headers=viewer)
    assert visible.status_code == 200
    assert [item["plan_id"] for item in visible.json()["plans"]] == [own["plan_id"]]
    assert {item["plan_id"] for item in client.get("/api/asset-plans", headers=owner).json()["plans"]} == {
        own["plan_id"], other_plan["plan_id"], global_plan["plan_id"]
    }

    assert client.post(
        "/api/asset-plans/save", headers=viewer, json={"target": "local", "plan": other_plan}
    ).status_code == 403
    assert client.post(
        "/api/asset-plans/save", headers=viewer, json={"target": "local", "plan": global_plan}
    ).status_code == 403
    assert client.post(
        "/api/asset-plans/delete", headers=viewer, json={"target": "local", "plan_id": other_plan["plan_id"]}
    ).status_code == 403
    assert client.post(
        "/api/asset-plans/delete", headers=viewer, json={"target": "local", "plan_id": global_plan["plan_id"]}
    ).status_code == 403
    removed = client.post(
        "/api/asset-plans/delete", headers=viewer, json={"target": "local", "plan_id": own["plan_id"]}
    )
    assert removed.status_code == 200 and removed.json()["removed"] == 1
    assert [item["plan_id"] for item in client.get("/api/asset-plans", headers=other).json()["plans"]] == [
        other_plan["plan_id"]
    ]


def test_agent_on_remote_admin_can_view_edit_and_delete_remote_asset_plan(
    tmp_path, monkeypatch
):
    fake = _fake_remote(monkeypatch, admin=True)
    client, _ = _client_and_accounts(tmp_path)
    viewer = _headers(client, "viewer", "viewer-pass-1")
    listed = client.get("/api/asset-plans?target=peer", headers=viewer)
    assert listed.status_code == 200, listed.text
    assert listed.json()["plans"][0]["plan_id"] == "d" * 64
    saved = client.post(
        "/api/asset-plans/save",
        headers=viewer,
        json={"target": "peer", "plan": {"plan_id": "d" * 64}},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["plan"]["plan_id"] == "d" * 64
    removed = client.post(
        "/api/asset-plans/delete",
        headers=viewer,
        json={"target": "peer", "plan_id": "d" * 64},
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["removed"] == 1
    assert [call[1] for call in fake.calls] == [
        "root.inventory",
        "asset.plan.list",
        "root.inventory",
        "asset.plan.save",
        "root.inventory",
        "asset.plan.delete",
    ]


def test_agent_can_access_only_own_remote_asset_plans_without_remote_admin(tmp_path, monkeypatch):
    own = {
        "schema": "asset-plan", "plan_id": "d" * 64,
        "created_by": {"username": "peer-account"}, "entries": [], "unresolved": [],
    }
    foreign = {
        "schema": "asset-plan", "plan_id": "e" * 64,
        "created_by": {"username": "another-account"}, "entries": [], "unresolved": [],
    }
    _fake_remote(monkeypatch, admin=False, plans=[own, foreign])
    client, _ = _client_and_accounts(tmp_path)
    viewer = _headers(client, "viewer", "viewer-pass-1")
    listed = client.get("/api/asset-plans?target=peer", headers=viewer)
    assert listed.status_code == 200, listed.text
    rows = listed.json()["plans"]
    assert [row["plan_id"] for row in rows] == ["d" * 64]
    assert rows[0]["owner"] == "peer-account"
    assert rows[0]["can_manage"] is True
    assert rows[0]["complete"] is True and rows[0]["unresolved_count"] == 0
    saved = client.post(
        "/api/asset-plans/save",
        headers=viewer,
        json={"target": "peer", "plan": own},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["plan"]["plan_id"] == "d" * 64


def test_remote_history_is_read_only_before_forwarding_mutations(tmp_path, monkeypatch):
    plan = {"plan_id": "asp1_" + "0" * 32, "entries": []}
    fake = _fake_remote(monkeypatch, admin=True, plans=[plan])
    client, _ = _client_and_accounts(tmp_path)
    viewer = _headers(client, "viewer", "viewer-pass-1")
    listed = client.get("/api/asset-plans?target=peer", headers=viewer)
    row, = listed.raise_for_status().json()["plans"]
    assert row["plan_id"] == plan["plan_id"] and not row["can_manage"]
    for method, args in (("save", {"plan": plan}), ("delete", {"plan_id": plan["plan_id"]})):
        response = client.post("/api/asset-plans/" + method, headers=viewer, json={"target": "peer", **args})
        assert response.status_code == 409 and response.json()["error"]["code"] == "asset_plan_read_only"
    assert all(call[1] in ("root.inventory", "asset.plan.list") for call in fake.calls)


def test_agent_cannot_invoke_removed_remote_management_but_local_capsule_build_works(
    tmp_path, monkeypatch
):
    _fake_remote(monkeypatch, admin=True)
    client, _ = _client_and_accounts(tmp_path)
    viewer = _headers(client, "viewer", "viewer-pass-1")

    def fake_execute(root, spec, args, token=None, ticket=None, stdin=None):
        return {
            "ok": True,
            "exit_code": 0,
            "receipt_id": None,
            "result": {"spec": spec.id},
            "console": {"stdout": "", "stderr": ""},
        }

    monkeypatch.setattr(bridge, "execute", fake_execute)
    for command in (
        "remote.run", "capsule.build", "capsule.remove", "run.run", "run.resume", "run.cancel",
        "remote.build-capsule",
        "remote.deploy-assets",
        "remote.deploy-plan",
        "remote.install",
        "remote.inventory",
        "remote.remove-capsule",
        "remote.uninstall-library",
        "remote.uninstall-slot",
    ):
        removed = client.post(
            "/api/execute",
            headers=viewer,
            json={"command": command, "args": {"name": "peer"}},
        )
        assert removed.status_code == 404, (command, removed.text)
        assert removed.json()["error"]["code"] == "unknown_command", command
    local_allowed = client.post(
        "/api/execute",
        headers=viewer,
        json=_build(),
    )
    assert local_allowed.status_code == 200, local_allowed.text
    assert local_allowed.json()["result"]["spec"] == "analysis.build"
    denied = client.post(
        "/api/execute",
        headers=viewer,
        json={
            "command": "account.create",
            "args": {"name": "intruder", "role": "agent"},
        },
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "permission_denied"


def test_remote_admin_login_does_not_permit_local_package_staging(tmp_path, monkeypatch):
    _fake_remote(monkeypatch, admin=False)
    client, _ = _client_and_accounts(tmp_path)
    viewer = _headers(client, "viewer", "viewer-pass-1")
    refused = client.post(
        "/api/packages/stage?name=ref.whl", headers=viewer, content=b"test-wheel"
    )
    assert refused.status_code == 403
    _fake_remote(monkeypatch, admin=True)
    refused = client.post(
        "/api/packages/stage?name=ref.whl", headers=viewer, content=b"test-wheel"
    )
    assert refused.status_code == 403
    owner = _headers(client, "owner", "owner-pass-1")
    allowed = client.post(
        "/api/packages/stage?name=ref.whl", headers=owner, content=b"test-wheel"
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["bytes"] == 10


def test_module_task_has_one_detailed_linked_receipt(tmp_path):
    """A module failure is the real result; the shell must not seal a blank twin."""
    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    submitted = client.post(
        "/api/tasks",
        headers=owner,
        json=_build(),
    )
    assert submitted.status_code == 200, submitted.text
    task = _wait(client, owner, submitted.json()["task"]["task_id"], timeout=10)
    assert task["state"] == "failed"
    assert task["error"]["code"] == "not_found"
    assert task["receipt_id"].startswith("rcp1_")

    rows = client.get("/api/receipts", headers=owner).json()["items"]
    assert [row["receipt_id"] for row in rows] == [task["receipt_id"]]
    assert rows[0]["account"] == "owner"
    assert rows[0]["started_at"]
    assert rows[0]["error"]["code"] == "not_found"
    assert rows[0]["task_id"] == task["task_id"]

    detail = client.get(f"/api/receipts/{task['receipt_id']}", headers=owner).json()
    assert detail["error"]["message"] == "No such analysis record in this account"
    assert [step["status"] for step in detail["task"]["steps"]][-1] == "failed"
    assert any(step["status"] == "failed" for step in detail["task"]["steps"][1:-1])
    console = client.get(
        f"/api/receipts/{task['receipt_id']}/console", headers=owner
    )
    assert console.status_code == 200, console.text
    assert console.json()["text"]


def test_remote_receipt_detail_uses_saved_task_and_serves_its_console(tmp_path):
    """A transport receipt stays sealed while its detail reflects the remote task."""
    from operonsi import command_tasks
    from operonsi.receipts import ReceiptStore

    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    viewer = _headers(client, "viewer", "viewer-pass-1")
    data = tmp_path / "data"
    task = command_tasks.create(
        data,
        command="remote.run",
        kind="capsule-run",
        target="lima80",
        account="owner",
    )
    sealed = ReceiptStore(data).write(
        command="remote.run",
        target="local",
        state="succeeded",
        started_at="2026-12-16T12:00:00.000Z",
        finished_at="2026-12-16T12:00:01.000Z",
        executor={"account": "owner"},
        extra={"task_id": task["task_id"]},
    )
    result = {"run_id": "run1_0123456789abcdef", "state": "succeeded"}
    command_tasks.update(
        data,
        task["task_id"],
        state="succeeded",
        receipt_id=sealed["receipt_id"],
        result=result,
        console={"stdout": "remote child stdout\n", "stderr": "remote child warning\n"},
        steps=[{"index": 1, "key": "done", "label": "远端完成", "status": "succeeded"}],
    )

    detail = client.get(f"/api/receipts/{sealed['receipt_id']}", headers=owner)
    assert detail.status_code == 200, detail.text
    document = detail.json()
    assert document["target"] == "local"
    assert document["task"]["target"] == "lima80"
    assert document["task"]["command"] == "remote.run"
    assert document["task"]["kind"] == "capsule-run"
    assert document["task"]["result"] == result
    # Enrichment is a read projection; the append-only receipt remains sealed.
    persisted = ReceiptStore(data).get(sealed["receipt_id"])
    assert persisted == sealed
    assert "task" not in persisted and "result" not in persisted

    console = client.get(
        f"/api/receipts/{sealed['receipt_id']}/console", headers=owner
    )
    assert console.status_code == 200, console.text
    assert console.json()["text"] == "remote child stdout\nremote child warning\n"
    assert client.get(f"/api/receipts/{sealed['receipt_id']}", headers=viewer).status_code == 404
    assert client.get(
        f"/api/receipts/{sealed['receipt_id']}/console", headers=viewer
    ).status_code == 404



def test_terminal_remote_task_reconciles_stale_progress_snapshot(tmp_path, monkeypatch):
    from operonsi import command_tasks
    from operonsi import root_remote

    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    viewer = _headers(client, "viewer", "viewer-pass-1")
    data = tmp_path / "data"
    task = command_tasks.create(
        data,
        command="remote.run",
        kind="capsule-run",
        target="lima80",
        account="owner",
    )
    remote_steps = [
        {"index": 1, "key": "execute", "status": "succeeded"},
        {"index": 2, "key": "run:prepare", "status": "succeeded"},
        {"index": 3, "key": "run:1", "status": "succeeded"},
    ]
    command_tasks.update(
        data,
        task["task_id"],
        state="succeeded",
        receipt_id="rcp1_not_materialised_here",
        steps=[
            {"index": 1, "key": "queued", "status": "succeeded"},
            {"index": 2, "key": "execute", "status": "succeeded"},
            {"index": 3, "key": "remote:execute", "status": "running"},
            {"index": 4, "key": "remote:run:prepare", "status": "running"},
            {"index": 5, "key": "remote:run:1", "status": "running"},
            {"index": 6, "key": "receipt", "status": "succeeded"},
            {"index": 7, "key": "done", "status": "succeeded"},
        ],
        progress={
            "task_id": "remote-task",
            "state": "running",
            "created_at": "2026-12-16T12:00:00Z",
            "started_at": "2026-12-16T12:00:00Z",
            "finished_at": None,
            "error": None,
            "steps": [dict(step, status="running") for step in remote_steps],
        },
        progress_error=None,
    )

    calls = []

    class FakeRemoteAdapter:
        def __init__(self, root_path, data_root=None):
            self.root_path = root_path

        def execute_named(self, name, method, params=None, timeout=None):
            calls.append((name, method, dict(params or {})))
            assert method == "task.progress"
            return {
                "task": {
                    "task_id": "remote-task",
                    "state": "succeeded",
                    "created_at": "2026-12-16T12:00:00Z",
                    "started_at": "2026-12-16T12:00:00Z",
                    "finished_at": "2026-12-16T12:00:01Z",
                    "error": None,
                    "steps": remote_steps,
                }
            }

    monkeypatch.setattr(root_remote, "RemoteAdapter", FakeRemoteAdapter)

    response = client.get("/api/tasks", headers=owner)
    assert response.status_code == 200, response.text
    got = response.json()["tasks"][0]
    assert got["state"] == "succeeded"
    assert got["progress"]["state"] == "succeeded"
    assert [item["status"] for item in got["steps"][2:5]] == ["succeeded"] * 3
    assert [item["key"] for item in got["steps"][-2:]] == ["receipt", "done"]
    assert len(calls) == 1
    assert calls[0][1] == "task.progress"
    assert calls[0][2] == {"kind": "capsule-run", "_client_task_id": task["task_id"]}

    assert client.get("/api/tasks", headers=owner).status_code == 200
    assert len(calls) == 1, "reconciled terminal task must not poll again"
    assert client.get("/api/tasks", headers=viewer).json()["tasks"] == []
    assert client.get(f"/api/tasks/{task['task_id']}", headers=viewer).status_code == 404
    assert len(calls) == 1



def test_terminal_remote_task_with_missing_progress_is_reconciled(tmp_path, monkeypatch):
    """A poll that lands before the remote task registers must not latch an error."""
    from operonsi import command_tasks
    from operonsi import root_remote

    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    data = tmp_path / "data"
    task = command_tasks.create(
        data,
        command="remote.build-capsule",
        kind="capsule-build",
        target="lima80",
        account="owner",
    )
    remote_steps = [
        {"index": 1, "key": "execute", "status": "succeeded"},
        {"index": 2, "key": "build:graph", "status": "succeeded"},
        {"index": 3, "key": "build:1", "status": "succeeded"},
        {"index": 4, "key": "build:store", "status": "succeeded"},
    ]
    command_tasks.update(
        data,
        task["task_id"],
        state="succeeded",
        receipt_id="rcp1_not_materialised_here",
        steps=[
            {"index": 1, "key": "queued", "status": "succeeded"},
            {"index": 2, "key": "execute", "status": "succeeded"},
            {"index": 3, "key": "remote:execute", "status": "running"},
            {"index": 4, "key": "remote:build:graph", "status": "running"},
            {"index": 5, "key": "remote:build:1", "status": "running"},
            {"index": 6, "key": "remote:build:store", "status": "running"},
            {"index": 7, "key": "receipt", "status": "succeeded"},
            {"index": 8, "key": "done", "status": "succeeded"},
        ],
        progress=None,
        progress_error={
            "code": "remote_progress_missing",
            "message": "remote root did not return task progress",
        },
    )

    calls = []

    class FakeRemoteAdapter:
        def __init__(self, root_path, data_root=None):
            self.root_path = root_path

        def execute_named(self, name, method, params=None, timeout=None):
            calls.append((name, method, dict(params or {})))
            assert method == "task.progress"
            return {
                "task": {
                    "task_id": "remote-task",
                    "state": "succeeded",
                    "created_at": "2026-12-16T12:00:00Z",
                    "started_at": "2026-12-16T12:00:00Z",
                    "finished_at": "2026-12-16T12:00:01Z",
                    "error": None,
                    "steps": remote_steps,
                }
            }

    monkeypatch.setattr(root_remote, "RemoteAdapter", FakeRemoteAdapter)

    response = client.get("/api/tasks", headers=owner)
    assert response.status_code == 200, response.text
    got = response.json()["tasks"][0]
    assert got["state"] == "succeeded"
    assert got["progress"]["state"] == "succeeded"
    assert [step["key"] for step in got["progress"]["steps"]] == [
        "execute", "build:graph", "build:1", "build:store",
    ]
    assert [item["status"] for item in got["steps"][2:6]] == ["succeeded"] * 4
    assert got["progress_error"] is None
    assert len(calls) == 1
    assert calls[0][1] == "task.progress"
    assert calls[0][2] == {"kind": "capsule-build", "_client_task_id": task["task_id"]}

    assert client.get("/api/tasks", headers=owner).status_code == 200
    assert len(calls) == 1, "reconciled terminal task must not poll again"


def test_cross_root_sealed_receipt_projects_remote_progress_over_local_steps(tmp_path):
    """Sealed transport receipt exposes real remote steps on top of local steps."""
    from operonsi import command_tasks
    from operonsi.receipts import ReceiptStore

    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    viewer = _headers(client, "viewer", "viewer-pass-1")
    data = tmp_path / "data"
    task = command_tasks.create(
        data,
        command="remote.run",
        kind="capsule-run",
        target="lima80",
        account="owner",
    )
    sealed = ReceiptStore(data).write(
        command="remote.run",
        target="local",
        state="succeeded",
        started_at="2026-12-16T12:00:00.000Z",
        finished_at="2026-12-16T12:00:01.000Z",
        executor={"account": "owner"},
        extra={"task_id": task["task_id"]},
    )
    local_steps = [
        {"index": 1, "key": "queued", "status": "succeeded"},
        {"index": 2, "key": "execute", "status": "succeeded"},
        {"index": 3, "key": "remote:execute", "status": "succeeded"},
        {"index": 4, "key": "remote:run:prepare", "status": "succeeded"},
        {"index": 5, "key": "remote:run:1", "status": "succeeded"},
        {"index": 6, "key": "receipt", "status": "succeeded"},
        {"index": 7, "key": "done", "status": "succeeded"},
    ]
    remote_progress = {
        "task_id": "remote-task",
        "state": "succeeded",
        "created_at": "2026-12-16T12:00:00Z",
        "started_at": "2026-12-16T12:00:00Z",
        "finished_at": "2026-12-16T12:00:01Z",
        "error": None,
        "steps": [
            {"index": 1, "key": "execute", "label": "在目标根执行命令", "status": "succeeded"},
            {"index": 2, "key": "run:prepare", "label": "准备运行", "status": "succeeded"},
            {"index": 3, "key": "run:1", "label": "执行步骤 1/1 · gc", "status": "succeeded"},
        ],
    }
    command_tasks.update(
        data,
        task["task_id"],
        state="succeeded",
        receipt_id=sealed["receipt_id"],
        result={"run_id": "run1_0123456789abcdef", "state": "succeeded"},
        steps=local_steps,
        progress=remote_progress,
        progress_error=None,
    )

    detail = client.get(f"/api/receipts/{sealed['receipt_id']}", headers=owner)
    assert detail.status_code == 200, detail.text
    document = detail.json()
    projection = document["task"]["progress"]
    # The remote overlay is its own real, three-step snapshot; the local
    # scheduler's seven steps stay intact and are not merged with the remote.
    assert projection["state"] == "succeeded"
    assert [step["key"] for step in projection["steps"]] == ["execute", "run:prepare", "run:1"]
    assert [step["status"] for step in projection["steps"]] == ["succeeded"] * 3
    assert [step["key"] for step in document["task"]["steps"]] == [step["key"] for step in local_steps]
    assert len(document["task"]["steps"]) == 7
    assert document["task"]["progress_error"] is None
    assert document.get("progress") is None
    assert "progress" not in document

    # A read projection must not let a caller mutate the stored task or the
    # append-only receipt ledger.
    projection["steps"][0]["status"] = "failed"
    again = client.get(f"/api/receipts/{sealed['receipt_id']}", headers=owner).json()
    assert again["task"]["progress"]["steps"][0]["status"] == "succeeded"
    assert again["task"]["progress"] == remote_progress
    assert [step["status"] for step in again["task"]["steps"]] == ["succeeded"] * 7
    persisted = ReceiptStore(data).get(sealed["receipt_id"])
    assert persisted == sealed
    assert "task" not in persisted and "progress" not in persisted

    assert client.get(f"/api/receipts/{sealed['receipt_id']}", headers=viewer).status_code == 404
    assert client.get(f"/api/tasks/{task['task_id']}", headers=viewer).status_code == 404
def test_owner_and_second_admin_see_all_users_tasks_and_receipts(tmp_path):
    from operonsi.accounts import Accounts
    from src.web.v0 import create_app

    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    for username, role in (
        ("boss", "owner"), ("ada", "admin"), ("alice", "agent"), ("bob", "agent"),
    ):
        accounts.create(username, role, password=username + "-pass-1")
    with TestClient(create_app(tmp_path)) as client:
        def login(username):
            response = client.post(
                "/api/auth/login",
                json={"account": username, "password": username + "-pass-1"},
            )
            assert response.status_code == 200, response.text
            return {"Authorization": "Bearer " + response.json()["token"]}

        boss, ada, alice, bob = map(login, ("boss", "ada", "alice", "bob"))
        submitted = client.post(
            "/api/tasks", headers=alice,
            json=_build(),
        )
        assert submitted.status_code == 200, submitted.text
        task = _wait(client, alice, submitted.json()["task"]["task_id"], timeout=10)
        assert task["state"] == "failed" and task["receipt_id"]
        task_id, receipt_id = task["task_id"], task["receipt_id"]

        for headers in (boss, ada, alice):
            tasks = client.get("/api/tasks", headers=headers)
            assert tasks.status_code == 200, tasks.text
            assert task_id in {row["task_id"] for row in tasks.json()["tasks"]}
            assert client.get(f"/api/tasks/{task_id}", headers=headers).status_code == 200
            receipts = client.get("/api/receipts", headers=headers)
            assert receipts.status_code == 200, receipts.text
            assert receipt_id in {row["receipt_id"] for row in receipts.json()["items"]}
            detail = client.get(f"/api/receipts/{receipt_id}", headers=headers)
            assert detail.status_code == 200, detail.text
            assert detail.json()["task"]["task_id"] == task_id
            console = client.get(f"/api/receipts/{receipt_id}/console", headers=headers)
            assert console.status_code == 200, console.text
            assert console.json()["text"]

        assert client.get("/api/tasks", headers=bob).json()["tasks"] == []
        assert client.get(f"/api/tasks/{task_id}", headers=bob).status_code == 404
        assert client.get("/api/receipts", headers=bob).json()["items"] == []
        assert client.get(f"/api/receipts/{receipt_id}", headers=bob).status_code == 404
        assert client.get(f"/api/receipts/{receipt_id}/console", headers=bob).status_code == 404


def test_account_switch_after_logout_cannot_read_or_mutate_foreign_asset_plan(tmp_path):
    """V2-25 backend guard: the saved-plan authority follows the live session."""
    client, accounts = _client_and_accounts(tmp_path)
    accounts.create("other", "agent", password="other-pass-1")
    first = _headers(client, "viewer", "viewer-pass-1")
    first_plan = _strict_capsule_plan(tmp_path, "3" * 64, "viewer", "cap1_0123456789ab")
    other_plan = _strict_capsule_plan(tmp_path, "4" * 64, "other", "cap1_ba9876543210")

    listed = client.get("/api/asset-plans", headers=first)
    assert listed.status_code == 200
    assert [row["plan_id"] for row in listed.json()["plans"]] == [first_plan["plan_id"]]
    # There is no by-id asset-plan route; an old plan id in the DOM cannot be
    # turned into fresh plan data with the current bearer token.
    by_id = client.get(f"/api/asset-plans/{first_plan['plan_id']}", headers=first)
    assert by_id.status_code == 404
    assert first_plan["plan_id"] not in by_id.text

    assert client.post("/api/auth/logout", headers=first).json() == {"ok": True}
    old_token = client.get("/api/asset-plans", headers=first)
    assert old_token.status_code == 401
    assert old_token.json()["error"]["code"] == "invalid_token"

    second = _headers(client, "other", "other-pass-1")
    listed = client.get("/api/asset-plans", headers=second)
    assert listed.status_code == 200
    assert [row["plan_id"] for row in listed.json()["plans"]] == [other_plan["plan_id"]]
    saved = client.post(
        "/api/asset-plans/save",
        headers=second,
        json={"target": "local", "plan": first_plan},
    )
    assert saved.status_code == 403
    assert saved.json()["error"]["code"] == "permission_denied"
    deleted = client.post(
        "/api/asset-plans/delete",
        headers=second,
        json={"target": "local", "plan_id": first_plan["plan_id"]},
    )
    assert deleted.status_code == 403
    assert deleted.json()["error"]["code"] == "permission_denied"
    still_owned = client.get("/api/asset-plans", headers=_headers(client, "viewer", "viewer-pass-1"))
    assert [row["plan_id"] for row in still_owned.json()["plans"]] == [first_plan["plan_id"]]
def test_terminal_remote_task_with_remote_unreachable_is_not_repolled(tmp_path, monkeypatch):
    """A persisted 15s unreachable failure must not block every receipt list read."""
    from operonsi import command_tasks
    from operonsi import root_remote
    from operonsi.receipts import ReceiptStore

    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    data = tmp_path / "data"
    task = command_tasks.create(
        data,
        command="remote.run",
        kind="capsule-run",
        target="lima80",
        account="owner",
    )
    sealed = ReceiptStore(data).write(
        command="remote.run",
        target="local",
        state="succeeded",
        started_at="2026-12-17T03:00:00.000Z",
        finished_at="2026-12-17T03:00:01.000Z",
        executor={"account": "owner"},
        extra={"task_id": task["task_id"]},
    )
    command_tasks.update(
        data,
        task["task_id"],
        state="succeeded",
        receipt_id=sealed["receipt_id"],
        progress=None,
        progress_error={
            "code": "remote_unreachable",
            "message": "remote root did not answer within 15s",
        },
    )

    calls = []

    class FailingAdapter:
        def __init__(self, root_path, data_root=None):
            self.root_path = root_path

        def execute_named(self, name, method, params=None, timeout=None):
            calls.append((name, method, dict(params or {})))
            raise AssertionError("remote_unreachable terminal task must not be polled")

    monkeypatch.setattr(root_remote, "RemoteAdapter", FailingAdapter)

    response = client.get("/api/receipts", headers=owner)
    assert response.status_code == 200, response.text
    rows = {row["receipt_id"]: row for row in response.json()["items"]}
    assert sealed["receipt_id"] in rows
    assert rows[sealed["receipt_id"]].get("task_id") == task["task_id"]
    assert calls == []

    listed = client.get("/api/tasks", headers=owner)
    assert listed.status_code == 200
    assert listed.json()["tasks"][0]["progress"] is None
    assert listed.json()["tasks"][0]["progress_error"]["code"] == "remote_unreachable"
    assert calls == []


def test_receipt_list_does_not_wait_for_remote_progress_poll(tmp_path, monkeypatch):
    """The first receipt-list response must not wait for a slow remote poll."""
    from operonsi import command_tasks
    from operonsi import root_remote

    client, _ = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    data = tmp_path / "data"
    task = command_tasks.create(
        data,
        command="remote.build-capsule",
        kind="capsule-build",
        target="lima80",
        account="owner",
    )
    command_tasks.update(
        data,
        task["task_id"],
        state="succeeded",
        progress=None,
        progress_error={
            "code": "remote_progress_missing",
            "message": "remote root did not return task progress",
        },
    )
    started = threading.Event()
    release = threading.Event()

    class BlockingAdapter:
        def __init__(self, root_path, data_root=None):
            self.root_path = root_path

        def execute_named(self, name, method, params=None, timeout=None):
            started.set()
            if not release.wait(5):
                raise AssertionError("test did not release remote poll")
            return {
                "task": {
                    "task_id": "remote-task",
                    "state": "succeeded",
                    "created_at": "2026-12-17T03:00:00Z",
                    "started_at": "2026-12-17T03:00:00Z",
                    "finished_at": "2026-12-17T03:00:01Z",
                    "error": None,
                    "steps": [],
                }
            }

    monkeypatch.setattr(root_remote, "RemoteAdapter", BlockingAdapter)

    response_box = []
    request_thread = threading.Thread(
        target=lambda: response_box.append(client.get("/api/receipts", headers=owner))
    )
    request_thread.start()
    try:
        assert started.wait(5), "background remote poll did not start"
        request_thread.join(timeout=1.0)
        still_blocked = request_thread.is_alive()
    finally:
        release.set()
        request_thread.join(timeout=5)
    assert not still_blocked, "receipt list must not wait for remote reconciliation"
    assert len(response_box) == 1 and response_box[0].status_code == 200

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if (command_tasks.read(data, task["task_id"]) or {}).get("progress"):
            break
        time.sleep(0.02)
    final = command_tasks.read(data, task["task_id"])
    assert final["progress"]["state"] == "succeeded"
    assert final["progress_error"] is None

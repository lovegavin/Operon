"""Ordinary-account graph/capsule/run gates and personal asset-plan ownership."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from operon.accounts import Accounts
from operon.assets import resolver
from src.web.v0 import create_app


def _accounts(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="owner-pass-1")
    accounts.create("alice", "agent", password="alice-pass-1")
    accounts.create("bob", "agent", password="bob-pass-1")
    return accounts


def _headers(client, username, password):
    response = client.post(
        "/api/auth/login", json={"account": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def _graph_document():
    return {
        "graph_id": "analyst_graph",
        "name": "Analyst graph",
        "nodes": [
            {
                "id": "only",
                "operator": {
                    "library": {"name": "demo", "version": "1.0.0"},
                    "operator": "demo.only",
                },
                "params": {},
            }
        ],
        "edges": [],
        "requirements": [],
    }


def _personal_plan(root, actor):
    data = root / "data"
    workspace = data / "workspaces" / actor
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "input.txt").write_bytes(b"personal plan input\n")
    requirements = {
        "schema": "asset-requirements/1",
        "requirements": [
            {
                "id": "input_file",
                "kind": "file",
                "mount": "input",
                "required": True,
                "selector": {"path_hint": "input.txt"},
            }
        ],
    }
    plan = resolver.resolve(data, requirements, actor, capsule_id="a" * 64)
    resolver.save_plan(data, plan)
    return plan


def test_saved_graph_cannot_start_historical_http_commands(tmp_path):
    _accounts(tmp_path)
    client = TestClient(create_app(tmp_path))
    alice = _headers(client, "alice", "alice-pass-1")
    graph_file = tmp_path / "analyst_graph.json"
    graph_file.write_text(json.dumps(_graph_document()), encoding="utf-8")

    saved = client.post(
        "/api/execute",
        headers=alice,
        json={"command": "graph.save", "args": {"file": str(graph_file)}},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json().get("ok") is True, saved.text

    for command, args in (
        ("capsule.build", {"graph": "analyst_graph"}),
        ("run.run", {"capsule": "cap1_" + "a" * 64}),
        ("run.resume", {"run": "run1_" + "a" * 32}),
        ("run.cancel", {"run": "run1_" + "a" * 32}),
        ("remote.run", {"name": "lab", "capsule": "cap1_" + "a" * 64}),
    ):
        for url, status, code in (("/api/execute", 404, "unknown_command"), ("/api/tasks", 400, "invalid_argument")):
            response = client.post(url, headers=alice, json={"command": command, "args": args})
            assert response.status_code == status and response.json()["error"]["code"] == code, response.text
    assert client.get("/api/tasks", headers=alice).json()["tasks"] == []
    assert not (tmp_path / "data" / "runs").exists()


def test_personal_asset_plan_cannot_be_selected_or_changed_by_another_account(tmp_path):
    _accounts(tmp_path)
    plan = _personal_plan(tmp_path, "bob")
    client = TestClient(create_app(tmp_path))
    alice = _headers(client, "alice", "alice-pass-1")
    bob = _headers(client, "bob", "bob-pass-1")
    owner = _headers(client, "owner", "owner-pass-1")
    path = tmp_path / "data" / "plans" / (plan["plan_id"] + ".json")
    before = path.read_bytes()
    assert client.get("/api/asset-plans", headers=alice).json()["plans"] == []
    for headers in (owner, bob):
        row, = client.get("/api/asset-plans", headers=headers).json()["plans"]
        assert row["owner"] == "bob" and row["plan_id"] == plan["plan_id"]
    for action, payload in (
        ("save", {"plan": {**plan, "created_by": {"username": "alice"}}}),
        ("delete", {"plan_id": plan["plan_id"]}),
    ):
        denied = client.post("/api/asset-plans/" + action, headers=alice, json=payload)
        assert denied.status_code == 403 and denied.json()["error"]["code"] == "permission_denied"
    for headers in (alice, bob, owner):
        response = client.post("/api/execute", headers=headers, json={
            "command": "run.run", "args": {"capsule": "cap1_" + "a" * 64, "asset_plan": plan["plan_id"]},
        })
        assert response.status_code == 404 and response.json()["error"]["code"] == "unknown_command"
    assert path.read_bytes() == before


def test_http_history_checks_the_owner_before_returning_status_or_journal(tmp_path):
    _accounts(tmp_path)
    data = tmp_path / "data"
    run_id = "run1_" + "c" * 32
    record = data / "runs" / run_id / "run.json"
    journal = data / "journal" / (run_id + ".jsonl")
    record.parent.mkdir(parents=True)
    journal.parent.mkdir()
    record.write_text(json.dumps({
        "run_id": run_id, "status": "succeeded", "actor": "bob", "steps": [{"name": "private-history"}],
    }), encoding="utf-8")
    journal.write_text(json.dumps({
        "event": "finish", "step": -1, "state": "succeeded", "detail": {"note": "private-history"},
    }) + "\n", encoding="utf-8")
    client = TestClient(create_app(tmp_path))
    before = (record.read_bytes(), journal.read_bytes())
    for actor in ("alice", "bob", "owner"):
        headers = _headers(client, actor, actor + "-pass-1")
        for command in ("run.status", "run.journal"):
            response = client.post("/api/execute", headers=headers, json={
                "command": command, "args": {"run": run_id},
            })
            assert response.status_code == 200, response.text
            if actor == "alice":
                assert not response.json()["ok"] and "run_not_found" in response.text
                assert "private-history" not in response.text
            else:
                assert response.json()["ok"] and "private-history" in response.text
    assert (record.read_bytes(), journal.read_bytes()) == before


def test_current_analysis_result_belongs_to_submitting_agent(tmp_path):
    _accounts(tmp_path)
    client = TestClient(create_app(tmp_path))
    alice = _headers(client, "alice", "alice-pass-1")
    bob = _headers(client, "bob", "bob-pass-1")

    def call(headers, command, **args):
        response = client.post("/api/execute", headers=headers, json={"command": "analysis." + command, "args": args})
        assert response.status_code == 200, response.text
        return response.json()

    raw = "city,amount\nOslo,4\nOslo,8\n"
    run = call(alice, "group", csv=raw, group="city", value="amount")
    assert run["ok"], run
    result = run["result"]
    assert result["result"]["groups"] == [{"group": "Oslo", "sum": 12, "mean": 6, "count": 2}]
    args = {"capsule": result["capsule_id"], "run": result["run_id"]}
    assert call(alice, "result", **args)["result"] == result
    assert call(bob, "list")["result"] == {"capsules": [], "graphs": []}
    denied = call(bob, "result", **args)
    assert not denied["ok"] and "Oslo" not in json.dumps(denied)

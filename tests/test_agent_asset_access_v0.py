"""Ordinary-account graph/capsule/run gates and personal asset-plan ownership."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from operon.accounts import Accounts
from operon.assets import resolver
import operon.root_modules as root_modules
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


def test_agent_can_submit_own_graph_capsule_build_and_run(tmp_path):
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
    ):
        response = client.post(
            "/api/tasks", headers=alice, json={"command": command, "args": args}
        )
        assert response.status_code == 200, response.text
        assert response.json().get("ok") is True, response.text


def test_agent_cannot_run_another_accounts_personal_asset_plan(tmp_path, monkeypatch):
    _accounts(tmp_path)
    bob_plan = _personal_plan(tmp_path, "bob")
    # The plan-owner check runs before run_service.start. Bypass the separate
    # capsule lookup in this focused unit test (the real capsule is not needed
    # to prove that alice cannot select bob's personal plan by id).
    monkeypatch.setattr(root_modules, "_capsule_owner", lambda ctx, capsule_id: "alice")
    payload = {"capsule": "cap1_" + "a" * 64, "asset_plan": bob_plan["plan_id"]}
    body = root_modules._run(
        payload, {"data": tmp_path / "data", "account": "alice", "role": "agent"}
    )
    assert body.get("code") == "forbidden", body
    assert body.get("message") == "asset plan belongs to another account", body

    # The owner/admin remains allowed past this ownership guard.
    other = root_modules._run(
        payload, {"data": tmp_path / "data", "account": "owner", "role": "owner"}
    )
    assert other.get("message") != "asset plan belongs to another account", other


def _http_run(client, headers, args):
    response = client.post(
        "/api/execute", headers=headers, json={"command": "run.run", "args": args}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body.get("ok") is False, body
    stderr = (body.get("console") or {}).get("stderr", "")
    return stderr


def test_http_run_command_rejects_another_accounts_asset_plan(tmp_path, monkeypatch):
    """Exercise the real root_cli run path, not only the unused root_modules._run."""
    _accounts(tmp_path)
    bob_plan = _personal_plan(tmp_path, "bob")
    client = TestClient(create_app(tmp_path))
    alice = _headers(client, "alice", "alice-pass-1")
    monkeypatch.setattr(root_modules, "_capsule_owner", lambda ctx, capsule_id: "alice")
    stderr = _http_run(
        client,
        alice,
        {"capsule": "cap1_" + "a" * 64, "asset_plan": bob_plan["plan_id"]},
    )
    assert "asset plan belongs to another account" in stderr


def test_http_run_command_rejects_another_accounts_capsule(tmp_path, monkeypatch):
    _accounts(tmp_path)
    client = TestClient(create_app(tmp_path))
    alice = _headers(client, "alice", "alice-pass-1")
    monkeypatch.setattr(root_modules, "_capsule_owner", lambda ctx, capsule_id: "bob")
    stderr = _http_run(client, alice, {"capsule": "cap1_" + "a" * 64})
    assert "capsule belongs to another account" in stderr

"""Account boundaries for commands, receipts, pending plans and live Studio tasks."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from operonsi import command_tasks, mcp_server
from operonsi.mailbox import Mailbox
from operonsi.receipts import ReceiptError, ReceiptStore
from operonsi.root_loop import RootLoop
from test_root_cli import invoke
from test_web_tasks import _build, _client_and_accounts, _headers, _wait


def _cli(root, headers, *args):
    token = headers["Authorization"].split()[1]
    result = invoke(root, ["--json", "--token", token, *args])
    assert result.code == 0, result.err
    return json.loads(result.out)


def _viewer(client):
    return _headers(client, "viewer", "viewer-pass-1")


def _new_viewer(client, accounts):
    accounts.delete("viewer")
    accounts.create("viewer", "agent", password="viewer-pass-1")
    return _viewer(client)


def test_plan_id_lookup_chooses_last_visible_receipt_even_when_it_failed(tmp_path):
    client, accounts = _client_and_accounts(tmp_path)
    viewer = _viewer(client)
    key = accounts.issue_mcp_key("viewer", scope="receipt.show,receipt.wait")["key"]
    store = ReceiptStore(tmp_path / "data")
    plan = "shared"
    mine = store.write(command="analysis.build", state="failed", plan_id=plan,
                       executor={"account": "viewer"}, error={"code": "sample_failure"},
                       started_at="2026-01-01T10:00:00Z")
    for i, extra in enumerate(({}, {"owner": "owner"}, {"requester": None}, {"initiator": {}})):
        hidden = store.write(command="analysis.build", plan_id=plan,
                             executor={"account": "viewer" if extra else "owner"}, extra=extra,
                             started_at=f"2026-01-01T10:00:0{i + 1}Z")
        assert store.wait(receipt_id=hidden["receipt_id"], timeout=0, visible=lambda doc: doc == mine) is None
    assert _cli(tmp_path, viewer, "receipt", "show", plan) == mine
    assert _cli(tmp_path, viewer, "receipt", "wait", plan, "--timeout", "0") == mine
    assert _cli(tmp_path, viewer, "receipt", "ls", "--plan-id", plan)["receipts"] == [mine]
    rows = client.get("/api/receipts?limit=1&family=analysis", headers=viewer).json()["items"]
    assert [r["receipt_id"] for r in rows] == [mine["receipt_id"]]
    for cmd, args in (("receipt.show", {"id": plan}), ("receipt.wait", {"plan_id": plan, "timeout": 0})):
        result = client.post("/api/execute", headers=viewer, json={"command": cmd, "args": args}).json()
        assert result["ok"] and result["result"] == mine
        assert mcp_server.dispatch_tool(tmp_path, key, cmd, args) == mine
        assert not mcp_server.payload_is_error(mine, command_id=cmd)
    assert mcp_server.payload_is_error(mine, command_id="analysis.build")
    assert _cli(tmp_path, _new_viewer(client, accounts), "receipt", "ls")["receipts"] == []


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1])
def test_invalid_wait_timeout_rejected_before_polling(tmp_path, value):
    with pytest.raises(ReceiptError) as caught:
        ReceiptStore(tmp_path / "data").wait(plan_id="not-found", timeout=value)
    assert caught.value.code == "invalid_timeout"


def test_recreated_account_cannot_process_earlier_inbox_or_read_its_rejections(tmp_path):
    client, accounts = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    old = _viewer(client)
    payload = tmp_path / "env.json"
    payload.write_text('{"kind": "env-status"}', encoding="utf-8")

    def put(headers):
        return _cli(tmp_path, headers, "mailbox", "put", "--module", "env", "--version", "1",
                    "--file", str(payload))["plan_id"]

    bound = put(old)
    unbound = Mailbox(tmp_path / "data").submit("env", "1", "env-status", {"kind": "env-status"},
                                                actor={"account": "viewer", "role": "agent"})["plan_id"]
    fresh = _new_viewer(client, accounts)
    assert _cli(tmp_path, fresh, "mailbox", "ls")["plans"] == []
    current = put(fresh)
    assert RootLoop(tmp_path).run_once() == 3
    assert [p["plan_id"] for p in _cli(tmp_path, fresh, "mailbox", "ls", "--state", "done")["plans"]] == [current]
    assert _cli(tmp_path, fresh, "receipt", "show", current)["state"] == "succeeded"
    for plan_id in [bound, unbound]:
        denied = _cli(tmp_path, owner, "receipt", "show", plan_id)
        assert denied["state"] == "failed" and denied["detail"]["code"] == "account_changed"
        assert _cli(tmp_path, fresh, "receipt", "ls", "--plan-id", plan_id)["receipts"] == []
        assert client.get("/api/receipts/" + denied["receipt_id"], headers=fresh).status_code == 404


def test_recreated_account_has_its_own_tasks_live_receipts_and_console(tmp_path):
    client, accounts = _client_and_accounts(tmp_path)
    owner = _headers(client, "owner", "owner-pass-1")
    data = tmp_path / "data"

    def submit(headers):
        response = client.post("/api/tasks", headers=headers, json=_build()).raise_for_status().json()
        task = _wait(client, headers, response["task"]["task_id"])
        assert task["state"] == "failed" and task["receipt_id"]
        receipt = ReceiptStore(data).get(task["receipt_id"])
        assert task["account_created_at"] == receipt["account_created_at"]
        assert receipt["state"] == "failed"
        return task

    old = _viewer(client)
    sealed = submit(old)
    live = command_tasks.create(data, account="viewer", kind="capsule-build", command="analysis.build")
    command_tasks.append_console(data, live["task_id"], "stdout", "earlier output")
    addresses = ["/api/tasks/" + task["task_id"] for task in (sealed, live)]
    for rid in [sealed["receipt_id"], "live:" + sealed["task_id"], "live:" + live["task_id"]]:
        addresses.extend(["/api/receipts/" + rid, "/api/receipts/" + rid + "/console"])
    assert "earlier output" in client.get(addresses[-1], headers=old).json()["text"]
    fresh = _new_viewer(client, accounts)
    for path in addresses:
        assert client.get(path, headers=fresh).status_code == 404, path
        assert client.get(path, headers=owner).status_code == 200, path
    assert client.get("/api/tasks", headers=fresh).json()["tasks"] == []
    assert client.get("/api/receipts", headers=fresh).json()["items"] == []
    new = submit(fresh)
    assert new["account_created_at"] != sealed["account_created_at"]
    command_tasks.update(data, live["task_id"], created_at="2099-12-31T23:59:59Z")
    assert client.get("/api/tasks?limit=1", headers=fresh).json()["tasks"] == [new]
    row, = client.get("/api/receipts?limit=1", headers=fresh).json()["items"]
    assert row["receipt_id"] == new["receipt_id"] and row["task_id"] == new["task_id"]
    assert client.get("/api/receipts/" + new["receipt_id"] + "/console", headers=fresh).status_code == 200


def test_console_checks_location_and_stored_digest(tmp_path):
    client, _ = _client_and_accounts(tmp_path)
    viewer = _viewer(client)
    data = tmp_path / "data"
    store = ReceiptStore(data)
    payload = tmp_path / "env.json"
    payload.write_text('{"kind": "env-status"}', encoding="utf-8")
    plan = _cli(tmp_path, viewer, "mailbox", "put", "--module", "env", "--version", "1",
                "--file", str(payload))["plan_id"]
    assert RootLoop(tmp_path).run_once() == 1
    sealed = store.wait(plan_id=plan, timeout=0)
    url = "/api/receipts/" + sealed["receipt_id"] + "/console"
    assert client.get(url, headers=viewer).status_code == 200
    Path(sealed["detail"]["console_path"]).write_bytes(b"unrelated")
    assert client.get(url, headers=viewer).status_code == 404
    outside = store.write(command="env.status", executor={"account": "viewer"}, console={"path": str(payload)})
    assert client.get("/api/receipts/" + outside["receipt_id"] + "/console", headers=viewer).status_code == 404


def test_http_wait_does_not_block_commands_or_return_after_logout(tmp_path, monkeypatch):
    client, accounts = _client_and_accounts(tmp_path)
    viewer = _viewer(client)
    owner = _headers(client, "owner", "owner-pass-1")
    waiting = Event()
    original = ReceiptStore.wait

    def wait(store, **kwargs):
        waiting.set()
        return original(store, **kwargs)

    monkeypatch.setattr(ReceiptStore, "wait", wait)
    with ThreadPoolExecutor(2) as pool:
        request = {"command": "receipt.wait", "args": {"plan_id": "pending", "timeout": 5}}
        pending = pool.submit(client.post, "/api/execute", headers=viewer, json=request)
        assert waiting.wait(3)
        other = pool.submit(client.post, "/api/execute", headers=owner, json={"command": "receipt.ls"})
        assert other.result(timeout=2).json()["ok"] and not pending.done()
        accounts.logout(viewer["Authorization"].split()[1])
        document = ReceiptStore(tmp_path / "data").write(command="env.status", plan_id="pending",
                                                        executor={"account": "viewer"})
        outcome = pending.result(timeout=3).json()
        assert not outcome["ok"] and outcome["result"] is None
        assert document["sha256"] not in json.dumps(outcome)

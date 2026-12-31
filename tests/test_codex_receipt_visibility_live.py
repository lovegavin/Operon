"""Read previously issued receipts through a real Codex client and the other root APIs."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import time

import httpx
import pytest

from legacy_graph_fixture import seed_graph
from operonsi.accounts import Accounts
from operonsi.receipts import ReceiptStore
from operonsi.tree_registry import root_fingerprint
from test_analysis_http_mcp import gateway
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_queue_live import _select
from test_graphs_v0 import graph_document
from test_root_cli import invoke


_RECEIPTS = "receipt.ls,receipt.show,receipt.wait"
_TOOLS = {"receipt__ls", "receipt__show", "receipt__wait"}
_PASSWORDS = {"owner": "Owner-Test-12345", "alice": "Alice-Test-12345"}


def _login(cli, account):
    cli("logout")
    cli("login", "--user", account, "--password-stdin", stdin=_PASSWORDS[account] + "\n")


@contextmanager
def _alice(owner):
    with httpx.Client(base_url=owner.base_url, trust_env=False) as web:
        login = web.post("/api/auth/login", json={"account": "alice", "password": _PASSWORDS["alice"]})
        web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
        yield web


def _execute(web, command, **args):
    return web.post("/api/execute", json={"command": command, "args": args}).raise_for_status().json()


def _put(cli, root, name, module, kind, **fields):
    path = root / (name + ".json")
    path.write_text(json.dumps({"kind": kind, **fields}), encoding="utf-8")
    submitted = cli("mailbox", "put", "--module", module, "--version", "1", "--file", str(path))
    assert submitted["kind"] == kind
    return submitted["plan_id"]


def _graph_plan(cli, root, account):
    graph = graph_document(graph_id=account, name="旧图 " + account)
    seed_graph(root / "data", graph, created_by=account)
    return _put(cli, root, account, "graph", "graph-show", graph_id=account)


def _sealed(root, plan_id):
    document, = [doc for doc in ReceiptStore(root / "data").list() if doc["plan_id"] == plan_id]
    assert document["state"] == "succeeded"
    return document


def _result_error(reply, code):
    assert reply["isError"]
    body = json.loads(reply["content"][0]["text"])
    assert body["error"]["code"] == code and not body.get("result")
    return body["error"]


def _visible(call, document):
    receipt, plan = document["receipt_id"], document["plan_id"]
    shown = _payload(call("show", id=receipt))
    assert shown["receipt_id"] == receipt and shown["plan_id"] == plan
    assert shown["sha256"] == document["sha256"]
    assert _payload(call("show", id=plan)) == _payload(call("wait", plan_id=plan, timeout=0)) == shown
    return shown


def _hidden(call, document, web):
    receipt, plan = document["receipt_id"], document["plan_id"]
    for verb, fields, code in (
        ("show", {"id": receipt}, "receipt_unknown"), ("show", {"id": plan}, "receipt_unknown"),
        ("wait", {"plan_id": plan, "timeout": 0}, "receipt_timeout"),
    ):
        reply = call(verb, **fields)
        error = _result_error(reply, code)
        assert document["sha256"] not in json.dumps(reply)
        http = _execute(web, "receipt." + verb, **fields)
        assert not http["ok"] and http["error"] == error
        assert document["sha256"] not in json.dumps(http)
    for suffix in ("", "/console"):
        response = web.get("/api/receipts/" + receipt + suffix)
        assert response.status_code == 404 and response.json()["error"]["code"] == "receipt_unknown"


def _listed(call, web):
    listing = _payload(call("ls"))
    assert _execute(web, "receipt.ls")["result"] == listing
    items = web.get("/api/receipts?limit=500").raise_for_status().json()["items"]
    assert {item["receipt_id"] for item in items} == {row["receipt_id"] for row in listing["receipts"]}
    return listing


@native_client
@pytest.mark.parametrize("gateway", [("mailbox.ls", False)], indirect=True)
def test_codex_mailbox_only_lists_own_plans_before_and_after_processing(gateway, tmp_path):
    config, owner, cli, key = gateway
    private = _graph_plan(cli, tmp_path, "owner")
    _login(cli, "alice")
    mine = _graph_plan(cli, tmp_path, "alice")
    with _alice(owner) as web, _codex(config, tmp_path / "邮箱", family="mailbox") as (tools, call):
        assert set(tools) == {"mailbox__ls"}
        for state in ("inbox", "done"):
            if state == "done":
                _login(cli, "owner")
                assert cli("host", "run", "--once")["executed"] == 2
                _login(cli, "alice")
            for args in ({}, {"module": "graph", "version": "1"}):
                fields = {**args, "state": state}
                rows = _payload(call("ls", **fields))
                assert [row["plan_id"] for row in rows["plans"]] == [mine]
                assert rows["plans"][0]["actor"]["account"] == "alice"
                flags = ["--module", "graph", "--version", "1"] if args else []
                assert rows == cli("mailbox", "ls", "--state", state, *flags)
                assert rows == _execute(web, "mailbox.ls", **fields)["result"]
                all_plans = _execute(owner, "mailbox.ls", **fields)["result"]["plans"]
                assert {row["plan_id"] for row in all_plans} == {private, mine}
        assert _payload(call("ls"))["plans"] == []
        _login(cli, "owner")
        cli("mcp-token", "revoke", key)
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("ls", state="done")


@native_client
@pytest.mark.parametrize("gateway", [(_RECEIPTS, False)], indirect=True)
def test_codex_graph_receipt_content_and_wait_stay_with_submitter(gateway, tmp_path, record_property):
    config, owner, cli, key = gateway
    private = _graph_plan(cli, tmp_path, "owner")
    _login(cli, "alice")
    mine = _graph_plan(cli, tmp_path, "alice")
    _login(cli, "owner")
    with _alice(owner) as web, _codex(config, tmp_path / "回执", family="receipt") as (tools, call):
        assert set(tools) == _TOOLS
        _result_error(call("wait", plan_id=mine, timeout=0), "receipt_timeout")
        assert cli("host", "run", "--once")["executed"] == 2
        own_doc, other_doc = _sealed(tmp_path, mine), _sealed(tmp_path, private)
        assert other_doc["detail"]["graph"]["name"] == "旧图 owner"
        _login(cli, "alice")
        shown = _visible(call, own_doc)
        assert shown["detail"]["graph"]["name"] == "旧图 alice"
        rid = shown["receipt_id"]
        assert cli("receipt", "show", rid) == cli("receipt", "show", mine) == shown
        assert cli("receipt", "wait", mine, "--timeout", "0") == shown
        assert _execute(web, "receipt.wait", plan_id=mine, timeout=0)["result"] == shown
        assert web.get("/api/receipts/" + rid).raise_for_status().json() == shown
        assert "graph alice" in web.get("/api/receipts/" + rid + "/console").raise_for_status().json()["text"]
        _hidden(call, other_doc, web)
        started = time.monotonic()
        _result_error(call("wait", plan_id=private, timeout=1), "receipt_timeout")
        assert time.monotonic() - started >= .95
        for identifier in (private, other_doc["receipt_id"]):
            denied = invoke(tmp_path, ["--json", "receipt", "show", identifier])
            assert denied.code != 0 and json.loads(denied.err)["error"]["code"] == "receipt_unknown"
        listing = _listed(call, web)
        assert listing == cli("receipt", "ls")
        assert cli("receipt", "ls", "--plan-id", private)["receipts"] == []
        assert cli("receipt", "ls", "--plan-id", mine)["receipts"] == [shown]
        assert [row for row in listing["receipts"] if row["plan_id"]] == [shown]
        assert "旧图 owner" not in json.dumps(listing, ensure_ascii=False)
        _login(cli, "owner")
        cli("mcp-token", "revoke", key)
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("show", id=rid)
    assert _sealed(tmp_path, mine) == own_doc and _sealed(tmp_path, private) == other_doc
    record_property("plan_id", mine)
    record_property("receipt_id", rid)
    record_property("graph_sha256", shown["detail"]["graph"]["graph_sha256"])


@native_client
@pytest.mark.parametrize("gateway", [(_RECEIPTS, False)], indirect=True)
def test_codex_receipt_owner_or_requester_takes_precedence_over_executor(gateway, tmp_path):
    config, owner, cli, key = gateway
    store = ReceiptStore(tmp_path / "data")
    local = root_fingerprint(tmp_path)
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("reviewer", "admin", password="Admin-Test-12345")

    def delegated(field, actor, executor):
        identity = actor if field == "owner" else {"account": actor, "root_id": local}
        return store.write(command="run.run", plan_id=field + "-" + actor,
                           executor={"root_id": "root:executor", "account": executor},
                           extra={field: identity, "detail": {"name": "申请人 " + actor}})

    mine = [delegated(field, "alice", "worker") for field in ("owner", "requester")]
    others = [delegated(field, "worker", "alice") for field in ("owner", "requester")]
    with _alice(owner) as web, _codex(config, tmp_path / "申请人", family="receipt") as (tools, call):
        assert set(tools) == _TOOLS
        for document in mine:
            assert _visible(call, document)["executor"]["account"] == "worker"
        for document in others:
            _hidden(call, document, web)
        rows = _listed(call, web)["receipts"]
        assert {row["plan_id"] for row in rows if row["plan_id"]} == {doc["plan_id"] for doc in mine}
    cli("mcp-token", "revoke", key)
    admin, admin_key = _select(cli, owner, "receipt.show", account="reviewer")
    with _codex(admin, tmp_path / "复核", family="receipt") as (tools, call):
        assert set(tools) == {"receipt__show"}
        _result_error(call("ls"), "scope_denied")
        for doc in mine + others:
            assert _payload(call("show", id=doc["receipt_id"])) == cli("receipt", "show", doc["plan_id"])
        cli("mcp-token", "revoke", admin_key)
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("show", id=mine[0]["receipt_id"])


@native_client
@pytest.mark.parametrize("gateway", [(_RECEIPTS, False)], indirect=True)
def test_codex_recreated_account_sees_fresh_mail_and_no_inherited_receipts(gateway, tmp_path):
    config, owner, cli, _ = gateway
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    _login(cli, "alice")
    old_plan = _graph_plan(cli, tmp_path, "alice")
    _login(cli, "owner")
    assert cli("host", "run", "--once")["executed"] == 1
    old = _sealed(tmp_path, old_plan)
    with _codex(config, tmp_path / "原账号", family="receipt") as (_, call):
        assert _visible(call, old)["detail"]["graph"]["name"] == "旧图 alice"
        accounts.delete("alice")
        accounts.create("alice", "agent", password=_PASSWORDS["alice"])
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("show", id=old["receipt_id"])
    _login(cli, "alice")
    new_plan = _put(cli, tmp_path, "fresh", "env", "env-status")
    _login(cli, "owner")
    assert cli("host", "run", "--once")["executed"] == 1
    new = _sealed(tmp_path, new_plan)
    fresh, fresh_key = _select(cli, owner, _RECEIPTS + ",mailbox.ls")
    with _alice(owner) as web, _codex(fresh, tmp_path / "新账号", family="receipt") as (tools, call):
        assert set(tools) == _TOOLS | {"mailbox__ls"}
        assert _visible(call, new)["detail"]["kind"] == "status"
        _hidden(call, old, web)
        rows = _listed(call, web)["receipts"]
        assert [row["plan_id"] for row in rows if row["plan_id"]] == [new_plan]
    with _codex(fresh, tmp_path / "新邮箱", family="mailbox") as (_, call):
        assert [p["plan_id"] for p in _payload(call("ls", state="done"))["plans"]] == [new_plan]
    assert cli("receipt", "show", old_plan)["receipt_id"] == old["receipt_id"]
    cli("mcp-token", "revoke", fresh_key)


@native_client
@pytest.mark.parametrize("gateway", [(_RECEIPTS, False)], indirect=True)
def test_codex_wait_rechecks_revocation_while_other_requests_continue(gateway, tmp_path):
    config, owner, cli, key = gateway
    _login(cli, "alice")
    mine = _graph_plan(cli, tmp_path, "alice")
    _login(cli, "owner")
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")

    def waiting():
        sessions = json.loads(accounts.sessions_path.read_text(encoding="utf-8"))["sessions"]
        return any(s["sub"] == "alice" and s["channel"] == "mcp" for s in sessions.values())

    with _codex(config, tmp_path / "等待撤权", family="receipt") as (_, call), ThreadPoolExecutor(1) as pool:
        assert not waiting()
        pending = pool.submit(call, "wait", plan_id=mine, timeout=10)
        deadline = time.monotonic() + 5
        while not waiting():
            assert time.monotonic() < deadline and not pending.done()
            time.sleep(.02)
        try:
            owner.get("/api/receipts", timeout=2).raise_for_status()
            assert not pending.done()
        finally:
            cli("mcp-token", "revoke", key)
            assert cli("host", "run", "--once")["executed"] == 1
        reply = pending.result(timeout=6)
        _result_error(reply, "unauthorized")
        assert _sealed(tmp_path, mine)["sha256"] not in json.dumps(reply)
        assert not waiting()
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("show", id=mine)


@native_client
@pytest.mark.parametrize("gateway", [(_RECEIPTS, False)], indirect=True)
def test_codex_can_read_failure_without_turning_query_into_a_failure(gateway, tmp_path):
    config, owner, cli, _ = gateway
    _login(cli, "alice")
    plan = _put(cli, tmp_path, "missing", "graph", "graph-show", graph_id="missing")
    _login(cli, "owner")
    assert cli("host", "run", "--once")["executed"] == 1
    failed = cli("receipt", "show", plan)
    assert failed["state"] == "failed" and failed["detail"]["code"] == "graph_not_found"
    with _alice(owner) as web, _codex(config, tmp_path / "失败记录", family="receipt") as (_, call):
        assert _visible(call, failed) == failed
        for verb, args in [("show", {"id": plan}), ("wait", {"plan_id": plan, "timeout": 0})]:
            response = _execute(web, "receipt." + verb, **args)
            assert response["ok"] and response["result"] == failed

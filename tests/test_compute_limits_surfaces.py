"""Local owner allocations and read-only usage across CLI, HTTP and MCP."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session

from operon import analysis, mcp_server, root_cli
from operon.accounts import Accounts, AccountsError
from operon.analysis_delegation import Inbox, Outbox
from operon.root_state import root_fingerprint
from src.web.v0 import create_app
from runtime_assets import install


SET = "account.set-compute-limits"
READ = "account.compute-usage"
LIMITS = dict(max_plan_bytes=4194304, max_runs=10, max_running=2, step_budget=30)
EMPTY = dict(stored_plan_bytes=0, accepted_runs=0, queued=0, running=0, reserved_steps=0,
             recorded_steps=0, interrupted_steps=0)
UNAVAILABLE = dict(cost=None, analysis_submission=False)


def purpose(limits=LIMITS, name="worker"):
    return ":".join([SET, name, *(str(limits[key]) for key in LIMITS)])


class LocalUser:
    def __init__(self, client, root, accounts, name, role):
        self.client, self.root, self.accounts, self.name = client, root, accounts, name
        self.password = f"{name}-Test-12345"
        accounts.create(name, role, password=self.password)
        self.token = client.post("/api/auth/login", json={"account": name, "password": self.password}).json()["token"]
        self.key = accounts.issue_mcp_key(name)["key"]
        self.headers = {"Authorization": "Bearer " + self.token}

    def ticket(self, purpose, *, target="local", error=None):
        reply = self.client.post("/api/elevated", headers=self.headers,
                                 json=dict(purpose=purpose, password=self.password, target=target))
        assert self.password not in reply.text
        if error:
            assert reply.json()["error"]["code"] == error
            return
        assert reply.json()["purpose"] == purpose
        return reply.json()["ticket"]

    def grant(self, name="worker", enabled=True):
        cmd = "account." + ("grant" if enabled else "revoke") + "-compute"
        assert self.http(cmd, name=name, ticket=self.ticket(cmd + ":" + name)) == {
            "username": name, "compute_granted": enabled}

    def http(self, command, *, ticket=None, error=None, **args):
        response = self.client.post("/api/execute", headers=self.headers, json={
            "command": command, "args": args, "ticket": ticket,
        })
        assert not ticket or ticket not in response.text
        body = response.json()
        if error:
            assert body["error"]["code"] == error, body
            return
        assert body["ok"] and body["exit_code"] == 0, body
        if command in (READ, "account.list"):
            assert body["receipt_id"] is None
        else:
            assert body["receipt_id"].startswith("rcp1_")
        return body["result"]

    def cli(self, command, *, ticket=None, error=None, **args):
        argv = ["--root", str(self.root), "--json", "--token", self.token, *command.split(".")]
        if "name" in args:
            argv.append(args.pop("name"))
        for k, v in args.items():
            argv.extend(["--" + k.replace("_", "-"), str(v)])
        if ticket:
            argv.extend(["--ticket", ticket])
        if command == "elevated.issue":
            argv.append("--password-stdin")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = root_cli.main(argv, stdin=io.StringIO(self.password + "\n"))
        assert not ticket or ticket not in out.getvalue() + err.getvalue()
        if error:
            assert code and json.loads(err.getvalue())["error"]["code"] == error, err.getvalue()
            return
        assert code == 0, err.getvalue()
        return json.loads(out.getvalue())

    def mcp(self, command, *, error=None, **args):
        async def call():
            server = mcp_server.build_server(self.root, self.key)
            async with create_connected_server_and_client_session(server) as session:
                return await session.call_tool(mcp_server.tool_name(command), args)

        reply = asyncio.run(call())
        assert reply.isError is (error is not None), reply.content
        text = reply.content[0].text
        assert "ticket" not in args or args["ticket"] not in text
        body = json.loads(text)
        if error:
            assert body["error"]["code"] == error, body
            return
        return body


@pytest.fixture
def users(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    with TestClient(create_app(tmp_path)) as client:
        yield tuple(LocalUser(client, tmp_path, accounts, name, role)
                    for name, role in (("owner", "owner"), ("worker", "agent"), ("admin", "admin")))


def _files(root):
    paths = ("root_id", "accounts/compute-grants", "accounts/compute-limits", "incoming", "receipts")
    data = root / "data"
    return {str(p.relative_to(data)): p.read_bytes() if p.is_file() else None
            for rel in paths for p in [data / rel, *(data / rel).rglob("*")] if p.exists()}


def _read_all(user, **expected):
    before = _files(user.root)
    for read in user.http, user.mcp, user.cli:
        assert read(READ) == dict(username=user.name, **expected, **UNAVAILABLE)
    assert _files(user.root) == before


def test_owner_approves_exact_allocation_other_clients_read_without_mutation(users):
    owner, worker, admin = users
    _read_all(worker, compute_granted=False, usage=None, limits=None, exceeded=None)
    owner.ticket(purpose(), error="permission_denied")
    owner.grant()
    _read_all(worker, compute_granted=True, usage=EMPTY, limits=None, exceeded=None)
    _read_all(owner, compute_granted=False, usage=None, limits=None, exceeded=None)
    for approve, apply in ((owner.ticket, owner.mcp), (owner.ticket, owner.cli),
                           (lambda value: owner.cli("elevated.issue", purpose=value)["token"], owner.http)):
        limits = dict(LIMITS, step_budget=2**53 - 1)
        ticket = approve(purpose(limits))
        assert apply(SET, name="worker", ticket=ticket, **limits) == dict(
            username="worker", limits=limits, **UNAVAILABLE)
        owner.http(SET, name="worker", ticket=ticket, error="ticket_consumed", **limits)
        _read_all(worker, compute_granted=True, usage=EMPTY, limits=limits, exceeded=[])
    for read in owner.mcp, owner.http, owner.cli:
        rows = {row["username"]: row for row in read("account.list")["accounts"]}
        assert rows["worker"]["compute_limits"] == limits
        assert rows["owner"]["compute_limits"] is rows["admin"]["compute_limits"] is None
        assert owner.accounts._grant_identity("worker") not in json.dumps(rows)
        assert owner.accounts.peer_generation("worker") not in json.dumps(rows)
    for user in worker, admin:
        row, = user.http("account.list")["accounts"]
        assert row["username"] == user.name and "compute_limits" not in row
    owner.grant(enabled=False)
    _read_all(worker, compute_granted=False, usage=None, limits=None, exceeded=None)
    owner.grant()
    _read_all(worker, compute_granted=True, usage=EMPTY, limits=None, exceeded=None)
    assert owner.accounts.verify_audit_chain()


def test_strict_approval_does_not_transfer_users_grants_or_values(users):
    owner, worker, admin = users
    owner.grant()
    owner.grant("admin")
    valid = purpose()
    owner.ticket(valid, target="other", error="permission_denied")
    for bad in (SET, SET + ":worker", valid + ":0", valid.replace(":30", ":030"),
                valid.replace(":30", ":-1"), valid.replace(":30", ":" + str(2**53))):
        owner.ticket(bad, error="purpose_invalid")
    for user in (worker, admin):
        user.ticket(valid, error="forbidden")
    args = dict(name="worker", **LIMITS)
    owner.cli(SET, **args, error="ticket_required")
    owner.http(SET, **args, error="ticket_required")
    unsigned = mcp_server.dispatch_tool(owner.root, owner.key, SET, args)
    assert unsigned["error"]["code"] == "ticket_required"
    invalid = mcp_server.dispatch_tool(owner.root, owner.key, SET, dict(args, ticket="error"))
    assert invalid["error"]["code"] == "ticket_unknown"
    assert SET + ":NAME:MAX_PLAN_BYTES:MAX_RUNS:MAX_RUNNING:STEP_BUDGET" in unsigned["error"]["message"]
    owner.mcp("elevated.issue", purpose=valid, password=owner.password, error="permission_denied")
    assert all(not item["purpose"].startswith(SET) for item in owner.accounts.list_elevated("owner"))
    ticket = owner.ticket(valid)
    for user in worker, admin:
        user.cli(SET, **args, ticket=ticket, error="forbidden")
        user.http(SET, **args, ticket=ticket, error="permission_denied")
        user.mcp(SET, **args, ticket=ticket, error="permission_denied")
    for key, value in dict(name="admin", **{k: v + 1 for k, v in LIMITS.items()}).items():
        owner.http(SET, **{**args, key: value}, ticket=ticket, error="ticket_binding_mismatch")
    owner.mcp(SET, **args, ticket=owner.accounts.issue_elevated("owner")["token"], error="ticket_binding_mismatch")
    owner.mcp(SET, **args, ticket=owner.ticket("account.grant-compute:worker"), error="ticket_binding_mismatch")
    assert worker.cli(READ)["limits"] is None
    owner.grant(enabled=False)
    owner.grant()
    owner.mcp(SET, **args, ticket=ticket, error="ticket_binding_mismatch")
    stale = owner.ticket(valid)
    owner.accounts.delete("worker")
    owner.accounts.create("worker")
    owner.ticket(valid, error="permission_denied")
    owner.grant()
    owner.cli(SET, **args, ticket=stale, error="ticket_binding_mismatch")
    assert all(row["compute_limits"] is None for row in owner.http("account.list")["accounts"])


def test_invalid_arguments_revoked_expired_and_scoped_keys(users):
    owner, worker, _ = users
    owner.grant()
    args = dict(name="worker", **LIMITS)
    for condition in ("revoked", "expired"):
        issued = owner.accounts.issue_elevated("owner", purpose())
        if condition == "revoked":
            owner.accounts.revoke_elevated(issued["token_id"])
        else:
            store = owner.accounts._load_elevated()
            store["tokens"][issued["token_id"]]["expires_at"] = "2000-01-01T00:00:00Z"
            owner.accounts._save_elevated(store)
        owner.cli(SET, **args, ticket=issued["token"], error="ticket_unknown" if condition == "revoked" else "ticket_expired")
    ticket = owner.ticket(purpose())
    for bad in [dict(args, max_runs=v) for v in (True, False, -1, "10", 10.0, None, 2**53)] + [
        LIMITS, dict(args, name=1), dict(args, name="--help"), dict(args, name=" worker"), dict(args, cost=0)
    ]:
        owner.http(SET, ticket=ticket, error="invalid_argument", **bad)
        reply = mcp_server.dispatch_tool(owner.root, owner.key, SET, dict(bad, ticket=ticket))
        assert reply["error"]["code"] == "invalid_arguments" and ticket not in json.dumps(reply)
    owner.cli(SET, ticket=ticket, error="invalid_argument", **dict(args, max_runs=-1))
    owner.http(READ, name="worker", error="invalid_argument")
    assert mcp_server.dispatch_tool(owner.root, owner.key, READ, {"name": "worker"})["error"]["code"] == "invalid_arguments"
    for scope in ("account.*", "account.set-*", READ, SET):
        key = owner.accounts.issue_mcp_key("owner", scope=scope)["key"]
        visible = {spec.command.id: spec.input_schema for spec in mcp_server.tool_definitions(
            account=owner.accounts.verify_mcp_key(key))}
        assert (SET in visible) == (scope == SET)
        if scope == SET:
            assert set(visible[SET]["required"]) == set(args) | {"ticket"}
            for field in LIMITS:
                prop = visible[SET]["properties"][field]
                assert prop["minimum"] == 0 and prop["maximum"] == 2**53 - 1
        result = mcp_server.dispatch_tool(owner.root, key, SET, dict(args, ticket=ticket))
        if scope != SET:
            assert result["error"]["code"] == "scope_denied" and ticket not in json.dumps(result)
        else:
            assert result["limits"] == LIMITS
    assert worker.mcp(READ)["limits"] == LIMITS


def test_legacy_grant_concurrent_consumption_and_revocation_before_commit(users):
    owner, worker, _ = users
    owner.grant()
    accounts, root_id = owner.accounts, root_fingerprint(owner.root)
    binding = accounts.compute_binding("worker", root_id)
    # An allocation created before grant serials were introduced remains usable.
    accounts._grant_path("worker").write_bytes(binding.encode("ascii"))
    owner.http(SET, name="worker", **LIMITS, ticket=owner.ticket(purpose()))
    assert worker.mcp(READ)["limits"] == LIMITS
    ticket = owner.ticket(purpose())
    ready = Barrier(6)

    def consume(_):
        ready.wait(timeout=10)
        try:
            return accounts.consume_elevated(ticket, purpose(), compute_owner="owner")
        except AccountsError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(consume, range(6)))
    assert results.count(binding) == 1 and results.count("elevated_used") == 5
    owner.grant(enabled=False)
    owner.grant()
    with pytest.raises(AccountsError) as denied:
        accounts.set_compute_limits("worker", root_id, actor="owner", binding=binding,
                                    approved_grant=binding, limits=LIMITS)
    assert denied.value.code == "account_changed"
    assert worker.mcp(READ)["limits"] is None


def test_unpublished_claims_stay_untouched_and_damaged_limits_do_not_hide_accounts(users):
    owner, worker, admin = users
    owner.grant()
    owner.grant("admin")
    owner.http(SET, name="worker", **LIMITS, ticket=owner.ticket(purpose()))
    owner.http(SET, name="admin", **LIMITS, ticket=owner.ticket(purpose(name="admin")))
    accounts = owner.accounts
    install(accounts.data_root)
    session = accounts.issue_remote_session("worker")["session_token"]
    peer = Inbox(accounts, root_fingerprint(owner.root), session)
    local = analysis.Workspace(owner.root / "source", {"username": "analyst", "created_at": "test"})
    out = Outbox(local)
    graph = analysis.discover()["example"]["graph"]
    saved = local.save(json.dumps(graph))
    capsule = local.build(saved["revision"], json.dumps({"csv": "group,value\nA,4\nA,8\n"}))["capsule_id"]
    pending = {}
    for action in ("succeeded", "execute", "cancel", "queued"):
        run = out.prepare(capsule, peer.target)
        req, plan = out.submission(run, peer.target)
        assert peer.submit(req, plan)["state"] == "queued"
        if action == "succeeded":
            assert peer.execute(req)["state"] == "succeeded"
        elif action in ("execute", "cancel"):
            pending[action] = run
    # Publish both claims after the final submission, which itself performs normal recovery.
    for action, run in pending.items():
        assert analysis._create(peer.directory / "jobs" / run / "claim.json", {"action": action})
    cache = peer.directory / "cache" / pending["execute"]
    executing, _ = out.submission(pending["execute"], peer.target)
    environment = cache / analysis._digest(executing)
    environment.mkdir(parents=True)
    (environment / "keep").write_text("pending")
    unrelated = cache / "unrelated"
    unrelated.write_bytes(b"preserve")
    steps = len(graph["nodes"])
    usage = dict(EMPTY, stored_plan_bytes=len(analysis._encode(plan)), accepted_runs=4, queued=1,
                 running=1, recorded_steps=steps, reserved_steps=2 * steps)
    _read_all(worker, compute_granted=True, usage=usage, limits=LIMITS, exceeded=[])
    _read_all(admin, compute_granted=True, usage=EMPTY, limits=LIMITS, exceeded=[])
    for delta in (0, 1):
        limits = dict(max_runs=4 - delta, max_plan_bytes=usage["stored_plan_bytes"] - delta,
                      max_running=1 - delta, step_budget=3 * steps - delta)
        owner.cli(SET, name="worker", **limits, ticket=owner.ticket(purpose(limits)))
        _read_all(worker, compute_granted=True, usage=usage, limits=limits, exceeded=list(LIMITS) if delta else [])
    assert (environment / "keep").read_text() == "pending"
    recovered = dict(usage, running=0, interrupted_steps=steps, reserved_steps=steps)
    assert peer.usage()["usage"] == recovered and not environment.exists()
    assert list(cache.iterdir()) == [unrelated] and unrelated.read_bytes() == b"preserve"
    _read_all(worker, compute_granted=True, usage=recovered, limits=limits,
              exceeded=["max_plan_bytes", "max_runs", "step_budget"])
    binding = peer.target["binding"]
    accounts._limits_path(binding).write_bytes(b"corrupt")
    before = _files(owner.root)
    for read in worker.mcp, worker.http, worker.cli:
        read(READ, error="usage_unavailable")
    assert _files(owner.root) == before
    with pytest.raises(AccountsError, match="cannot verify compute limits"):
        peer.execute(req)
    rows = {item["username"]: item for item in owner.mcp("account.list")["accounts"]}
    assert rows["worker"]["compute_limits"] is None and rows["worker"]["compute_limits_error"] == "state_corrupt"
    assert rows["admin"]["compute_limits"] == LIMITS and "compute_limits_error" not in rows["admin"]
    assert str(owner.root) not in json.dumps(rows) and binding not in json.dumps(rows)
    owner.grant(enabled=False)
    _read_all(worker, compute_granted=False, usage=None, limits=None, exceeded=None)

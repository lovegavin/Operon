"""Contracts for the catalog-driven MCP server (C1.9).

The tests walk the five gates in order: token, role, ticket, arguments, and the
CLI dispatch itself, plus the catalog-derived tool surface.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from pathlib import Path

import pytest

from operonsi import command_catalog, mcp_server
from operonsi.accounts import Accounts, AccountsError


EXCHANGE = {
    "analysis.export-capsule", "analysis.inspect-capsule", "analysis.import-capsule", "analysis.compare",
}
RETIRED = {"account.compute-usage", "account.grant-compute", "account.revoke-compute", "account.set-compute-limits"}


def _root(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap()
    key = accounts.issue_mcp_key("admin")["key"]
    return root, accounts, key


def _inbox(root: Path) -> list[Path]:
    path = root / "data" / "mailbox" / "inbox"
    return sorted(path.glob("*.json")) if path.is_dir() else []


def _spec(command_id: str) -> mcp_server.ToolSpec:
    return next(spec for spec in mcp_server.tool_definitions() if spec.command.id == command_id)


def _ticket(accounts: Accounts, purpose: str | None) -> str:
    issued = accounts.issue_elevated("admin", purpose)
    return issued["token"] if isinstance(issued, dict) else issued


def _capture_elevated_issue(monkeypatch):
    """Record successful Accounts.issue_elevated calls made by dispatch."""
    issued = []
    original = Accounts.issue_elevated

    def capture(self, username, purpose=None):
        result = original(self, username, purpose=purpose)
        issued.append(result)
        return result

    monkeypatch.setattr(Accounts, "issue_elevated", capture)
    return issued


def _synthetic_catalog(command_id, role):
    """Exercise secondary validation with a stub CLI and an isolated test catalog."""
    loaded = command_catalog.load_catalog()
    command = dataclasses.replace(loaded.by_id(command_id), roles=(role,))
    return dataclasses.replace(
        loaded,
        commands=tuple(
            command if item.id == command.id else item for item in loaded.commands
        ),
    )


def _non_admin_ticket_command():
    return _synthetic_catalog("account.unlock", "agent")


def _agent_context(tmp_path):
    root, accounts, _owner_key = _root(tmp_path)
    accounts.create("agent1", role="agent")
    key = accounts.issue_mcp_key("agent1")["key"]
    return root, accounts, key, _non_admin_ticket_command()


def _assert_no_ticket_prefix(value, ticket):
    """Assert no complete ticket or identifying leading fragment is present."""
    rendered = value if isinstance(value, str) else json.dumps(value)
    assert ticket not in rendered
    for length in range(4, len(ticket) + 1):
        assert ticket[:length] not in rendered, (
            "leaked ticket prefix of length %d" % length
        )


def _cli_ticket_gate(accounts, calls=None):
    """Emulate the root CLI's unchanged single-use gate for a synthetic tool."""
    from operonsi import root_cli

    def run(
        root_path, token, command, tail, *, stdin_text=None, ticket_secret=None
    ):
        if calls is not None:
            calls.append((command.id, list(tail)))
        if "--ticket" not in tail:
            return {"ok": True}
        ticket = tail[tail.index("--ticket") + 1]
        try:
            accounts.consume_elevated(ticket, command.id)
        except AccountsError as exc:
            code = root_cli._TICKET_ERROR_CODES.get(exc.code, exc.code)
            return {"error": {"code": code, "message": str(exc)}}
        return {"ok": True}

    return run


# -- tool surface -------------------------------------------------------------
def test_tool_surface_is_derived_from_the_catalog():
    catalog = command_catalog.load_catalog()
    specs = mcp_server.tool_definitions()
    expected = {command.id for command in catalog.commands if mcp_server.is_exposed(command)}
    assert {spec.command.id for spec in specs} == expected
    assert len(specs) == len(expected)
    assert len({spec.name for spec in specs}) == len(specs)
    for spec in specs:
        assert spec.name == mcp_server.tool_name(spec.command.id)
        if spec.command.ticket != "none":
            assert "ticket" in spec.input_schema["properties"]
            if spec.command.id != "root.update":
                assert "ticket" in spec.input_schema["required"]


def test_agent_surface_contains_every_catalog_command_and_management_tools():
    catalog = command_catalog.load_catalog()
    ids = {spec.command.id for spec in mcp_server.tool_definitions()}
    assert ids == {command.id for command in catalog.commands}
    for command_id in (
        "account.create",
        "account.delete",
        "root.update",
        "mcp-token.issue",
        "mcp-token.list",
        "mcp-token.revoke",
        "elevated.issue",
        "remote.add",
        "auth.login",
    ):
        assert command_id in ids


def test_role_filter_uses_shared_account_policy():
    from operonsi.authorization import role_allows

    catalog = command_catalog.load_catalog()
    scope = ",".join(command.id for command in catalog.commands)
    unavailable = {
        "account.create", "account.disable", "account.enable", "account.unlock",
        "root.audit", "root.backup", "root.gc", "root.mode", "root.restore", "root.shared-mount",
        "root.tls", "host.run", "host.serve", "host.service", "elevated.list", "elevated.revoke",
        "library-build.build",
    }
    management = {
        "account.reset", "account.delete", "account.recover", "root.update", "elevated.issue",
        "library-installer.install", "library-installer.uninstall", "library-installer.deploy-assets",
        "library-installer.fetch-assets", "asset.add", "asset.remove", "analysis.link", "analysis.stage-file",
        "analysis.asset-requests", "analysis.save-asset-request",
    }
    assert len(catalog.commands) == 114
    assert {c.id for c in catalog.commands if not c.roles} == unavailable
    assert {c.id for c in catalog.commands if c.roles == ("anonymous",)} == {"account.bootstrap", "auth.login"}
    for role, expected in (("owner", 95), ("admin", 94), ("agent", 79)):
        account = {"role": role, "status": "active", "scope": scope}
        specs = mcp_server.tool_definitions(account=account)
        ids = {spec.command.id for spec in specs}
        assert ids == {
            command.id for command in catalog.commands if role_allows(account, command.roles)
        }
        assert ids.isdisjoint(unavailable | {"account.bootstrap", "auth.login"})
        assert ids & management == (management if role != "agent" else set())
        assert ("root.uninstall" in ids) == (role == "owner")
        assert {"account.password", "account.list", "remote.login", "mcp-token.issue",
                "mcp-token.list", "mcp-token.revoke", "analysis.import-csv"} | EXCHANGE <= ids
        assert "analysis.group" not in ids
        assert "analysis.assets" in ids and ("analysis.link" in ids) == (role != "agent")
        assert {"analysis.verify-assets", "analysis.request-plan"} <= ids
        assert {"analysis.import-graph", "analysis.export-graph", "analysis.trace"} <= ids
        assert ("analysis.stage-file" in ids) == (role != "agent")
        assert "analysis.request-assets" in ids
        for name in ("analysis.asset-requests", "analysis.save-asset-request"):
            assert (name in ids) == (role != "agent")
        assert 'remote.logout' in ids
        assert len(specs) == len(ids) == expected
        full = mcp_server.tool_definitions(account=dict(account, scope="@all"))
        assert {spec.command.id for spec in full} == ids


def test_removed_compute_tools_are_unknown_to_all_roles(tmp_path, monkeypatch):
    root, accounts, _key = _root(tmp_path)
    accounts.create("worker")
    accounts.create("opsadmin", role="admin")
    actors = [accounts.issue_mcp_key(name, scope="@all")["key"] for name in ("admin", "opsadmin", "worker")]
    before = accounts.list_elevated()
    monkeypatch.setattr(mcp_server, "_run_cli", lambda *a, **k: pytest.fail("CLI must not run"))
    for key in actors:
        for command in RETIRED:
            result = mcp_server.dispatch_tool(root, key, command, {"name": "worker"})
            assert result["error"]["code"] == "tool_unknown"
    assert accounts.list_elevated() == before

def test_schema_marks_ticket_and_file_requirements():
    install = _spec("library-installer.install")
    required = set(install.input_schema["required"])
    assert {"file", "ticket"} <= required
    assert install.input_schema["properties"]["ticket"]["type"] == "string"

    run = _spec("analysis.run")
    assert "ticket" not in run.input_schema["properties"]
    assert "capsule" in run.input_schema["required"]


def test_build_server_lists_the_same_tools(tmp_path):
    from mcp.types import ListToolsRequest

    root, _accounts, key = _root(tmp_path)
    server = mcp_server.build_server(root, key)
    handler = server.request_handlers[ListToolsRequest]
    result = asyncio.run(handler(ListToolsRequest(method="tools/list")))
    tools = result.root.tools
    account = _accounts.verify_mcp_key(key)
    expected = mcp_server.tool_definitions(account=account)
    assert account["role"] == "owner"
    assert account["scope"] == "*"
    assert len(tools) == len(expected) == 91
    assert "analysis__draft" in {tool.name for tool in tools}
    assert {tool.name for tool in tools} == {spec.name for spec in expected}
    names = {tool.name for tool in tools}
    assert names.isdisjoint({mcp_server.tool_name(cmd) for cmd in EXCHANGE} | {"account__create"})
    assert {"account__delete", "account__reset"} <= names
    assert "mcp_token__issue" in {tool.name for tool in tools}


# -- token gate ---------------------------------------------------------------
def test_missing_token_is_unauthorized(tmp_path):
    root, _accounts, _key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, None, "root.status")
    assert result["error"]["code"] == "unauthorized"
    assert _inbox(root) == []


def test_invalid_token_is_unauthorized(tmp_path):
    root, _accounts, _key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, "mcp.deadbeef.not-a-secret", "root.status")
    assert result["error"]["code"] == "unauthorized"


def test_query_round_trip_through_the_cli(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "root.status")
    assert "error" not in result
    assert result["data_root"] == str(root / "data")
    assert result["mode"]


def test_version_tool_reaches_a_verbless_family(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "version.version")
    assert "error" not in result, result
    assert result.get("product") == "1.1.1"
    assert set(result) == {"product", "build", "data_schema"}
    assert isinstance(result["build"], int) and result["data_schema"] == "data/1"
    assert "protocols" not in result


def test_analysis_run_keeps_its_verb(tmp_path, monkeypatch):
    from operonsi import root_cli

    root, _accounts, key = _root(tmp_path)
    seen = []

    def fake_main(argv, *, stdin, stdout, stderr):
        seen.append(list(argv[5:]))
        print(json.dumps({"schema": "execute/1", "ok": True, "exit_code": 0, "result": {}}), file=stdout)
        return 0

    monkeypatch.setattr(root_cli, "main", fake_main)
    capsule_id = "cap1_" + "a" * 64
    result = mcp_server.dispatch_tool(root, key, "analysis.run", {"capsule": capsule_id})
    assert "error" not in result, result
    assert seen == [["analysis", "run", "--capsule=" + capsule_id]]


def test_serve_requires_a_token(tmp_path, capsys):
    assert mcp_server.serve([]) == 2
    assert "mcp_token_required" in capsys.readouterr().err


# -- role gate ----------------------------------------------------------------
@pytest.mark.parametrize("role", ["agent", "user"])
def test_role_without_capability_is_denied(tmp_path, role):
    root, accounts, _key = _root(tmp_path)
    accounts.create("user1", role=role)
    user_key = accounts.issue_mcp_key("user1")["key"]
    assert accounts.verify_mcp_key(user_key)["role"] == "user"
    plan = tmp_path / "plan.json"
    plan.write_text("{}", encoding="utf-8")
    result = mcp_server.dispatch_tool(
        root, user_key, "library-installer.install", {"file": str(plan)}
    )
    assert result["error"]["code"] == "permission_denied"


# -- ticket gate --------------------------------------------------------------
def test_ticket_required_before_any_side_effect(tmp_path, monkeypatch):
    from operonsi.authorization import role_allows

    root, accounts, key, catalog = _agent_context(tmp_path)
    account = accounts.verify_mcp_key(key)
    command = catalog.by_id("account.unlock")
    assert command.ticket == "command"
    assert role_allows(account, command.roles) is True
    issued = _capture_elevated_issue(monkeypatch)
    monkeypatch.setattr(
        mcp_server, "_run_cli", lambda *a, **k: pytest.fail("CLI must not run")
    )
    result = mcp_server.dispatch_tool(
        root, key, "account.unlock", {"name": "agent1"}, catalog=catalog
    )
    assert result["error"]["code"] == "ticket_required"
    assert _inbox(root) == []
    assert issued == []
    assert accounts.list_elevated() == []


def test_human_ticket_for_non_admin_is_still_consumed_once(tmp_path, monkeypatch):
    root, accounts, key, catalog = _agent_context(tmp_path)
    ticket = accounts.issue_elevated("agent1", "account.unlock")["token"]
    monkeypatch.setattr(mcp_server, "_run_cli", _cli_ticket_gate(accounts))
    first = mcp_server.dispatch_tool(
        root, key, "account.unlock", {"name": "agent1", "ticket": ticket}, catalog=catalog
    )
    assert first["ok"] is True, first
    second = mcp_server.dispatch_tool(
        root, key, "account.unlock", {"name": "agent1", "ticket": ticket}, catalog=catalog
    )
    assert second["error"]["code"] == "ticket_consumed"


def test_human_ticket_bound_to_another_command_is_refused(tmp_path, monkeypatch):
    root, accounts, key, catalog = _agent_context(tmp_path)
    ticket = accounts.issue_elevated("agent1", "analysis.run")["token"]
    monkeypatch.setattr(mcp_server, "_run_cli", _cli_ticket_gate(accounts))
    result = mcp_server.dispatch_tool(
        root, key, "account.unlock", {"name": "agent1", "ticket": ticket}, catalog=catalog
    )
    assert result["error"]["code"] == "ticket_binding_mismatch"


@pytest.mark.parametrize(
    ("username", "role"),
    [("admin", "owner"), ("opsadmin", "admin")],
    ids=["owner", "admin"],
)
def test_active_admin_session_auto_issues_ticket_for_command_write(
    tmp_path, monkeypatch, capsys, username, role
):
    root, accounts, owner_key = _root(tmp_path)
    accounts.create("target1", role="agent")
    if role == "admin":
        accounts.create(username, role="admin")
    key = owner_key if role == "owner" else accounts.issue_mcp_key(username)["key"]
    issued = _capture_elevated_issue(monkeypatch)
    seen = []
    original_run = mcp_server._run_cli

    def capture_run(
        root_path, token, command, tail, *, stdin_text=None, ticket_secret=None
    ):
        seen.append((command.id, list(tail)))
        return original_run(
            root_path,
            token,
            command,
            tail,
            stdin_text=stdin_text,
            ticket_secret=ticket_secret,
        )

    monkeypatch.setattr(mcp_server, "_run_cli", capture_run)
    result = mcp_server.dispatch_tool(
        root, key, "account.delete", {"name": "target1"}
    )
    assert "error" not in result, result
    assert result == {"action": "deleted", "account": {"username": "target1"}}
    assert "target1" not in {row["username"] for row in accounts.list()}
    assert len(issued) == 1
    ticket = issued[0]
    assert ticket["purpose"] == "account.delete"
    assert len(seen) == 1
    command_id, tail = seen[0]
    assert command_id == "account.delete"
    assert tail[:-2] == ["target1"]
    assert tail[-2:] == ["--ticket", ticket["token"]]
    rows = [
        json.loads(line)
        for line in accounts.audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    calls = [row for row in rows if row.get("event") == "mcp-call"]
    assert len(calls) == 1
    details = calls[0]["details"]
    assert calls[0]["account"] == username
    assert details["command"] == "account.delete"
    assert details["role"] == role
    assert details["ticket"] is True
    assert details["authorization"] == "mcp_admin_session"
    assert details["ticket_id"] == ticket["token_id"]
    assert details["result"] == "ok"
    assert ticket["token"] not in json.dumps(result)
    captured = capsys.readouterr()
    assert ticket["token"] not in captured.out + captured.err
    audit_text = accounts.audit_path.read_text(encoding="utf-8")
    assert ticket["token"] not in audit_text
    for path in root.rglob("*"):
        if path.is_file():
            assert ticket["token"].encode("utf-8") not in path.read_bytes(), path
    with pytest.raises(AccountsError) as raised:
        accounts.consume_elevated(ticket["token"], "account.delete")
    assert raised.value.code == "elevated_used"
    assert accounts.verify_audit_chain() is True


def test_admin_auto_ticket_is_one_shot_and_independent_per_call(tmp_path, monkeypatch):
    root, accounts, _owner_key = _root(tmp_path)
    accounts.create("opsadmin", role="admin")
    accounts.create("target1", role="agent")
    key = accounts.issue_mcp_key("opsadmin")["key"]
    issued = _capture_elevated_issue(monkeypatch)
    calls = []
    monkeypatch.setattr(mcp_server, "_run_cli", _cli_ticket_gate(accounts, calls))
    first = mcp_server.dispatch_tool(root, key, "account.delete", {"name": "target1"})
    second = mcp_server.dispatch_tool(root, key, "account.delete", {"name": "target1"})
    assert "error" not in first, first
    assert "error" not in second, second
    assert len(issued) == 2
    tokens = [item["token"] for item in issued]
    assert tokens[0] != tokens[1]
    assert [tail[-1] for _command_id, tail in calls] == tokens
    for ticket in issued:
        assert ticket["purpose"] == "account.delete"
        with pytest.raises(AccountsError) as raised:
            accounts.consume_elevated(ticket["token"], "account.delete")
        assert raised.value.code == "elevated_used"


def test_admin_session_ignores_client_tickets_and_valid_one_stays_usable(
    tmp_path, monkeypatch
):
    root, accounts, _owner_key = _root(tmp_path)
    accounts.create("opsadmin", role="admin")
    accounts.create("target1", role="agent")
    key = accounts.issue_mcp_key("opsadmin")["key"]
    human = accounts.issue_elevated("opsadmin", "account.delete")
    issued = _capture_elevated_issue(monkeypatch)
    calls = []
    monkeypatch.setattr(mcp_server, "_run_cli", _cli_ticket_gate(accounts, calls))
    supplied = ["client-supplied-arbitrary-token", human["token"]]
    for value in supplied:
        result = mcp_server.dispatch_tool(
            root,
            key,
            "account.delete",
            {"name": "target1", "ticket": value},
        )
        assert "error" not in result, result
    assert len(issued) == 2
    auto_tokens = [item["token"] for item in issued]
    assert len(set(auto_tokens)) == 2
    actual_tokens = [tail[-1] for _command_id, tail in calls]
    assert actual_tokens == auto_tokens
    for value, actual in zip(supplied, actual_tokens):
        assert value != actual
    assert human["token"] not in actual_tokens
    consumed = accounts.consume_elevated(human["token"], "account.delete")
    assert consumed["purpose"] == "account.delete"


@pytest.mark.parametrize(
    "channel", ["stdout", "stderr_raw_fallback", "stderr_json_overflow"]
)
def test_admin_auto_ticket_is_redacted_before_cli_output_is_clipped(
    tmp_path, monkeypatch, channel
):
    """A ticket straddling the clip boundary must not survive as a prefix."""
    from operonsi import root_cli

    root, accounts, key = _root(tmp_path)
    issued = _capture_elevated_issue(monkeypatch)
    boundary = mcp_server.MAX_RESULT_BYTES - 8

    def echo_ticket_across_clip_boundary(argv, *, stdin, stdout, stderr):
        ticket = argv[argv.index("--ticket") + 1]
        text = "x" * boundary + ticket + "tail"
        if channel == "stdout":
            print(text, end="", file=stdout)
        elif channel == "stderr_raw_fallback":
            print(text, end="", file=stderr)
        else:
            print(json.dumps({"ok": True}), file=stdout)
            print(text, end="", file=stderr)
        return 0

    monkeypatch.setattr(root_cli, "main", echo_ticket_across_clip_boundary)
    result = mcp_server.dispatch_tool(
        root, key, "account.delete", {"name": "target1"}
    )
    assert "error" not in result, result
    assert len(issued) == 1
    ticket = issued[0]["token"]
    _assert_no_ticket_prefix(result, ticket)
    field = result["stdout"] if channel == "stdout" else result["stderr"]
    assert field.endswith("\n...[truncated]")
    assert len(field) <= mcp_server.MAX_RESULT_BYTES + len("\n...[truncated]")
    if channel == "stderr_json_overflow":
        assert result["ok"] is True
    else:
        assert result["ok"] is False
    assert ticket not in json.dumps(result)
    assert ticket[:4] not in json.dumps(result)


def test_admin_auto_ticket_is_redacted_from_cli_exception_text(tmp_path, monkeypatch):
    from operonsi import root_cli

    root, accounts, key = _root(tmp_path)
    issued = _capture_elevated_issue(monkeypatch)

    def raise_with_ticket(argv, *, stdin, stdout, stderr):
        ticket = argv[argv.index("--ticket") + 1]
        raise RuntimeError("downstream failed with " + ticket)

    monkeypatch.setattr(root_cli, "main", raise_with_ticket)
    result = mcp_server.dispatch_tool(
        root, key, "account.delete", {"name": "target1"}
    )
    assert result["error"]["code"] == "internal_error"
    assert "[redacted]" in result["error"]["message"]
    assert len(issued) == 1
    _assert_no_ticket_prefix(result, issued[0]["token"])


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("revoked", "unauthorized"),
        ("expired", "unauthorized"),
        ("scoped", "scope_denied"),
        ("role", "permission_denied"),
        ("unknown_argument", "invalid_arguments"),
        ("missing_argument", "invalid_arguments"),
        ("wrong_argument_type", "invalid_arguments"),
    ],
)
def test_rejected_admin_requests_never_issue_ticket(
    tmp_path, monkeypatch, case, expected
):
    root, accounts, owner_key = _root(tmp_path)
    accounts.create("opsadmin", role="admin")
    accounts.create("target1", role="agent")
    payload = {"name": "target1"}
    if case in ("revoked", "expired", "scoped"):
        record = accounts.issue_mcp_key(
            "opsadmin", scope="root.status" if case == "scoped" else "*"
        )
        key = record["key"]
        if case == "revoked":
            accounts.revoke_mcp_key(record["key_id"])
        elif case == "expired":
            store = json.loads(accounts.mcp_keys_path.read_text(encoding="utf-8"))
            store["keys"][record["key_id"]]["expires_at"] = "2000-01-01T00:00:00+00:00"
            accounts.mcp_keys_path.write_text(json.dumps(store), encoding="utf-8")
    elif case == "role":
        accounts.create("worker1", role="agent")
        key = accounts.issue_mcp_key("worker1")["key"]
    else:
        key = owner_key
        if case == "unknown_argument":
            payload["bogus"] = True
        elif case == "missing_argument":
            payload = {}
        elif case == "wrong_argument_type":
            payload = {"name": 42}
    issued = _capture_elevated_issue(monkeypatch)
    monkeypatch.setattr(
        mcp_server, "_run_cli", lambda *a, **k: pytest.fail("CLI must not run")
    )
    result = mcp_server.dispatch_tool(root, key, "account.delete", payload)
    assert result["error"]["code"] == expected
    assert issued == []
    assert accounts.list_elevated() == []
    assert "mcp_admin_session" not in accounts.audit_path.read_text(encoding="utf-8")


# -- argument gate ------------------------------------------------------------
def test_unknown_argument_is_rejected(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "analysis.run", {"bogus": 1})
    assert result["error"]["code"] == "invalid_arguments"


def test_missing_required_argument_is_rejected(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "analysis.run", {})
    assert result["error"]["code"] == "invalid_arguments"


def test_unknown_tool_is_refused(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "operonsi.noop")
    assert result["error"]["code"] == "tool_unknown"


# -- module view --------------------------------------------------------------
def test_module_filter_limits_the_tool_list():
    specs = mcp_server.tool_definitions(module="graph")
    assert specs
    assert all(spec.command.id.startswith("graph.") for spec in specs)


def test_unknown_module_is_refused():
    with pytest.raises(mcp_server.ToolError) as raised:
        mcp_server.tool_definitions(module="nope")
    assert raised.value.code == "module_unknown"


def test_schema_only_requires_ticket_for_mutating_root_update():
    update = _spec("root.update")
    assert "ticket" in update.input_schema["properties"]
    assert "ticket" not in update.input_schema.get("required", [])


def test_active_admin_schema_makes_only_eligible_command_tickets_optional():
    for role in ("owner", "admin"):
        account = {"username": "schema-" + role, "role": role, "status": "active"}
        specs = {spec.command.id: spec for spec in mcp_server.tool_definitions(account=account)}
        eligible = [
            spec
            for spec in specs.values()
            if spec.command.ticket == "command"
            and not mcp_server._is_read_only_root_update(spec.command)
        ]
        assert RETIRED.isdisjoint(specs)
        assert {"account.reset", "account.delete", "library-installer.deploy-assets"} <= {
            spec.command.id for spec in eligible
        }
        for spec in eligible:
            human = spec.command.id == "library-installer.deploy-assets"
            assert ("ticket" in spec.input_schema.get("required", [])) == human, spec.command.id
            assert "ticket" in spec.input_schema["properties"]
        assert "ticket" not in specs["root.update"].input_schema.get("required", [])
        assert not specs["root.update"].input_schema.get("allOf")
        assert "ticket" in specs["mailbox.put"].input_schema["required"]
    assert "ticket" in _spec("account.unlock").input_schema["required"]
    update = _spec("root.update")
    assert "ticket" not in update.input_schema.get("required", [])
    assert update.input_schema.get("allOf")


def test_non_admin_schema_for_command_ticket_is_not_relaxed():
    from operonsi.authorization import role_allows

    catalog = _non_admin_ticket_command()
    agent = {"username": "agent1", "role": "agent", "status": "active"}
    assert role_allows(agent, catalog.by_id("account.unlock").roles) is True
    specs = {
        spec.command.id: spec
        for spec in mcp_server.tool_definitions(catalog=catalog, account=agent)
    }
    assert "ticket" in specs["account.unlock"].input_schema["required"]
    assert "ticket" in mcp_server.input_schema(catalog.by_id("account.unlock"), account=agent)["required"]
    assert "ticket" in mcp_server.input_schema(catalog.by_id("account.unlock"))["required"]


@pytest.mark.parametrize(
    "account",
    [
        None,
        {"username": "schema-owner", "role": "owner", "status": "active"},
        {"username": "schema-admin", "role": "admin", "status": "active"},
        {"username": "schema-agent", "role": "agent", "status": "active"},
    ],
    ids=["default", "owner", "admin", "agent"],
)
def test_mailbox_put_plan_ticket_schema_is_always_required(account):
    if account is None:
        spec = _spec("mailbox.put")
    else:
        specs = {item.command.id: item for item in mcp_server.tool_definitions(account=account)}
        spec = specs["mailbox.put"]
    assert spec.command.ticket == "plan"
    assert "ticket" in spec.input_schema["required"]


@pytest.mark.parametrize(
    "role", ["owner", "admin"], ids=["owner", "admin"]
)
def test_admin_mailbox_put_plan_ticket_behavior_unchanged(tmp_path, monkeypatch, role):
    root, accounts, owner_key = _root(tmp_path)
    if role == "owner":
        key = owner_key
    else:
        accounts.create("opsadmin", role="admin")
        key = accounts.issue_mcp_key("opsadmin")["key"]
    issued = _capture_elevated_issue(monkeypatch)
    monkeypatch.setattr(
        mcp_server, "_run_cli", lambda *a, **k: pytest.fail("CLI must not run")
    )
    result = mcp_server.dispatch_tool(
        root, key, "mailbox.put", {"module": "m", "version": "1.0.0", "kind": "operator"}
    )
    assert result["error"]["code"] == "ticket_required"
    assert issued == []
    assert accounts.list_elevated() == []


def test_payload_failure_is_transported_as_mcp_error():
    assert mcp_server.payload_is_error({"error": {"code": "invalid_arguments"}}) is True
    assert mcp_server.payload_is_error({"ok": False, "exit_code": 2}) is True
    assert mcp_server.payload_is_error({"receipt": {"status": "failed"}}) is True
    assert mcp_server.payload_is_error({"ok": True, "exit_code": 0, "error": None}) is False
    assert mcp_server.payload_is_error({"result": {"ok": True}}) is False


def test_read_only_root_update_dispatch_omits_ticket(tmp_path, monkeypatch):
    root, accounts, key = _root(tmp_path)
    issued = _capture_elevated_issue(monkeypatch)
    seen = []

    def fake_run(root_path, token, command, tail, *, stdin_text=None):
        seen.append(list(tail))
        return {"ok": True, "status": "idle"}

    monkeypatch.setattr(mcp_server, "_run_cli", fake_run)
    result = mcp_server.dispatch_tool(root, key, "root.update", {"check": True})
    assert result["ok"] is True
    assert seen[-1] == ["--check"]
    assert issued == []
    assert accounts.list_elevated() == []
    result = mcp_server.dispatch_tool(
        root, key, "root.update", {"check": True, "ticket": "ignored-client-ticket"}
    )
    assert result["ok"] is True
    assert seen[-1] == ["--check"]
    assert issued == []
    assert accounts.list_elevated() == []
    # A real, valid ticket presented to the read-only branch must also remain
    # untouched (and unforwarded) by the admin session's schema/dispatch rule.
    keep = accounts.issue_elevated("admin", "root.update")
    issued.clear()  # ignore our own direct setup call; dispatch must add none.
    result = mcp_server.dispatch_tool(
        root, key, "root.update", {"check": True, "ticket": keep["token"]}
    )
    assert result["ok"] is True
    assert seen[-1] == ["--check"]
    assert issued == []
    assert accounts.consume_elevated(keep["token"], "root.update")["purpose"] == "root.update"
    with pytest.raises(AccountsError) as consumed_twice:
        accounts.consume_elevated(keep["token"], "root.update")
    assert consumed_twice.value.code == "elevated_used"
    result = mcp_server.dispatch_tool(
        root, key, "root.update", {"status": True, "ticket": "bad"}
    )
    assert result["error"]["code"] == "invalid_arguments"
    assert len(seen) == 3
    assert issued == []


def test_root_update_apply_and_rollback_issue_ticket_for_admin_session(tmp_path, monkeypatch):
    root, accounts, key = _root(tmp_path)
    account = accounts.verify_mcp_key(key)
    issued = _capture_elevated_issue(monkeypatch)
    seen = []

    def fake_run(
        root_path, token, command, tail, *, stdin_text=None, ticket_secret=None
    ):
        seen.append((command.id, list(tail)))
        return {"ok": True}

    monkeypatch.setattr(mcp_server, "_run_cli", fake_run)
    result = mcp_server.dispatch_tool(root, key, "root.update", {"apply": True})
    assert "error" not in result, result
    assert len(issued) == 1
    assert issued[0]["purpose"] == "root.update"
    assert seen[0] == ("root.update", ["--apply", "--ticket", issued[0]["token"]])

    loaded = command_catalog.load_catalog()
    update = loaded.by_id("root.update")
    assert mcp_server._is_read_only_root_update(update, {"check": True}) is True
    assert mcp_server._is_read_only_root_update(update, {"rollback": True}) is False
    assert mcp_server._admin_ticket_command(update, account, {"rollback": True}) is True
    assert [arg.flag for arg in update.args if arg.name == "rollback"] == ["--rollback"]
    result = mcp_server.dispatch_tool(root, key, "root.update", {"rollback": True})
    assert "error" not in result, result
    assert len(issued) == 2
    assert issued[1]["purpose"] == "root.update"
    assert seen[1] == ("root.update", ["--rollback", "--ticket", issued[1]["token"]])


def test_credential_schemas_are_write_only_and_replace_cli_prompts():
    login = _spec("auth.login").input_schema
    assert login["required"] == ["password", "user"]
    assert login["properties"]["password"]["writeOnly"] is True
    assert "password_stdin" not in login["properties"]

    account = _spec("account.password").input_schema
    assert account["required"] == ["new_password", "old_password"]
    assert account["properties"]["old_password"]["writeOnly"] is True
    assert account["properties"]["new_password"]["writeOnly"] is True
    assert "old" not in account["properties"]
    assert "new" not in account["properties"]
    assert "user" in account["properties"]
    assert "user" not in account["required"]

    issue = _spec("elevated.issue").input_schema
    assert issue["required"] == ["password"]
    assert issue["properties"]["password"]["writeOnly"] is True
    assert "password_stdin" not in issue["properties"]
    assert "purpose" in issue["properties"]

    remote = _spec("remote.login").input_schema
    assert remote["required"] == ["name", "password"]
    assert remote["properties"]["password"]["writeOnly"] is True
    assert "username" in remote["properties"]


def test_password_secrets_are_sent_on_stdin_only(tmp_path, monkeypatch):
    root, _accounts, key = _root(tmp_path)
    calls = []

    def fake_run(root_path, token, command, tail, *, stdin_text=None):
        calls.append((command.id, list(tail), stdin_text))
        return {"ok": True, "exit_code": 0, "result": {"ok": True}}

    monkeypatch.setattr(mcp_server, "_run_cli", fake_run)
    old = "SyntheticOld!42"
    new = "SyntheticNew!84"
    args = {"user": "audit-user", "password": new}
    denied = mcp_server.dispatch_tool(root, key, "auth.login", args)
    assert denied["error"]["code"] == "permission_denied"
    assert new not in json.dumps(denied)
    assert calls == []
    anonymous = _spec("auth.login").command
    assert mcp_server._credential_stdin(anonymous, args) == new + "\n"
    assert mcp_server._build_arguments(anonymous, {"user": args["user"]}) == [
        "--user", "audit-user", "--password-stdin",
    ]
    with pytest.raises(mcp_server.ToolError) as raised:
        mcp_server._credential_stdin(anonymous, dict(args, password="bad\nvalue"))
    assert raised.value.code == "invalid_arguments"
    assert "bad" not in str(raised.value)

    login = mcp_server.dispatch_tool(
        root, key, "remote.login", {"name": "demo", "username": "audit-user", "password": new}
    )
    assert login["ok"] is True
    assert calls[-1] == (
        "remote.login",
        ["demo", "--username", "audit-user", "--password-stdin"],
        new + "\n",
    )
    assert new not in json.dumps(login)

    changed = mcp_server.dispatch_tool(
        root,
        key,
        "account.password",
        {"old_password": old, "new_password": new},
    )
    assert changed["ok"] is True
    assert calls[-1] == (
        "account.password",
        ["--old", "--new"],
        old + "\n" + new + "\n" + new + "\n",
    )
    assert old not in json.dumps(changed)
    assert new not in json.dumps(changed)

    count = len(calls)
    invalid = mcp_server.dispatch_tool(
        root, key, "remote.login", {"name": "demo", "username": "audit-user", "password": "bad\nvalue"}
    )
    assert invalid["error"]["code"] == "invalid_arguments"
    assert "bad" not in invalid["error"]["message"]
    assert len(calls) == count

    elevated = mcp_server.dispatch_tool(
        root, key, "elevated.issue", {"purpose": "root.update", "password": new}
    )
    assert elevated["ok"] is True
    assert calls[-1] == (
        "elevated.issue",
        ["--purpose", "root.update", "--password-stdin"],
        new + "\n",
    )


def test_mailbox_ls_schema_exposes_state_and_module_filters():
    ls = _spec("mailbox.ls").input_schema
    assert ls["properties"]["state"]["enum"] == ["inbox", "running", "done"]
    assert ls["properties"]["module"]["type"] == "string"
    assert ls["properties"]["version"]["type"] == "string"
    assert "required" not in ls or not set(ls.get("required", [])) & {"module", "version", "state"}


def test_host_run_schema_requires_once_and_accepts_finite_interval(monkeypatch, tmp_path):
    host = _spec("host.run").input_schema
    assert host["required"] == ["once"]
    assert host["properties"]["interval"]["type"] == "number"
    assert host["properties"]["once"]["type"] == "boolean"
    root, _accounts, key = _root(tmp_path)
    seen = []

    def fake_run(root_path, token, command, tail, *, stdin_text=None):
        seen.append((command.id, list(tail), stdin_text))
        return {"ok": True, "result": {"ok": True, "once": True, "executed": 0}}

    monkeypatch.setattr(mcp_server, "_run_cli", fake_run)
    for payload in ({}, {"once": True, "interval": 0.25}):
        blocked = mcp_server.dispatch_tool(root, key, "host.run", payload)
        assert blocked["error"]["code"] == "permission_denied"
    catalog = _synthetic_catalog("host.run", "owner")
    for payload in ({}, {"once": False}):
        blocked = mcp_server.dispatch_tool(root, key, "host.run", payload, catalog=catalog)
        assert blocked["error"]["code"] == "invalid_arguments"
        assert "once=true" in blocked["error"]["message"]
    assert seen == []
    ok = mcp_server.dispatch_tool(root, key, "host.run", {"once": True, "interval": 0.25}, catalog=catalog)
    assert ok["ok"] is True
    for value in (True, float("nan"), float("inf"), float("-inf")):
        bad = mcp_server.dispatch_tool(root, key, "host.run", {"once": True, "interval": value}, catalog=catalog)
        assert bad["error"]["code"] == "invalid_arguments"
    assert seen == [("host.run", ["--interval", "0.25", "--once"], None)]


def test_host_serve_is_not_started_inside_mcp(tmp_path, monkeypatch):
    root, _accounts, key = _root(tmp_path)
    seen = []
    monkeypatch.setattr(mcp_server, "_run_cli", lambda *args, **kwargs: seen.append((args, kwargs)))
    blocked = mcp_server.dispatch_tool(root, key, "host.serve", {"port": 18221})
    assert blocked["error"]["code"] == "permission_denied"
    catalog = _synthetic_catalog("host.serve", "owner")
    rec = mcp_server.dispatch_tool(root, key, "host.serve", {"port": 18221}, catalog=catalog)
    assert rec["error"]["code"] == "invalid_arguments"
    assert "cannot run inside an MCP request" in rec["error"]["message"]
    assert seen == []


def test_account_recover_schema_and_stdin_routes(tmp_path, monkeypatch):
    spec = _spec("account.recover").input_schema
    assert spec["required"] == ["secret_file", "username"]
    assert spec["properties"]["new_password"]["writeOnly"] is True
    assert "new_password" not in spec["required"]
    assert "new_password_stdin" not in spec["properties"]

    root, _accounts, key = _root(tmp_path)
    calls = []

    def fake_run(root_path, token, command, tail, *, stdin_text=None):
        calls.append((command.id, list(tail), stdin_text))
        return {"ok": True, "exit_code": 0, "result": {"ok": True}}

    monkeypatch.setattr(mcp_server, "_run_cli", fake_run)
    secret_file = str(tmp_path / "recovery.secret")
    set_result = mcp_server.dispatch_tool(
        root, key, "account.recover",
        {"username": "admin", "secret_file": secret_file, "set": True},
    )
    assert set_result["ok"] is True
    assert calls[-1] == (
        "account.recover",
        ["--secret-file", secret_file, "admin", "--set"],
        None,
    )
    password = "SyntheticRecovery!73"
    consumed = mcp_server.dispatch_tool(
        root, key, "account.recover",
        {"username": "admin", "secret_file": secret_file,
         "new_password": password},
    )
    assert consumed["ok"] is True
    assert calls[-1] == (
        "account.recover",
        ["--secret-file", secret_file, "admin", "--new-password-stdin"],
        password + "\n" + password + "\n",
    )
    assert password not in json.dumps(consumed)

"""Cross-surface parity contracts: MCP can list/manage tokens for its caller role."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from mcp.types import ListToolsRequest

from operonsi import command_catalog, mcp_server
from operonsi.accounts import Accounts
from test_mcp_v0 import EXCHANGE, _root


ROLES = [("owner", "admin"), ("admin", "opsadmin"), ("user", "agent1")]


def test_owner_can_issue_list_revoke_mcp_tokens_from_mcp(tmp_path: Path, monkeypatch):
    root, accounts, owner_key = _root(tmp_path)
    monkeypatch.setenv("OPERONSI_MCP_URL", "https://127.0.0.1:18220/mcp")
    issued = mcp_server.dispatch_tool(
        root,
        owner_key,
        "mcp-token.issue",
        {"account": "admin", "scope": "root.status", "expires": "7d"},
    )
    assert "error" not in issued, issued
    assert issued["action"] == "mcp_key_issued"
    assert issued["account"] == "admin"
    assert issued["key"].startswith("mcp.")
    config = issued["mcp_config"]
    server = config["mcpServers"]["operonsi"]
    assert server["type"] == "http"
    assert server["url"] == "https://127.0.0.1:18220/mcp"
    assert server["headers"]["Authorization"] == "Bearer " + issued["key"]

    listed = mcp_server.dispatch_tool(root, owner_key, "mcp-token.list", {})
    assert "error" not in listed, listed
    assert issued["key_id"] in {row["key_id"] for row in listed["keys"]}
    assert issued["key"] not in {row.get("key", "") for row in listed["keys"]}

    # The just-issued token can authenticate and is independently revocable via MCP.
    before = mcp_server.dispatch_tool(root, issued["key"], "root.status", {})
    assert "error" not in before, before
    revoked = mcp_server.dispatch_tool(
        root, owner_key, "mcp-token.revoke", {"key_id": issued["key_id"]}
    )
    assert revoked.get("action") == "mcp_key_revoked", revoked
    after = mcp_server.dispatch_tool(root, issued["key"], "root.status", {})
    assert after["error"]["code"] == "unauthorized"


def test_analysis_presets_grant_only_explicit_tools_at_issue(tmp_path: Path):
    root, accounts, owner_key = _root(tmp_path)
    spec = next(t for t in mcp_server.tool_definitions() if t.command.id == 'mcp-token.issue')
    description = mcp_server.input_schema(spec.command)['properties']['scope']['description']
    read = 'analysis.list,analysis.result,analysis.export'
    draft = 'analysis.discover,analysis.draft,analysis.show,analysis.check,analysis.build,analysis.preview'
    for preset, expected in (('@results', read), ('@analysis', 'analysis.discover,' + read),
                             ('@draft', draft)):
        assert preset in description
        args = {'account': 'admin', 'scope': preset, 'expires': '7d'}
        issued = mcp_server.dispatch_tool(root, owner_key, 'mcp-token.issue', args)
        assert issued['scope'] == expected
        actor = accounts.verify_mcp_key(issued['key'])
        assert actor['scope'] == expected
        assert {t.command.id for t in mcp_server.tool_definitions(account=actor)} == set(expected.split(','))
        removed = mcp_server.dispatch_tool(root, issued['key'], 'analysis.group', {})
        assert removed['error']['code'] == 'tool_unknown'
        denied = ['analysis.run', 'analysis.review', 'remote.check', 'mcp-token.issue',
                  'analysis.import-csv', *sorted(EXCHANGE)]
        if preset == '@draft':
            denied.extend(['analysis.save', 'analysis.submit', 'analysis.delegate', 'analysis.list',
                           'analysis.result', 'analysis.export', 'analysis.build-files', 'analysis.files'])
        else:
            denied.append('analysis.draft')
        for command in denied:
            reply = mcp_server.dispatch_tool(root, issued['key'], command, {})
            assert reply['error']['code'] == 'scope_denied'
    before = accounts.list_mcp_keys()
    for invalid in ('@result', '@results,*', '@draft,analysis.run', '   '):
        reply = mcp_server.dispatch_tool(root, owner_key, 'mcp-token.issue', dict(args, scope=invalid))
        assert 'error' in reply
    assert accounts.list_mcp_keys() == before


@pytest.mark.parametrize("role, username", ROLES)
def test_roles_manage_only_their_personal_mcp_tokens(tmp_path: Path, role, username):
    root, accounts, _ = _root(tmp_path)
    accounts.create("opsadmin", role="admin")
    accounts.create("agent1", role="user", password="AgentTestPass!12345")
    accounts.create("other")
    other = accounts.issue_mcp_key("other")
    key = accounts.issue_mcp_key(username, scope="@all")["key"]
    assert accounts.verify_mcp_key(key)["role"] == role
    own = {"account": username, "scope": "@all", "expires": "7d"}
    issued = mcp_server.dispatch_tool(root, key, "mcp-token.issue", own)
    assert issued["account"] == username and issued["scope"] == "@all"
    assert accounts.verify_mcp_key(issued["key"])["username"] == username
    listed = mcp_server.dispatch_tool(root, key, "mcp-token.list", {"all": True})["keys"]
    assert {row["sub"] for row in listed} == {username}
    assert issued["key_id"] in {row["key_id"] for row in listed}
    assert all("key" not in row and "sha256" not in row for row in listed)
    assert other["key_id"] not in {row["key_id"] for row in listed}
    before = accounts.list_mcp_keys()
    denied = mcp_server.dispatch_tool(root, key, "mcp-token.issue", dict(own, account="other"))
    assert denied["error"]["code"] == "forbidden"
    denied = mcp_server.dispatch_tool(root, key, "mcp-token.revoke", {"key_id": other["key_id"]})
    assert denied["error"]["code"] == "key_unknown"
    assert accounts.list_mcp_keys() == before
    revoked = mcp_server.dispatch_tool(root, key, "mcp-token.revoke", {"key_id": issued["key_id"]})
    assert revoked["action"] == "mcp_key_revoked"
    assert mcp_server.dispatch_tool(root, issued["key"], "root.status", {})["error"]["code"] == "unauthorized"
    allowed = mcp_server.dispatch_tool(root, key, "analysis.save", {})
    assert allowed.get("error", {}).get("code") == "invalid_arguments"


@pytest.mark.parametrize("scope", ["*", "mcp-token.issue,root.status"])
def test_agent_can_issue_narrower_but_not_broader_scope(tmp_path: Path, scope):
    root, accounts, _ = _root(tmp_path)
    accounts.create("agent1")
    key = accounts.issue_mcp_key("agent1", scope=scope)["key"]

    def issue(child):
        return mcp_server.dispatch_tool(root, key, "mcp-token.issue", {
            "account": "agent1", "scope": child, "expires": "7d",
        })

    issued = issue("root.status")
    assert accounts.verify_mcp_key(issued["key"])["scope"] == "root.status"
    if scope == "*":
        assert issue("*")["scope"] == "*"
    before = accounts.list_mcp_keys()
    broader = ["@all", "analysis.export-capsule", "analysis.result,analysis.compare"]
    if scope != "*":
        broader.extend(["*", "analysis.run"])
    for requested in broader:
        assert issue(requested)["error"]["code"] == "scope_denied"
    assert accounts.list_mcp_keys() == before


@pytest.mark.parametrize("scope", ["*", "@all"])
def test_tools_list_tracks_effective_account_role(tmp_path: Path, scope):
    root, accounts, _ = _root(tmp_path)
    accounts.create("opsadmin", role="admin", password="AdminTestPass!12345")
    accounts.create("agent1")
    holder = {"token": None}
    server = mcp_server.build_server(root, token_provider=lambda: holder["token"])
    handler = server.request_handlers[ListToolsRequest]

    def names():
        result = asyncio.run(handler(ListToolsRequest(method="tools/list")))
        return {tool.name for tool in result.root.tools}

    excluded = EXCHANGE if scope == "*" else set()
    commands = [c for c in command_catalog.load_catalog().commands if c.id not in excluded]
    for role, username, count in (("owner", "admin", 95), ("admin", "opsadmin", 94), ("user", "agent1", 79)):
        holder["token"] = accounts.issue_mcp_key(username, scope=scope)["key"]
        visible = names()
        assert visible == {mcp_server.tool_name(c.id) for c in commands if role in c.roles}
        assert len(visible) == count - len(excluded)
        assert {"account__create", "analysis__group", "graph__save", "graph__delete", "env__resolve"}.isdisjoint(visible)
        assert {"analysis__save", "analysis__import_csv", "analysis__request_plan", "mcp_token__issue"} <= visible
        assert ("root__uninstall" in visible) == (role == "owner")
        for cmd in EXCHANGE:
            assert (mcp_server.tool_name(cmd) in visible) == (scope == "@all")
            if scope == "*":
                result = mcp_server.dispatch_tool(root, holder["token"], cmd, {})
                assert result["error"]["code"] == "scope_denied"



@pytest.mark.parametrize("role, username", ROLES)
def test_account_management_respects_personal_and_ordinary_account_boundaries(tmp_path: Path, role, username):
    root, accounts, _ = _root(tmp_path)
    accounts.create("opsadmin", role="admin")
    accounts.create("agent1")
    accounts.create("worker")
    key = accounts.issue_mcp_key(username, scope="@all")["key"]
    assert accounts.verify_mcp_key(key)["role"] == role
    worker = accounts.issue_mcp_key("worker")

    def call(cmd, **args):
        return mcp_server.dispatch_tool(root, key, cmd, args)

    rows = call("account.list")["accounts"]
    expected = {username} if role == "user" else {username, "agent1", "worker"}
    assert {row["username"] for row in rows} == expected
    for row in rows:
        if row["username"] != username:
            assert row["role"] == "user"
            assert row.keys() == {"username", "role", "status", "created_at"}

    before = accounts.list()
    for cmd in ("account.delete", "account.reset"):
        for target in ("admin", "opsadmin"):
            result = call(cmd, name=target)
            assert result["error"]["code"] == ("permission_denied" if role == "user" else "forbidden")
    change = call("account.password", user="worker", old_password="fixture", new_password="replacement")
    assert change["error"]["code"] == "forbidden"
    for extra in ({"set": True}, {"new_password": "replacement"}):
        recovery = call("account.recover", username="worker", secret_file=str(tmp_path / "unused"), **extra)
        assert recovery["error"]["code"] == ("permission_denied" if role == "user" else "forbidden")
    assert accounts.list() == before

    reset = call("account.reset", name="worker")
    if role == "user":
        assert reset["error"]["code"] == "permission_denied"
        assert call("account.delete", name="worker")["error"]["code"] == "permission_denied"
        assert accounts.list() == before
        assert accounts.verify_mcp_key(worker["key"])["username"] == "worker"
    else:
        assert reset["account"] == {"username": "worker"}
        assert reset["password_created"] is True and reset["password_delivery"] == "stderr"
        assert mcp_server.dispatch_tool(root, worker["key"], "root.status", {})["error"]["code"] == "unauthorized"
        assert call("account.delete", name="worker") == {"action": "deleted", "account": {"username": "worker"}}
        assert "worker" not in {row["username"] for row in accounts.list()}
    assert accounts.verify_audit_chain()


@pytest.mark.parametrize("role, username", ROLES)
def test_each_role_can_change_its_own_password(tmp_path: Path, role, username):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    actor = accounts.bootstrap()
    if role != "owner":
        actor = accounts.create(username, role=role)
    key = accounts.issue_mcp_key(username, scope="account.password")["key"]
    new = "SyntheticNew!73"
    changed = mcp_server.dispatch_tool(tmp_path, key, "account.password", {
        "user": username, "old_password": actor["password"], "new_password": new,
    })
    assert changed["action"] == "password_changed" and changed["sessions_revoked"] is True
    assert changed["account"]["username"] == username and changed["account"]["role"] == role
    assert new not in str(changed) and actor["password"] not in str(changed)
    accounts.verify_password(username, new)


def test_reusing_a_username_never_transfers_mcp_keys(tmp_path: Path):
    root, accounts, owner_key = _root(tmp_path)
    original = accounts.create("worker")["account"]
    old = accounts.issue_mcp_key("worker", scope="@all")
    deleted = mcp_server.dispatch_tool(root, owner_key, "account.delete", {"name": "worker"})
    assert deleted["action"] == "deleted"
    replacement = accounts.create("worker")["account"]
    assert original["created_at"] != replacement["created_at"]
    current = accounts.issue_mcp_key("worker", scope="@all")
    assert mcp_server.dispatch_tool(root, old["key"], "root.status", {})["error"]["code"] == "unauthorized"
    for include_all in (False, True):
        reply = mcp_server.dispatch_tool(root, current["key"], "mcp-token.list", {"all": include_all})
        assert [row["key_id"] for row in reply["keys"]] == [current["key_id"]]
    reply = mcp_server.dispatch_tool(root, current["key"], "mcp-token.revoke", {"key_id": old["key_id"]})
    assert reply["error"]["code"] == "key_unknown"


def test_tools_list_tracks_effective_token_scope(tmp_path: Path):
    root, accounts, _owner_key = _root(tmp_path)
    scoped_key = accounts.issue_mcp_key("admin", scope="root.status")["key"]
    server = mcp_server.build_server(root, scoped_key)
    handler = server.request_handlers[ListToolsRequest]
    result = asyncio.run(handler(ListToolsRequest(method="tools/list")))
    assert {tool.name for tool in result.root.tools} == {"root__status"}



def test_run_serve_publishes_then_clears_runtime_endpoint(tmp_path, monkeypatch):
    import os
    import types

    import uvicorn

    from operonsi import mcp_service, serve

    monkeypatch.delenv("OPERONSI_MCP_URL", raising=False)
    observed = {}

    import socket
    with socket.socket() as sock, socket.socket() as ui, socket.socket() as mcp:
        for listener in (sock, ui, mcp):
            listener.bind(("127.0.0.1", 0))
        compute_port, ui_port, mcp_port = [s.getsockname()[1] for s in (sock, ui, mcp)]

    async def fake_loop(self):
        observed["url"] = mcp_service.read_runtime_endpoint(tmp_path)
        raise KeyboardInterrupt

    import io
    import sys
    store = Accounts(tmp_path / "data", tmp_path / "secrets")
    store.mint_bootstrap_token()
    account = store.bootstrap("chief")
    monkeypatch.setattr(sys, "stdin", io.StringIO(account["password"] + "\n"))
    monkeypatch.setattr(uvicorn.Server, "main_loop", fake_loop)
    arguments = types.SimpleNamespace(
        user="chief", password_stdin=True,
        host="127.0.0.1",
        port=ui_port, compute_port=compute_port, mcp_port=mcp_port,
        mcp_token=None,
        root=tmp_path,
        releases=None,
        open=False,
    )
    try:
        code = serve.run_serve(arguments)
    finally:
        os.environ.pop("OPERONSI_MCP_URL", None)
    assert code == 130
    assert observed["url"] == f"https://127.0.0.1:{ui_port}/mcp"
    assert not mcp_service.endpoint_path(tmp_path).exists()


def test_unsafe_endpoint_stops_key_issuance(tmp_path, monkeypatch):
    from operonsi import mcp_service

    root, accounts, key = _root(tmp_path)
    before = accounts.list_mcp_keys()
    args = {"account": "admin", "scope": "@results", "expires": "7d"}
    for address in ("", "http://lab.example/mcp", "https://user:private@lab.example/mcp",
                    "https://lab.example/mcp?private", "https://lab.example/mcp#private",
                    "http://localhost:0/mcp", "https://[::]/mcp", "http://127.0.0.1:8877/not-mcp",
                    "http://127.0.0.1/mcp\n", "https://lab.example:99999/mcp"):
        monkeypatch.setenv("OPERONSI_MCP_URL", address)
        reply = mcp_server.dispatch_tool(root, key, "mcp-token.issue", args)
        assert "error" in reply and "private" not in str(reply)
    monkeypatch.delenv("OPERONSI_MCP_URL")
    mcp_service.write_runtime_endpoint(root, "https://lab.example/mcp")
    record = mcp_service.endpoint_path(root)
    record.write_text(record.read_text().replace("https:", "http:"))
    assert "error" in mcp_server.dispatch_tool(root, key, "mcp-token.issue", args)
    assert accounts.list_mcp_keys() == before


def test_gateway_addresses_separate_listener_from_public_origin(monkeypatch):
    from types import SimpleNamespace
    from operonsi.serve import _service_addresses

    monkeypatch.delenv("OPERONSI_MCP_URL", raising=False)
    args = SimpleNamespace(host="::1")
    assert _service_addresses(args, 8765)[0] == "https://[::1]:8765"
    args.public_url = "https://lab.example/"
    expected = ("https://lab.example", "https://lab.example/mcp")
    assert _service_addresses(args, 8765) == expected
    args.host = "0.0.0.0"
    with pytest.raises(ValueError):
        _service_addresses(args, 8765)
    args.tls_cert, args.tls_key = "server.pem", "server.key"
    assert _service_addresses(args, 8765) == expected
    monkeypatch.setenv("OPERONSI_MCP_URL", "https://other.example/mcp")
    assert _service_addresses(args, 8765) == expected
    for args.public_url in (None, "http://localhost", "https://user@lab.example"):
        with pytest.raises(ValueError):
            _service_addresses(args, 8765)


def test_cli_uses_live_runtime_endpoint_before_default(tmp_path: Path, monkeypatch):
    from operonsi import mcp_service

    monkeypatch.delenv("OPERONSI_MCP_URL", raising=False)
    advertised = "https://127.0.0.1:18220/mcp"
    mcp_service.write_runtime_endpoint(tmp_path, advertised)
    # This is the separate-process CLI path: no serving-process env is present.
    config = mcp_service.client_config("mcp.test.secret", root=tmp_path)
    assert config["mcpServers"]["operonsi"]["url"] == advertised


def test_client_config_endpoint_precedence(tmp_path: Path, monkeypatch):
    from operonsi import mcp_service

    mcp_service.write_runtime_endpoint(tmp_path, "https://127.0.0.1:18220/mcp")
    monkeypatch.setenv("OPERONSI_MCP_URL", "https://proxy.example.test/mcp")
    assert mcp_service.client_config("tok", root=tmp_path)["mcpServers"]["operonsi"]["url"] == "https://proxy.example.test/mcp"
    assert mcp_service.client_config("tok", "https://127.0.0.1:19999/mcp", root=tmp_path)["mcpServers"]["operonsi"]["url"] == "https://127.0.0.1:19999/mcp"
    monkeypatch.delenv("OPERONSI_MCP_URL")
    assert mcp_service.client_config("tok", root=tmp_path)["mcpServers"]["operonsi"]["url"] == "https://127.0.0.1:18220/mcp"


def test_stale_or_invalid_runtime_endpoint_falls_back(tmp_path: Path, monkeypatch):
    from operonsi import mcp_service

    monkeypatch.delenv("OPERONSI_MCP_URL", raising=False)
    mcp_service.write_runtime_endpoint(tmp_path, "https://127.0.0.1:18220/mcp")
    doc = mcp_service.endpoint_path(tmp_path)
    stale = doc.read_text(encoding="utf-8").replace('"pid": %d' % __import__("os").getpid(), '"pid": -1')
    doc.write_text(stale, encoding="utf-8")
    cfg = mcp_service.client_config("tok", root=tmp_path)
    assert cfg["mcpServers"]["operonsi"]["url"] == mcp_service.DEFAULT_MCP_URL

    # A structurally malformed record must never turn token issuance into a
    # crash, and cleanup must be safe for the same kind of record.
    for malformed in ("[]", "null", '"https://127.0.0.1:18220/mcp"', "{not-json"):
        doc.write_text(malformed, encoding="utf-8")
        cfg = mcp_service.client_config("tok", root=tmp_path)
        assert cfg["mcpServers"]["operonsi"]["url"] == mcp_service.DEFAULT_MCP_URL
        mcp_service.clear_runtime_endpoint(tmp_path)
        assert doc.is_file()

    mcp_service.write_runtime_endpoint(tmp_path, "https://127.0.0.1:18220/mcp")
    mcp_service.clear_runtime_endpoint(tmp_path)
    assert not doc.exists()

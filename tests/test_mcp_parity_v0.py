"""Cross-surface parity contracts: MCP can list/manage tokens for its caller role."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from mcp.types import ListToolsRequest

from operon import command_catalog, mcp_server
from test_mcp_v0 import _root


def test_owner_can_issue_list_revoke_mcp_tokens_from_mcp(tmp_path: Path, monkeypatch):
    root, accounts, owner_key = _root(tmp_path)
    monkeypatch.setenv("OPERON_MCP_URL", "http://127.0.0.1:18220/mcp")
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
    server = config["mcpServers"]["operon"]
    assert server["type"] == "http"
    assert server["url"] == "http://127.0.0.1:18220/mcp"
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
    for preset, expected in (('@results', read), ('@analysis', 'analysis.discover,analysis.group,' + read),
                             ('@draft', draft)):
        assert preset in description
        args = {'account': 'admin', 'scope': preset, 'expires': '7d'}
        issued = mcp_server.dispatch_tool(root, owner_key, 'mcp-token.issue', args)
        assert issued['scope'] == expected
        actor = accounts.verify_mcp_key(issued['key'])
        assert actor['scope'] == expected
        assert {t.command.id for t in mcp_server.tool_definitions(account=actor)} == set(expected.split(','))
        denied = ['analysis.run', 'analysis.review', 'remote.check', 'mcp-token.issue']
        if preset != '@analysis':
            denied.append('analysis.group')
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


def test_agent_uses_shared_role_policy_and_cannot_manage_tokens(tmp_path: Path):
    root, accounts, _owner_key = _root(tmp_path)
    accounts.create("agent1", role="agent", password="AgentTestPass!12345")
    key = accounts.issue_mcp_key("agent1")["key"]
    denied = mcp_server.dispatch_tool(
        root, key, "mcp-token.issue", {"account": "agent1", "scope": "*", "expires": "7d"}
    )
    assert denied["error"]["code"] == "permission_denied"
    # A normal mutation in the agent role is authorized by the shared policy and
    # reaches argument validation instead of the old query-only denial.
    allowed = mcp_server.dispatch_tool(root, key, "analysis.save", {})
    assert allowed.get("error", {}).get("code") == "invalid_arguments"


def test_tools_list_tracks_effective_account_role(tmp_path: Path):
    root, accounts, owner_key = _root(tmp_path)
    accounts.create("opsadmin", role="admin", password="AdminTestPass!12345")
    admin_key = accounts.issue_mcp_key("opsadmin")["key"]
    holder = {"token": owner_key}
    server = mcp_server.build_server(root, token_provider=lambda: holder["token"])
    handler = server.request_handlers[ListToolsRequest]

    def names():
        result = asyncio.run(handler(ListToolsRequest(method="tools/list")))
        return {tool.name for tool in result.root.tools}

    # Neither an owner nor an admin inherits offline exchange through "*".
    exchange = {"analysis.export-capsule", "analysis.inspect-capsule", "analysis.import-capsule", "analysis.compare"}
    commands = [c for c in command_catalog.load_catalog().commands if c.id not in exchange]
    owner_names = names()
    assert owner_names == {mcp_server.tool_name(c.id) for c in commands}
    assert "account__create" in owner_names
    holder["token"] = admin_key
    admin_names = names()
    assert admin_names == {mcp_server.tool_name(c.id) for c in commands if "admin" in c.roles}
    assert "account__create" not in admin_names
    assert "analysis__save" in admin_names
    assert {"graph__save", "graph__delete", "env__resolve"}.isdisjoint(admin_names)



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

    from operon import mcp_service, serve

    monkeypatch.delenv("OPERON_MCP_URL", raising=False)
    observed = {}

    async def fake_startup(self, sockets=None):
        self.started = True

    async def fake_loop(self):
        observed["url"] = mcp_service.read_runtime_endpoint(tmp_path)
        raise KeyboardInterrupt

    monkeypatch.setattr(uvicorn.Server, "startup", fake_startup)
    monkeypatch.setattr(uvicorn.Server, "main_loop", fake_loop)
    arguments = types.SimpleNamespace(
        host="127.0.0.1",
        port=18220,
        mcp_token=None,
        root=tmp_path,
        releases=None,
        open=False,
    )
    try:
        code = serve.run_serve(arguments)
    finally:
        os.environ.pop("OPERON_MCP_URL", None)
    assert code == 130
    assert observed["url"] == "http://127.0.0.1:18220/mcp"
    assert not mcp_service.endpoint_path(tmp_path).exists()


def test_unsafe_endpoint_stops_key_issuance(tmp_path, monkeypatch):
    from operon import mcp_service

    root, accounts, key = _root(tmp_path)
    before = accounts.list_mcp_keys()
    args = {"account": "admin", "scope": "@results", "expires": "7d"}
    for address in ("", "http://lab.example/mcp", "https://user:private@lab.example/mcp",
                    "https://lab.example/mcp?private", "https://lab.example/mcp#private",
                    "http://localhost:0/mcp", "https://[::]/mcp", "http://127.0.0.1:8877/not-mcp",
                    "http://127.0.0.1/mcp\n", "https://lab.example:99999/mcp"):
        monkeypatch.setenv("OPERON_MCP_URL", address)
        reply = mcp_server.dispatch_tool(root, key, "mcp-token.issue", args)
        assert "error" in reply and "private" not in str(reply)
    monkeypatch.delenv("OPERON_MCP_URL")
    mcp_service.write_runtime_endpoint(root, "https://lab.example/mcp")
    record = mcp_service.endpoint_path(root)
    record.write_text(record.read_text().replace("https:", "http:"))
    assert "error" in mcp_server.dispatch_tool(root, key, "mcp-token.issue", args)
    assert accounts.list_mcp_keys() == before


def test_gateway_addresses_separate_listener_from_public_origin(monkeypatch):
    from types import SimpleNamespace
    from operon.serve import _service_addresses

    monkeypatch.delenv("OPERON_MCP_URL", raising=False)
    args = SimpleNamespace(host="::1")
    assert _service_addresses(args, 8765)[0] == "http://[::1]:8765"
    args.public_url = "https://lab.example/"
    expected = ("https://lab.example", "https://lab.example/mcp")
    assert _service_addresses(args, 8765) == expected
    args.host = "0.0.0.0"
    with pytest.raises(ValueError):
        _service_addresses(args, 8765)
    args.tls_cert, args.tls_key = "server.pem", "server.key"
    assert _service_addresses(args, 8765) == expected
    monkeypatch.setenv("OPERON_MCP_URL", "https://other.example/mcp")
    with pytest.raises(ValueError, match="conflicts"):
        _service_addresses(args, 8765)
    monkeypatch.delenv("OPERON_MCP_URL")
    for args.public_url in (None, "https://lab.example/path", "http://localhost", "https://user@lab.example"):
        with pytest.raises(ValueError):
            _service_addresses(args, 8765)


def test_cli_uses_live_runtime_endpoint_before_default(tmp_path: Path, monkeypatch):
    from operon import mcp_service

    monkeypatch.delenv("OPERON_MCP_URL", raising=False)
    advertised = "http://127.0.0.1:18220/mcp"
    mcp_service.write_runtime_endpoint(tmp_path, advertised)
    # This is the separate-process CLI path: no serving-process env is present.
    config = mcp_service.client_config("mcp.test.secret", root=tmp_path)
    assert config["mcpServers"]["operon"]["url"] == advertised


def test_client_config_endpoint_precedence(tmp_path: Path, monkeypatch):
    from operon import mcp_service

    mcp_service.write_runtime_endpoint(tmp_path, "http://127.0.0.1:18220/mcp")
    monkeypatch.setenv("OPERON_MCP_URL", "https://proxy.example.test/mcp")
    assert mcp_service.client_config("tok", root=tmp_path)["mcpServers"]["operon"]["url"] == "https://proxy.example.test/mcp"
    assert mcp_service.client_config("tok", "http://127.0.0.1:19999/mcp", root=tmp_path)["mcpServers"]["operon"]["url"] == "http://127.0.0.1:19999/mcp"
    monkeypatch.delenv("OPERON_MCP_URL")
    assert mcp_service.client_config("tok", root=tmp_path)["mcpServers"]["operon"]["url"] == "http://127.0.0.1:18220/mcp"


def test_stale_or_invalid_runtime_endpoint_falls_back(tmp_path: Path, monkeypatch):
    from operon import mcp_service

    monkeypatch.delenv("OPERON_MCP_URL", raising=False)
    mcp_service.write_runtime_endpoint(tmp_path, "http://127.0.0.1:18220/mcp")
    doc = mcp_service.endpoint_path(tmp_path)
    stale = doc.read_text(encoding="utf-8").replace('"pid": %d' % __import__("os").getpid(), '"pid": -1')
    doc.write_text(stale, encoding="utf-8")
    cfg = mcp_service.client_config("tok", root=tmp_path)
    assert cfg["mcpServers"]["operon"]["url"] == mcp_service.DEFAULT_MCP_URL

    # A structurally malformed record must never turn token issuance into a
    # crash, and cleanup must be safe for the same kind of record.
    for malformed in ("[]", "null", '"http://127.0.0.1:18220/mcp"', "{not-json"):
        doc.write_text(malformed, encoding="utf-8")
        cfg = mcp_service.client_config("tok", root=tmp_path)
        assert cfg["mcpServers"]["operon"]["url"] == mcp_service.DEFAULT_MCP_URL
        mcp_service.clear_runtime_endpoint(tmp_path)
        assert doc.is_file()

    mcp_service.write_runtime_endpoint(tmp_path, "http://127.0.0.1:18220/mcp")
    mcp_service.clear_runtime_endpoint(tmp_path)
    assert not doc.exists()

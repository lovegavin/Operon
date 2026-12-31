"""Live URL workspace boundaries under docs/protocol/{remote-connection,identity,security}.md."""

import asyncio
import json
import subprocess
import sys

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from operonsi import root_remote
from operonsi.accounts import Accounts
from test_studio_analysis_live import _studio_ca
from test_workspace_contract_review import Gateway, active_gateway, build_personal_example, site


PRIVATE = "private-payload-for-its-creator-only"
PATH = "~/data/only-here.txt"
RETIRED = {
    "remote.exec", "remote.add", "remote.login", "remote.connect", "remote.show", "remote.use",
    "workspace.files", "workspace.run", "workspace.build", "workspace.submit", "workspace.export",
    "workspace.save", "analysis.delegate", "analysis.collect", "analysis.review", "analysis.cancel-remote",
    "analysis.build", "analysis.import-csv", "analysis.stage-file", "analysis.link",
}


@pytest.fixture
def separate_root(tmp_path):
    root = tmp_path / "other-installation"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("owner")
    with active_gateway(root) as client:
        yield Gateway(root, accounts, client, owner)


@pytest.fixture
def no_delegation(monkeypatch):
    calls = []

    def forbidden(*args, **kwargs):
        calls.append("attempted")
        raise AssertionError("A URL operation attempted to use a peer")

    for name in ("get", "compute", "execute", "_exchange"):
        monkeypatch.setattr(root_remote.RemoteAdapter, name, forbidden)
    yield
    assert not calls


def issued(site, kind, scope="@all", *, actor=None):
    key = site.call(kind + "-token.issue", auth=actor, scope=scope)["key"]
    return site.headers(key)


def assert_private(reply):
    assert PRIVATE not in reply.text and "only-here.txt" not in reply.text
    assert "result" not in reply.json()


def check_tools(site, auth, denied, *, access=True):
    async def verify():
        async with httpx.AsyncClient(headers=auth, trust_env=False, verify=_studio_ca(site.root)) as web:
            async with streamable_http_client(str(site.client.base_url.join("/mcp")), http_client=web) as transport:
                async with ClientSession(*transport[:2]) as mcp:
                    await mcp.initialize()
                    tools = {tool.name for tool in (await mcp.list_tools()).tools}
                    assert ("workspace__list" in tools) is access
                    if access:
                        reply = await mcp.call_tool("workspace__list", {"path": "~/data/"})
                        assert not reply.isError
                        assert json.loads(reply.content[0].text)["path"].rstrip("/") == "~/data"
                    for command, args in denied:
                        name = command.replace(".", "__").replace("-", "_")
                        if command in RETIRED or not access:
                            assert name not in tools
                        reply = await mcp.call_tool(name, args)
                        assert reply.isError, command
                        assert PRIVATE not in str(reply.content)
    asyncio.run(verify())


def test_no_url_surface_delegates_or_reuses_a_saved_peer(site, separate_root, no_delegation):
    peer = separate_root
    assert peer.upload("only-here.txt", PRIVATE.encode()).status_code == 201
    before = peer.usage()
    target = {"target": str(peer.client.base_url), "expected_account": "alice", "expected_root_id": "root:" + "b" * 32}
    commands = [(name, target) for name in sorted(RETIRED)]
    for actor in (site.alice, site.owner):
        api = issued(site, "api", actor=actor)
        for auth in (actor, api):
            response = site.client.get("/api/catalog", headers=auth).raise_for_status()
            ids = {item["id"] for item in response.json()["commands"]}
            assert {"workspace.list", "analysis.submit", "transfer.start"} <= ids
            assert not RETIRED & ids and not any(name.startswith("remote.") for name in ids)
            for command, fields in commands:
                reply = site.request(command, auth=auth, **fields)
                assert reply.status_code == 404 and reply.json()["error"]["code"] == "unknown_command"
                assert_private(reply)
        check_tools(site, issued(site, "mcp", actor=actor), commands)

    assert site.cli("workspace", "list", "--args", '{"path":"~/data/"}')["result"]["entries"] == []
    for name in ("remote.exec", "workspace.files", "workspace.submit", "analysis.delegate"):
        reply = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-m", "operonsi.entry", "--url", str(site.client.base_url),
             "--ca-file", str(site.root / "data/OperonSI-Trust.cer"), "--user", "owner", "--password-stdin",
             *name.split("."), "--args", json.dumps(target)],
            input=site.password + "\n", capture_output=True, encoding="utf-8", timeout=30,
        )
        assert reply.returncode == 3 and not reply.stdout
        assert json.loads(reply.stderr)["error"]["code"] == "unknown_command"
        assert PRIVATE not in reply.stderr
    assert peer.usage() == before
    assert not site.call("capsule.receipts")["items"] and not peer.call("capsule.receipts")["items"]
    assert not (site.workspace / "data/only-here.txt").exists()


def test_two_services_with_same_login_and_path_keep_credentials_and_bytes_separate(site, separate_root):
    peer = separate_root
    assert site.upload("only-here.txt", PRIVATE.encode()).status_code == 201
    assert peer.upload("only-here.txt", b"public-example").status_code == 201
    for source, other, expected in ((site, peer, PRIVATE), (peer, site, "public-example")):
        api = issued(source, "api", "workspace.text,workspace.list")
        mcp = issued(source, "mcp")
        for auth in (source.alice, api):
            assert source.call("workspace.text", auth=auth, path=PATH)["text"] == expected
            denied = other.request("workspace.text", auth=auth, path=PATH)
            assert denied.status_code == 401
            assert_private(denied)
            assert other.download(PATH, auth).status_code == 401
        assert other.client.post("/mcp", headers=mcp, json={}).status_code == 401
        assert source.mcp("workspace__text", path=PATH)["text"] == expected
        assert source.cli("workspace", "text", "--args", json.dumps({"path": PATH}))["result"]["text"] == expected
        for auth in (source.owner, source.create("bob")):
            assert source.call("workspace.list", auth=auth, path="~/data/")["entries"] == []
            absent = source.request("workspace.text", auth=auth, path=PATH)
            assert absent.status_code == 404
            assert_private(absent)
        assert source.usage()["downloaded_bytes"] == 4 * len(expected)


@pytest.mark.parametrize("event", ["revoked", "disabled", "recreated", "password", "interrupted"])
def test_workspace_rechecks_identity_before_delivering_text(site, monkeypatch, event):
    from src.web.v0 import workspace_manager

    assert site.upload("only-here.txt", PRIVATE.encode()).status_code == 201
    key = site.call("api-token.issue", scope="workspace.text")
    auth = site.headers(key["key"])
    charge = workspace_manager.charge
    observed = []

    def change_after_read(ws, direction, count, shared, verify):
        assert direction == "download" and count == len(PRIVATE) and not shared
        observed.append(ws.created_at)
        if event == "revoked":
            site.accounts.revoke_mcp_key(key["key_id"], kind="api")
        elif event == "disabled":
            site.accounts.disable("alice")
        elif event == "recreated":
            site.accounts.delete("alice")
            site.accounts.create("alice", password="alice-Test-12345")
        elif event == "password":
            site.accounts.change_password("alice", "alice-Test-12345", "Changed-Test-12345")
        else:
            raise OSError(PRIVATE)
        return charge(ws, direction, count, shared, verify)

    monkeypatch.setattr(workspace_manager, "charge", change_after_read)
    reply = site.request("workspace.text", auth=site.alice if event == "password" else auth, path=PATH)
    assert observed == [site.ws.created_at]
    assert reply.status_code == (409 if event == "interrupted" else 401)
    assert_private(reply)
    if event == "recreated":
        login = site.login("alice", "alice-Test-12345")
        assert site.usage(login)["created_at"] != observed[0]
        assert site.download(PATH, login).status_code == 404
    if event in ("revoked", "interrupted"):
        assert site.usage()["downloaded_bytes"] == 0
        assert site.download(PATH).content == PRIVATE.encode()


@pytest.mark.parametrize("field", [
    "target", "expected_account", "expected_root_id", "remote_session", "username", "role", "files", "contents",
])
def test_workspace_requests_cannot_select_a_peer_or_supply_identity(site, no_delegation, field):
    assert site.upload("only-here.txt", PRIVATE.encode()).status_code == 201
    api = issued(site, "api", "workspace.list")
    before = site.usage()
    params = {"path": "~/data/", field: "owner"}
    for auth in (site.alice, api):
        reply = site.request("workspace.list", auth=auth, **params)
        assert reply.status_code == 400 and reply.json()["error"]["code"] == "invalid_argument"
        assert_private(reply)
        entries = site.call("workspace.list", auth=auth, path="~/data/")["entries"]
        assert [entry["name"] for entry in entries] == ["only-here.txt"]
        assert PRIVATE not in json.dumps(entries)
    check_tools(site, issued(site, "mcp", "workspace.list"), [("workspace.list", params)])
    assert site.usage() == before


def test_workspace_credentials_need_explicit_scope_and_cannot_supply_inline_inputs(site, no_delegation):
    assert site.upload("only-here.txt", PRIVATE.encode()).status_code == 201
    for scope in ("@analysis", "@results", "analysis.list"):
        api = issued(site, "api", scope)
        for command, args in (("workspace.list", {}), ("workspace.text", {"path": PATH})):
            denied = site.request(command, auth=api, **args)
            assert denied.status_code == 403 and denied.json()["error"]["code"] == "permission_denied"
            assert_private(denied)
        check_tools(site, issued(site, "mcp", scope), [
            ("workspace.list", {}), ("workspace.text", {"path": PATH})], access=False)
    assert site.call("workspace.text", auth=issued(site, "api", "workspace.text"), path=PATH)["text"] == PRIVATE
    before = site.usage()
    invalid = [
        ("analysis.import-graph", {"document": '{"graph_id":"example"}'}),
        ("analysis.inspect-capsule", {"plan": "{}"}),
        ("analysis.import-capsule", {"plan": "{}"}),
        ("analysis.build-files", {"revision": "0" * 64, "contents": "example"}),
        ("analysis.submit", {"capsule": "cap_" + "0" * 64, "target": "elsewhere", "request_id": "once"}),
        ("transfer.start", {"path": "~/data/out", "direction": "download", "target": "elsewhere"}),
    ]
    api = issued(site, "api")
    for command, fields in invalid:
        for auth in (site.alice, api):
            reply = site.request(command, auth=auth, **fields)
            assert reply.status_code == 400 and reply.json()["error"]["code"] == "invalid_argument", command
            assert_private(reply)
    check_tools(site, issued(site, "mcp"), invalid)
    assert not site.call("capsule.receipts")["items"]
    assert site.usage() == before


def test_local_run_defaults_to_no_audit_and_binds_explicit_audit_to_request(site, no_delegation):
    capsule = build_personal_example(site, writers=False)
    api = issued(site, "api")
    invalid = [("analysis.submit", {"capsule": capsule, "request_id": "once", "retain_forms": value})
               for value in (0, 1, "true", "false", None, [], {})]
    for command, fields in invalid:
        bad = site.request(command, auth=api, **fields)
        assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_argument"
    check_tools(site, issued(site, "mcp"), invalid)
    assert site.call("capsule.receipts")["items"] == []

    args = {"capsule": capsule, "request_id": "once"}
    normal = site.call("analysis.run", auth=api, **args)
    assert normal["status"] == "succeeded" and "retain_forms" not in normal
    assert site.mcp("analysis__run", **args, retain_forms=False) == normal
    conflict = site.request("analysis.run", auth=api, **args, retain_forms=True)
    assert conflict.json()["error"]["code"] == "request_conflict"
    audit = site.mcp("analysis__run", capsule=capsule, request_id="audit", retain_forms=True)
    assert audit["status"] == "succeeded" and audit["retain_forms"] is True
    assert normal["run_id"] != audit["run_id"]
    assert {row["run_id"] for row in site.call("capsule.receipts")["items"]} == {
        normal["run_id"], audit["run_id"]}
    assert not site.call("capsule.receipts", auth=site.owner)["items"]

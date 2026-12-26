"""Failure and permission cases for SSH workspace commands, independent of host availability."""

import io
import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from operon import analysis, mcp_server, root_cli, root_remote, workspace_actions
from operon.accounts import Accounts
from operon.analysis_files import directory
from operon.root_state import root_fingerprint
from src.web.v0 import create_app


PRIVATE = "test-input-must-remain-on-server"
PIN = "root:" + "b" * 32
DEST = {"expected_account": "worker", "expected_root_id": PIN}
TARGET = {"target": "lab", **DEST}


@pytest.fixture
def peer(tmp_path):
    root = tmp_path / "destination"
    accounts = Accounts(root / "data", root / "secrets")
    owner = accounts.create("worker", "agent")["account"]
    app = root_cli.RootApp(root)
    app.remote_adapter.local_root_id()
    inputs = directory(analysis.Workspace(accounts.data_root, owner))
    inputs.mkdir(parents=True)
    (inputs / "private.csv").write_text("key,value\n" + PRIVATE + ",1\n", encoding="utf-8")
    token = accounts.issue_remote_session("worker")["session_token"]
    params = dict(remote_session=token, expected_root_id=root_fingerprint(root),
                  expected_account="worker", arguments={})

    def call(method="workspace.files", raw=None, **overrides):
        request = {"method": method, "params": {**params, **overrides}}
        app.stdin = io.StringIO(raw if raw is not None else json.dumps(request))
        app.stdout, app.stderr = io.StringIO(), io.StringIO()
        assert app.cmd_remote_exec(None) == 0 and not app.stderr.getvalue()
        text = app.stdout.getvalue()
        assert token not in text and PRIVATE not in text and str(root) not in text
        return json.loads(text)

    return app, call, token


def test_endpoint_checks_exact_identity_arguments_and_session_before_access(peer):
    app, call, token = peer
    meta = call()["result"]
    assert meta["root_id"] == root_fingerprint(app.root)
    assert meta["account"] == "worker" and meta["data"]["files"][0]["path"] == "private.csv"
    for fields, code in [
        ({"remote_session": None}, "invalid_request"),
        ({"remote_session": "not-signed-in"}, "remote_session_invalid"),
        ({"expected_account": "other"}, "remote_target_changed"),
        ({"expected_root_id": PIN}, "remote_target_changed"),
        ({"file": PRIVATE}, "invalid_request"),
        ({"arguments": {"path": "../"}}, "invalid_argument"),
        ({"arguments": {"contents": PRIVATE}}, "invalid_argument"),
    ]:
        reply = call(**fields)
        assert not reply["ok"] and reply["error"]["code"] == code and "result" not in reply
    assert call("workspace.run")["error"]["code"] == "remote_method_forbidden"
    assert call("workspace.export", arguments={"run": 7, "capsule": PRIVATE})["error"]["code"] == "invalid_argument"
    assert call(raw='{"method":"root.info","method":"workspace.list"}')["error"]["code"] == "invalid_request"
    assert call(raw='{"method":"root.info","extra":{}}')["error"]["code"] == "invalid_request"
    app.accounts.revoke_remote_session(token)
    assert call()["error"]["code"] == "remote_session_revoked"


@pytest.mark.parametrize("event,expected", [
    ("revoked", "remote_session_revoked"), ("disabled", "remote_session_invalid"),
    ("new_root", "remote_target_changed"), ("interrupted", "remote_internal_error"),
])
def test_workspace_rechecks_destination_before_returning_metadata(peer, monkeypatch, event, expected):
    app, call, token = peer
    actual = workspace_actions.perform

    def interrupt(*args, **kwargs):
        result = actual(*args, **kwargs)
        assert result["files"]
        if event == "revoked":
            app.accounts.revoke_remote_session(token)
        elif event == "disabled":
            app.accounts.disable("worker")
        elif event == "new_root":
            (app.data / "root_id").write_text("a" * 64, encoding="ascii")
        else:
            raise RuntimeError(PRIVATE)
        return result

    monkeypatch.setattr(workspace_actions, "perform", interrupt)
    reply = call()
    assert not reply["ok"] and "result" not in reply and "private.csv" not in json.dumps(reply)
    assert reply["error"]["code"] == expected


def test_no_implicit_mcp_grant_and_no_inline_inputs_on_any_bridge(tmp_path, monkeypatch):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("alice", "agent", password="Synthetic-Test-123")
    denied = ("@analysis", "@results", "analysis.*,remote.*", "*.list,*.files,workspace.*", "remote.check")
    for scope in denied:
        key = accounts.issue_mcp_key("alice", scope=scope)["key"]
        public = mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))
        assert not any(item.name.startswith("workspace__") for item in public)
        result = mcp_server.dispatch_tool(tmp_path, key, "workspace.files", TARGET)
        assert result["error"]["code"] == "scope_denied"

    def forbidden(*args, **kwargs):
        pytest.fail("No saved profile or transport should be used")

    monkeypatch.setattr(root_remote.RemoteAdapter, "get", forbidden)
    key = accounts.issue_mcp_key("alice", scope="workspace.build,workspace.inspect,workspace.save,workspace.submit")["key"]
    token = accounts.issue_local_session("alice", source="local", channel="cli")["token"]
    with TestClient(create_app(tmp_path)) as client:
        for command, fields, code in [
            ("build", {"revision": "0" * 64, "files": {"csv": PRIVATE}}, "invalid_inputs"),
            ("inspect", {"path": "../private.csv"}, "invalid_argument"),
            ("save", {"graph": '{"graph_id":"a","csv":"private"}'}, "invalid_graph"),
            ("build", {"revision": "0" * 64, "files": PRIVATE}, None),
            ("save", {"graph": "{}", "create_only": 1}, None),
            *(("submit", {"capsule": "cap_" + "0" * 64, "request_id": "one", "retain_forms": value}, None)
              for value in (0, 1, "true", "false", None, [], {})),
        ]:
            args = {**TARGET, **fields}
            result = mcp_server.dispatch_tool(tmp_path, key, "workspace." + command, args)
            assert result["error"]["code"] == (code or "invalid_arguments")
            assert PRIVATE not in json.dumps(result)
            response = client.post("/api/execute", headers={"Authorization": "Bearer " + token},
                                   json={"command": "workspace." + command, "args": args})
            assert response.status_code == (200 if code else 400)
            assert response.json()["error"]["code"] == (code or "invalid_argument")
            assert PRIVATE not in response.text
    for path in (tmp_path / "data").rglob("*.json"):
        assert PRIVATE.encode() not in path.read_bytes()


def test_submit_omits_disabled_audit_and_requires_exact_peer_confirmation(tmp_path, monkeypatch):
    adapter = root_remote.RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    profile = {"name": "lab", "channel": "ssh", "root_id": PIN, "account": "worker"}
    monkeypatch.setattr(adapter, "get", lambda name: profile)
    monkeypatch.setattr(adapter, "_session_for", lambda view: "synthetic-test-session")
    monkeypatch.setattr(adapter, "_verify_destination", lambda *args, **kwargs: None)
    args = {"capsule": "cap_" + "0" * 64, "request_id": "once"}
    receipt = {"capsule_id": args["capsule"], "run_id": "run_" + "f" * 32, "state": "queued"}
    sent = []

    def exchange(view, method, params, wait):
        assert method == "workspace.submit"
        sent.append(params["arguments"])
        return {"root_id": PIN, "account": "worker", "data": dict(receipt)}

    monkeypatch.setattr(adapter, "_exchange", exchange)
    audit = dict(args, retain_forms=True)
    off = dict(args, retain_forms=False)
    assert adapter.workspace("lab", "submit", args, **DEST) == receipt
    assert adapter.workspace("lab", "submit", off, **DEST) == receipt
    assert off["retain_forms"] is False and sent == [args, args]
    with pytest.raises(root_remote.RemoteError) as caught:
        adapter.workspace("lab", "submit", audit, **DEST)
    assert caught.value.code == "remote_protocol_error" and sent[-1] == audit
    receipt["retain_forms"] = True
    assert adapter.workspace("lab", "submit", audit, **DEST) == receipt
    with pytest.raises(root_remote.RemoteError) as caught:
        adapter.workspace("lab", "submit", off, **DEST)
    assert caught.value.code == "remote_protocol_error" and sent[-1] == args


def test_no_generic_dispatch_or_browser_and_loopback_fallback(tmp_path, monkeypatch):
    adapter = root_remote.RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")

    def forbidden(*args, **kwargs):
        pytest.fail("Wrong transport was invoked")

    monkeypatch.setattr(adapter, "_exchange", forbidden)
    for channel in ("loopback", "https", "vpn"):
        monkeypatch.setattr(adapter, "get", lambda name: {"name": name, "channel": channel})
        with pytest.raises(root_remote.RemoteError) as caught:
            adapter.workspace("lab", "files", {}, **DEST)
        assert caught.value.code == "remote_unsupported_channel"
    for channel in ("loopback", "ssh"):
        with pytest.raises(root_remote.RemoteError) as caught:
            adapter.execute({"channel": channel, "name": "lab"}, "workspace.files", {})
        assert caught.value.code == "remote_method_forbidden"


@pytest.mark.parametrize("change, code", [
    ("root", "remote_target_changed"), ("account", "remote_target_changed"),
    ("extra", "remote_protocol_error"), ("body", "remote_protocol_error"),
    ("error", "remote_protocol_error"), ("duplicate", "remote_unreachable"),
    ("exit", "remote_unreachable"), ("encoding", "remote_unreachable"),
])
def test_invalid_peer_responses_cannot_reach_the_caller(tmp_path, monkeypatch, change, code):
    adapter = root_remote.RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    profile = dict(name="lab", channel="ssh", ssh_host="lab.invalid", root_id=PIN,
                   account="worker", last_connected="2026-01-01", session_saved=True,
                   session_expires_at="2099-01-01T00:00:00Z")
    monkeypatch.setattr(adapter, "get", lambda name: profile)
    monkeypatch.setattr(adapter, "_session_for", lambda view: "synthetic-test-session")
    data = {"files": [], "directories": []}
    result = {"root_id": PIN, "account": "worker", "data": data}
    reply = {"ok": True, "result": result}
    if change in ("root", "account"):
        result["root_id" if change == "root" else "account"] = PRIVATE
    if change in ("extra", "body"):
        (result if change == "extra" else data)["raw"] = PRIVATE
    if change == "error":
        reply = {"ok": False, "error": {"code": PRIVATE, "message": PRIVATE, "details": PRIVATE}}

    def corrupt(command, *, input, **kwargs):
        if json.loads(input)["method"] == "root.info":
            raw = json.dumps({"ok": True, "result": {"root_id": PIN}}).encode()
            return subprocess.CompletedProcess(command, 0, raw, b"")
        raw = json.dumps(reply).encode()
        if change == "duplicate":
            raw = b'{"ok": false,' + raw[1:]
        if change == "encoding":
            raw = b"\xff" + raw
        return subprocess.CompletedProcess(command, int(change == "exit"), raw, PRIVATE.encode())

    monkeypatch.setattr(subprocess, "run", corrupt)
    with pytest.raises(root_remote.RemoteError) as caught:
        adapter.workspace("lab", "files", {}, **DEST)
    error = caught.value
    assert error.code == code and PRIVATE not in str(error) and error.details is None

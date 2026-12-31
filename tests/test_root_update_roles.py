"""Shared package authority and retired maintenance surfaces in docs/protocol/identity.md."""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
import socket
import ssl
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from operonsi import action_mcp, authorization, entry, mcp_server, release_update, root_cli
from operonsi import studio_bootstrap, studio_package, studio_update, url_cli, version
from operonsi.accounts import Accounts, AccountsError
from operonsi.lan_identity import ensure_identity
from operonsi.serve import create_gateway
from test_studio_analysis_live import _serve_studio
from test_studio_portable_package import _archive, PRODUCT

NAMES = ("owner", "manager", "member", "agent")
ADMINS = {"owner", "manager"}
COMMAND = "studio.package"
BASE = "/api/studio/update"


@pytest.fixture
def users(tmp_path, monkeypatch):
    for name in ("OPERONSI_ROOT", "OPERONSI_DATA", "OPERONSI_SECRETS", "OPERONSI_TICKET",
                 "OPERONSI_UPDATES", "OPERONSI_SMTP_HOST", "OPERONSI_MAIL_DOMAINS"):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "workspace"
    accounts = Accounts(root / "data", root / "secrets", execution_root=root)
    accounts.mint_bootstrap_token()
    first = accounts.bootstrap("owner")
    owner = first["account"]
    assert owner["role"] == "admin" and owner["is_owner"]
    passwords = {"owner": first["password"]}
    for name in NAMES[1:]:
        new = accounts.create(name, "agent" if name == "agent" else "user")
        assert new["account"]["role"] == "user" and not new["account"]["is_owner"]
        passwords[name] = new["password"]
    accounts.set_role(owner, "manager", "admin")
    return SimpleNamespace(root=root, accounts=accounts, owner=owner, passwords=passwords)


@pytest.mark.parametrize("role", ["owner", "admin"])
def test_cannot_create_a_privileged_account(users, role):
    with pytest.raises(AccountsError) as denial:
        users.accounts.create("extra", role, actor=users.owner)
    assert denial.value.code == "role_invalid" and not users.accounts.list(only="extra")


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("verb", ["apply", "rollback", "uninstall"])
def test_retired_local_cli_and_mcp_cannot_authorize_maintenance(users, name, verb, monkeypatch, record_property):
    accounts = users.accounts
    session = accounts.issue_local_session(name)["token"]
    key = accounts.issue_mcp_key(name, scope="@all")["key"]
    command = "root.uninstall" if verb == "uninstall" else "root.update"
    fields = {"yes" if verb == "uninstall" else verb: True}
    options = ["--yes" if verb == "uninstall" else "--" + verb]
    if verb == "apply":
        fields["installer"] = "@root/root-packages/test.zip"
        options.extend(["--installer", fields["installer"]])
    forbidden = Mock(side_effect=AssertionError("Retired installer was reached"))
    monkeypatch.setattr(release_update, "update", forbidden)
    monkeypatch.setattr(release_update, "rollback", forbidden)
    monkeypatch.setattr(root_cli.maintenance, "uninstall", forbidden)
    # Even a valid one-use approval for a different operation cannot reopen the command.
    ticket = accounts.issue_elevated(name, "account.create")["token"] if name in ADMINS else None
    for flags in ([], ["--ticket", ticket or "unavailable"]):
        argv = ["--root", str(users.root), "--json", "--token", session, *flags, *command.split("."), *options]
        out, err = io.StringIO(), io.StringIO()
        assert root_cli.main(argv, stdout=out, stderr=err) == root_cli.EXIT_USAGE
        assert not out.getvalue() and json.loads(err.getvalue())["error"]["code"] == "unknown_command"
    response = mcp_server.dispatch_tool(users.root, key, command, fields)
    assert response["error"]["code"] == "tool_unknown"
    forbidden.assert_not_called()
    ledger = accounts.list_elevated(name)
    assert len(ledger) == int(ticket is not None) and not any(row["used_at"] for row in ledger)
    record_property("root_maintenance", json.dumps({"account": name, "verb": verb, "dispatches": 0}))


@pytest.mark.parametrize("name", NAMES)
def test_historical_action_gates_still_require_exact_scope_and_live_role(users, name, monkeypatch):
    reads = ("diagnostic.updates_check", "update.check")
    changes = ("diagnostic.updates_apply", "update.apply", "update.download", "update.updates_download")
    execute = Mock(side_effect=lambda action, values, client: action.id)
    monkeypatch.setattr(action_mcp, "perform", execute)
    accounts = users.accounts
    key = accounts.issue_mcp_key(name, scope=",".join(reads + changes))
    client = SimpleNamespace(accounts=accounts, mcp_key=key["key"], scopes={"context", "edit", "plugins"})
    for action in reads + changes:
        assert mcp_server.dispatch_tool(users.root, key["key"], action, {})["error"]["code"] == "tool_unknown"
        result = action_mcp.handle_call(action, {}, client)
        if action in reads or name in ADMINS:
            assert result["result"] == action
        else:
            assert result["error"]["code"] == "permission_denied"
    assert execute.call_count == len(reads) + (len(changes) if name in ADMINS else 0)
    execute.reset_mock()
    accounts.revoke_mcp_key(key["key_id"])
    for token in (key["key"], accounts.issue_mcp_key(name, scope=COMMAND)["key"]):
        client.mcp_key = token
        for action in reads + changes:
            refused = action_mcp.handle_call(action, {}, client, account=users.owner)
            assert refused["error"]["code"] == "permission_denied"
    execute.assert_not_called()


@pytest.mark.parametrize("kind", ["update", "rollback", "uninstall"])
def test_root_maintenance_plan_and_action_mapping(kind):
    capability = "root.uninstall" if kind == "uninstall" else "root.upgrade"
    assert authorization.plan_capability("root-" + kind) == capability
    assert authorization.plan_capability(module="root", kind=kind) == capability
    assert authorization.action_capability("root." + kind) == capability
    assert authorization.cli_capability("root", "update" if kind == "rollback" else kind) == capability
    for role, grant in (("admin", True), ("admin", False), ("user", False), ("agent", False), ("owner", True)):
        account = {"role": role, "is_owner": grant, "status": "active"}
        expected = role == "admin" and kind != "uninstall"
        assert authorization.allows_capability(account, capability) is expected
        assert not authorization.allows_capability(dict(account, status="disabled"), capability)


@pytest.mark.parametrize("name", NAMES)
def test_internal_approvals_are_single_use_and_cannot_authorize_removal(users, name):
    accounts = users.accounts
    actor = accounts.list(only=name)[0]
    other = accounts.list(only="manager" if name == "owner" else "owner")[0]
    with pytest.raises(AccountsError) as refusal:
        accounts.issue_elevated(name, "root.uninstall")
    assert refusal.value.code == "permission_denied"
    generic = accounts.issue_elevated(name)["token"]
    for operation in ("root.uninstall", "root.update"):
        with pytest.raises(AccountsError) as denied:
            accounts.consume_elevated(generic, operation, root_actor=actor)
        assert denied.value.code == "elevated_purpose_mismatch"
    if name not in ADMINS:
        with pytest.raises(AccountsError) as refusal:
            accounts.issue_elevated(name, "root.update")
        assert refusal.value.code == "permission_denied"
        return
    ticket = accounts.issue_elevated(name, "root.update")["token"]
    for who in (other, dict(actor, created_at="different creation")):
        with pytest.raises(AccountsError) as denied:
            accounts.consume_elevated(ticket, "root.update", root_actor=who)
        assert denied.value.code == "elevated_purpose_mismatch"
    approved = accounts.consume_elevated(ticket, "root.update", root_actor=actor)
    assert approved["username"] == name and approved["purpose"] == "root.update"
    with pytest.raises(AccountsError) as replay:
        accounts.consume_elevated(ticket, "root.update", root_actor=actor)
    assert replay.value.code == "elevated_used"


def _auth(token):
    return {"Authorization": "Bearer " + token}


def _login(site, name):
    body = {"account": name, "password": site.passwords[name]}
    return site.web.post("/api/auth/login", json=body).raise_for_status().json()["token"]


def _api(site, key, command=COMMAND, **args):
    return site.web.post("/api/execute", headers=_auth(key), json={"command": command, "args": args})


def _cli(site, session, command, *, username=None, **args):
    auth = ["--user", username, "--password-stdin"] if username else ["--session-stdin"]
    secret = site.passwords[username] if username else session
    flags = ["--url", site.url, "--ca-file", str(site.ca), *auth,
             *command.split("."), "--args", json.dumps(args)]
    out, err = io.StringIO(), io.StringIO()
    with pytest.MonkeyPatch.context() as patch, redirect_stdout(out), redirect_stderr(err):
        patch.setattr("sys.stdin", io.StringIO(secret + "\n"))
        code = entry.main(flags)
    reply = json.loads((err if code else out).getvalue())
    assert code == (3 if "error" in reply else 0)
    return reply


def _mcp(site, key, command=COMMAND, **args):
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": command.replace(".", "__"), "arguments": args}}
    headers = dict(_auth(key), Accept="application/json, text/event-stream")
    response = site.web.post("/mcp", json=rpc, headers=headers).raise_for_status()
    data, = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
    result = json.loads(data)["result"]
    value = json.loads(result["content"][0]["text"])
    assert result["isError"] == ("error" in value)
    return value


def _settled(site):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        result = site.controller.status(site.controller.actor)
        if result["state"] not in ("uploading", "verifying", "switching"):
            return result
        time.sleep(.01)
    pytest.fail("Update did not settle")


@pytest.fixture
def site(tmp_path, users, monkeypatch):
    """Verify real package bytes on a private HTTPS listener. Never run the synthetic interpreter."""
    cert, private, users.ca = ensure_identity(users.root, ["127.0.0.1"])
    archive = _archive(tmp_path)
    users.path = "@root/root-packages/" + archive.name
    users.shared = users.accounts.data_root / "root-workspace/root-packages" / archive.name
    users.shared.write_bytes(archive.read_bytes())
    users.confirm = {"tag": "studio-v" + PRODUCT, "sha256": sha256(archive.read_bytes()).hexdigest()}
    worker = SimpleNamespace(process=SimpleNamespace(poll=lambda: None), control=AsyncMock(), drain=AsyncMock())
    users.worker = worker
    users.start = AsyncMock(return_value=worker)
    users.probe = Mock()
    monkeypatch.setattr(studio_package, "verify", users.probe)
    monkeypatch.setattr(studio_update.StudioWorker, "start", users.start)
    monkeypatch.setattr(studio_update, "official_client", Mock(side_effect=AssertionError("Network update")))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        users.url = f"https://127.0.0.1:{listener.getsockname()[1]}"
        app = create_gateway(users.root, allow_configured_mcp=True, advertised_endpoint=users.url + "/mcp")
        users.controller = controller = app.state.studio_update
        controller.folder = controller.selected = tmp_path
        controller.config = {"root": str(users.root)}
        with _serve_studio(app, listener, ssl_certfile=cert, ssl_keyfile=private), \
                httpx.Client(base_url=users.url, verify=ssl.create_default_context(cafile=str(users.ca)),
                             trust_env=False, timeout=15) as web:
            users.web = web
            yield users
    assert not (tmp_path / "executed").exists()
    studio_update.official_client.assert_not_called()


@pytest.mark.parametrize("name", NAMES)
def test_https_catalog_cli_api_mcp_and_studio_enforce_the_same_authority(site, name):
    session = _login(site, name)
    api = site.accounts.issue_api_key(name, scope="@all")["key"]
    mcp = site.accounts.issue_mcp_key(name, scope="@all")["key"]
    catalog = site.web.get("/api/catalog", headers=_auth(session)).raise_for_status().json()
    ids = {row["id"] for row in catalog["commands"]}
    assert (COMMAND in ids) == (name in ADMINS)
    for operation in ("root.update", "root.uninstall"):
        assert operation not in ids
        assert _cli(site, session, operation)["error"]["code"] == "unknown_command"
        assert _api(site, api, operation).status_code == 404
        assert _mcp(site, mcp, operation)["error"]["code"] == "tool_unknown"
        body = {"purpose": operation, "password": site.passwords[name]}
        assert site.web.post("/api/elevated", headers=_auth(session), json=body).status_code == 403
    assert not site.accounts.list_elevated(name)
    if name in ADMINS:
        assert site.web.get(BASE, headers=_auth(session)).json()["state"] == "idle"
        assert _api(site, api, action="status").json()["result"]["state"] == "idle"
        assert _cli(site, session, COMMAND, action="status")["result"]["state"] == "idle"
        assert _mcp(site, mcp, action="status")["state"] == "idle"
    else:
        for action, fields in (("status", {}), ("import", {"path": site.path}),
                               ("install", {"confirmation": site.confirm})):
            reply = _api(site, api, action=action, **fields)
            assert reply.status_code == 403 and reply.json()["error"]["code"] == "permission_denied"
            assert _cli(site, session, COMMAND, action=action, **fields)["error"]["code"] == "permission_denied"
            assert _mcp(site, mcp, action=action, **fields)["error"]["code"] == "permission_denied"
            studio = (site.web.get(BASE, headers=_auth(session)) if action == "status" else
                      site.web.post(BASE + "/" + action, headers=_auth(session), json=fields))
            assert studio.status_code == 403
            assert site.path not in studio.text
    assert site.controller.package is None
    site.start.assert_not_awaited()


@pytest.mark.parametrize("name", ["owner", "manager"])
def test_administrators_can_review_only_their_own_confirmed_shared_update(site, name, record_property):
    session = _login(site, name)
    api = site.accounts.issue_api_key(name, scope=COMMAND)["key"]
    mcp = site.accounts.issue_mcp_key(name, scope=COMMAND)["key"]
    other = _login(site, "owner" if name == "manager" else "manager")
    reply = _cli(site, session, COMMAND, action="import", path=site.path)
    assert reply["ok"] and _settled(site)["state"] == "available"
    review = _mcp(site, mcp, action="status")
    assert review["origin"] == site.path and review["source"] == "shared"
    assert {key: review[key] for key in site.confirm} == site.confirm
    hidden = site.web.get(BASE, headers=_auth(other)).json()
    assert hidden["state"] == "another_account" and not {"sha256", "origin", "filename"}.intersection(hidden)
    assert site.web.post(BASE + "/install", headers=_auth(other), json=site.confirm).status_code == 409
    for invalid in ({}, dict(site.confirm, tag="studio-v0.0.1"), dict(site.confirm, sha256="0" * 64)):
        assert site.web.post(BASE + "/install", headers=_auth(session), json=invalid).status_code == 409
    site.start.assert_not_awaited()
    started = _api(site, api, action="install", confirmation=site.confirm)
    assert started.raise_for_status().json()["result"]["state"] == "switching"
    assert _settled(site)["state"] == "updated"
    site.probe.assert_called_once()
    site.start.assert_awaited_once()
    site.worker.control.assert_awaited_once_with("activate")
    assert studio_bootstrap.active(site.root.parent) == site.controller.selected != site.root.parent
    assert site.controller.product == PRODUCT
    assert site.web.post(BASE + "/install", headers=_auth(session), json=site.confirm).status_code == 409
    record_property("shared_update", json.dumps({"name": name, "origin": site.path, "candidate_simulated": True}))


@pytest.mark.parametrize("rollback", [False, True])
def test_one_command_login_stays_valid_until_update_decision_then_logs_out(site, rollback):
    api = site.accounts.issue_api_key("manager", scope=COMMAND)["key"]
    assert _api(site, api, action="import", path=site.path).is_success
    assert _settled(site)["state"] == "available"
    assert not site.accounts._load_sessions()["sessions"]
    if rollback:
        site.worker.control.side_effect = RuntimeError("activation failed")
    reply = _cli(site, None, COMMAND, username="manager", action="install", confirmation=site.confirm)
    assert not site.accounts._load_sessions()["sessions"]
    site.start.assert_awaited_once()
    site.worker.control.assert_awaited_once_with("activate")
    if rollback:
        assert reply["ok"] is False and reply["error"]["state"] == "rolled_back"
        assert _settled(site)["state"] == "rolled_back"
        assert studio_bootstrap.active(site.root.parent) == site.root.parent
    else:
        assert reply["ok"] and reply["result"]["state"] == "updated"
        assert reply["result"]["installed"] == PRODUCT and reply["result"]["tag"] == site.confirm["tag"]
        assert studio_bootstrap.active(site.root.parent) == site.controller.selected != site.root.parent


def test_cli_install_does_not_manage_an_explicit_login(site):
    session = _login(site, "manager")
    assert _cli(site, session, COMMAND, action="import", path=site.path)["ok"]
    assert _settled(site)["state"] == "available"
    reply = _cli(site, session, COMMAND, action="install", confirmation=site.confirm)
    assert reply["result"]["state"] == "switching"
    assert _settled(site)["state"] == "updated"
    assert _cli(site, session, COMMAND, action="status")["result"]["installed"] == PRODUCT
    site.start.assert_awaited_once()


@pytest.mark.parametrize("scenario,expected", [
    ("deadline", "update_timeout"), ("read_timeout", "update_timeout"),
    ("disconnect", "disconnected"), ("expired", "invalid_token"),
    ("wrong_tag", "update_unconfirmed"), ("wrong_version", "update_unconfirmed"),
    ("incomplete", "update_unconfirmed"), ("bad_json", "client_error"),
])
def test_cli_update_does_not_retry_install_or_assume_success(monkeypatch, capsys, scenario, expected):
    tag = "studio-v" + PRODUCT
    args = {"action": "install", "confirmation": {"tag": tag, "sha256": "0" * 64}}
    calls = []
    clock = SimpleNamespace(now=0.0)

    def handle(request):
        assert request.method == "POST"
        if request.url.path == "/api/auth/login":
            calls.append("login")
            return httpx.Response(200, json={"ok": True, "token": "v1.temporary"})
        assert request.headers["Authorization"] == "Bearer v1.temporary"
        if request.url.path == "/api/auth/logout":
            calls.append("logout")
            return httpx.Response(200, json={"ok": True})
        assert request.url.path == "/api/execute"
        body = json.loads(request.content)
        calls.append(body["args"]["action"])
        switching = {"ok": True, "result": {"state": "switching", "tag": tag}}
        if len(calls) == 2:
            assert body == {"command": COMMAND, "args": args}
            return httpx.Response(200, json=switching)
        assert len(calls) == 3 and body == {"command": COMMAND, "args": {"action": "status"}}
        if scenario == "deadline":
            assert 0 < request.extensions["timeout"]["read"] <= .25
            return httpx.Response(200, json=switching)
        if scenario == "read_timeout":
            raise httpx.ReadTimeout("timeout", request=request)
        if scenario == "disconnect":
            raise httpx.ReadError("disconnected", request=request)
        if scenario == "expired":
            return httpx.Response(401, json={"ok": False, "error": {"code": "invalid_token"}})
        if scenario == "bad_json":
            return httpx.Response(200, content=b"not JSON")
        result = {"state": "updated", "tag": tag, "installed": PRODUCT}
        if scenario == "wrong_tag":
            result.update(tag="studio-v5.0.0", installed="5.0.0")
        elif scenario == "wrong_version":
            result.update(installed=version.PRODUCT)
        else:
            result = None
        return httpx.Response(200, json={"ok": True, "result": result})

    url = "https://127.0.0.1:12345"
    client = httpx.Client(base_url=url, transport=httpx.MockTransport(handle))
    monkeypatch.setattr(url_cli.httpx, "Client", lambda **kwargs: client)
    monkeypatch.setattr(url_cli, "_UPDATE_TIMEOUT", .75)
    monkeypatch.setattr(url_cli, "monotonic", lambda: clock.now)
    monkeypatch.setattr(url_cli, "sleep", lambda seconds: setattr(clock, "now", clock.now + seconds))
    monkeypatch.setattr("sys.stdin", io.StringIO("password\n"))
    code = url_cli.main(["--url", url, "--user", "manager", "--password-stdin",
                         "studio", "package", "--args", json.dumps(args)])
    captured = capsys.readouterr()
    assert code == (2 if expected == "client_error" else 3) and not captured.out
    assert json.loads(captured.err)["error"]["code"] == expected
    assert calls == ["login", "install", "status", "logout"]


@pytest.mark.parametrize("change", ["demotion", "disabled", "recreated", "revocation", "replaced"])
def test_commit_rechecks_authority_and_shared_bytes_after_candidate_start(site, change):
    accounts = site.accounts
    manager = accounts.list(only="manager")[0]
    api = accounts.issue_api_key("manager", scope=COMMAND)
    assert _api(site, api["key"], action="import", path=site.path).is_success
    assert _settled(site)["state"] == "available"

    async def change_while_starting(*_):
        if change == "demotion":
            accounts.set_role(site.owner, "manager", "user")
        elif change == "disabled":
            accounts.disable("manager", actor=site.owner, created_at=manager["created_at"])
        elif change == "recreated":
            accounts.delete("manager", actor=site.owner, created_at=manager["created_at"])
            fresh = accounts.create("manager")["account"]
            assert fresh["created_at"] != manager["created_at"]
            accounts.set_role(site.owner, "manager", "admin")
        elif change == "revocation":
            accounts.revoke_mcp_key(api["key_id"], kind="api")
        else:
            site.shared.write_bytes(b"replacement")
        return site.worker

    site.start.side_effect = change_while_starting
    response = _api(site, api["key"], action="install", confirmation=site.confirm)
    assert response.raise_for_status().json()["result"]["state"] == "switching"
    assert _settled(site)["state"] == "rolled_back"
    site.start.assert_awaited_once()
    site.worker.control.assert_not_awaited()
    site.worker.drain.assert_awaited_once()
    assert studio_bootstrap.active(site.root.parent) == site.root.parent
    assert site.controller.product == version.PRODUCT and site.controller.worker is None
    assert site.controller.queue_enabled.is_set() and not site.controller.queue_stop.is_set()
    assert site.web.get("/ready").is_success


def test_admin_key_scope_and_typed_paths_are_checked_before_inspection(site):
    limited = site.accounts.issue_api_key("manager", scope="asset.inventory")["key"]
    limited_mcp = site.accounts.issue_mcp_key("manager", scope="asset.inventory")["key"]
    allowed = site.accounts.issue_api_key("manager", scope=COMMAND)["key"]
    assert _api(site, limited, action="import", path=site.path).status_code == 403
    assert _mcp(site, limited_mcp, action="import", path=site.path)["error"]["code"] == "scope_denied"
    personal = Accounts.workspace_directory(site.accounts.data_root, "manager") / "data" / site.shared.name
    personal.write_bytes(site.shared.read_bytes())
    wrong = site.shared.parent.parent / "operator-packages" / site.shared.name
    wrong.write_bytes(site.shared.read_bytes())
    for path, status in (("~/data/" + personal.name, 403), ("@root/operator-packages/" + wrong.name, 403),
                         (str(site.shared), 400), ("https://example.invalid/" + site.shared.name, 400),
                         (site.path + ".txt", 400)):
        response = _api(site, allowed, action="import", path=path)
        assert response.status_code == status and str(site.root) not in response.text
    assert site.controller.package is None and site.controller.status()["state"] == "idle"
    site.probe.assert_not_called()
    site.start.assert_not_awaited()

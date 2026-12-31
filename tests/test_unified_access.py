"""Unified URL authority and transfer checks under docs/protocol/remote-connection.md."""

import asyncio
import hashlib
import io
import json
import os
import socket
import ssl
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from operonsi import entry, url_transfer
from operonsi.accounts import Accounts, AccountsError
from operonsi.file_browse import PERSONAL, SHARED
from operonsi.serve import create_gateway
from test_studio_analysis_live import _serve_studio, live_studio, studio_chrome


PASSWORD = "Owner-URL-12345"


class Site:
    def __init__(self, root, url, client, accounts):
        self.root = root
        self.url = url
        self.client = client
        self.accounts = accounts

    def cli(self, argv, secret=PASSWORD, *, error=None, process=False):
        options = ["--url", self.url, "--ca-file", str(self.root / "data/OperonSI-Trust.cer"), "--user", "chief", "--password-stdin", *argv]
        if process:
            # Match the portable launcher's UTF-8 pipes, including on Windows.
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "operonsi", *options],
                                    input=secret + "\n", capture_output=True, encoding="utf-8", timeout=30,
                                    cwd=Path(__file__).resolve().parents[1])
            code, reply, failure = result.returncode, result.stdout, result.stderr
        else:
            out, err = io.StringIO(), io.StringIO()
            with patch("sys.stdin", io.StringIO(secret + "\n")), redirect_stdout(out), redirect_stderr(err):
                code = entry.main(options)
            reply, failure = out.getvalue(), err.getvalue()
        if error:
            assert code != 0 and json.loads(failure)["error"]["code"] == error, failure
            return
        assert code == 0, failure
        return json.loads(reply)

    def api(self, key, command, *, status=200, args=None, **fields):
        response = self.client.post("/api/execute", headers={"Authorization": "Bearer " + key},
                                    json={"command": command, "args": args or {}, **fields})
        assert response.status_code == status, response.text
        return response.json()

    def approve(self, command):
        return self.cli(["approve", "--purpose", command], PASSWORD + "\n" + PASSWORD)["ticket"]

    def tool(self, key, tool=None, **args):
        async def request():
            async with httpx.AsyncClient(headers={"Authorization": "Bearer " + key}, trust_env=False,
                    verify=ssl.create_default_context(cafile=str(self.root / "data/OperonSI-Trust.cer"))) as client:
                async with streamable_http_client(self.url + "/mcp", http_client=client) as (read, write, _):
                    async with ClientSession(read, write) as mcp:
                        await mcp.initialize()
                        if not tool:
                            return {item.name: item.inputSchema for item in (await mcp.list_tools()).tools}
                        result = await mcp.call_tool(tool, args)
                        body = json.loads(result.content[0].text)
                        assert result.isError == bool(body.get("error"))
                        return body
        return asyncio.run(request())


@pytest.fixture
def site(tmp_path):
    root = tmp_path / "instance"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    first = accounts.bootstrap("chief")
    accounts.change_password("chief", first["password"], PASSWORD)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"https://127.0.0.1:{listener.getsockname()[1]}"
        app = create_gateway(root, allow_configured_mcp=True, advertised_endpoint=url + "/mcp")
        from operonsi.lan_identity import ensure_identity
        cert, key, trust = ensure_identity(root, ["127.0.0.1"])
        with _serve_studio(app, listener, ssl_certfile=cert, ssl_keyfile=key), httpx.Client(
                base_url=url, trust_env=False, verify=ssl.create_default_context(cafile=str(trust))) as client:
            yield Site(root, url, client, accounts)


def test_create_and_review_account_scopes_and_revoke(site):
    session = site.cli(["login"], process=True)["token"]
    keys = {}
    for kind in ("api", "mcp"):
        issued = site.api(session, kind + "-token.issue", args={"name": "Lifetime test", "scope": "@all"})["result"]
        keys[kind] = issued["key"]
        assert issued["name"] == "Lifetime test"
        if kind == "mcp":
            assert issued["mcp_config"]["mcpServers"]["operonsi"]["url"] == site.url + "/mcp"
    api, mcp = keys["api"], keys["mcp"]
    assert site.api(mcp, "analysis.list", status=401)
    for secret in (api, session):
        assert site.client.post("/mcp", json={}, headers={"Authorization": "Bearer " + secret}).status_code == 401
    assert site.api(api, "account.create", status=403, args={"name": "alice"})["error"]["code"] == "ticket_required"
    for name in ("api-token.issue", "mcp-token.issue", "account.password"):
        site.api(api, name, status=403)
    tools = site.tool(mcp)
    assert "account__create" in tools
    assert {"asset__remove", "account__create", "library_installer__uninstall"} <= tools.keys()
    for name in ("asset__remove", "account__create", "library_installer__uninstall"):
        assert "ticket" in tools[name]["required"]
        assert site.tool(mcp, name)["error"]["code"] == "ticket_required"
    assert not site.accounts.list_elevated()
    assert not {"account__bootstrap", "api_token__issue", "mcp_token__issue", "elevated__issue",
                "analysis__build", "analysis__import_csv", "analysis__delegate", "library_installer__install"} & tools.keys()
    ticket = site.approve("account.create")
    created = site.tool(mcp, "account__create", name="alice", ticket=ticket)
    assert created["account"]["role"] == "user" and not created["account"]["is_owner"]
    assert site.api(api, "account.create", ticket=ticket, status=403,
                    args={"name": "other"})["error"]["code"] == "elevated_used"
    assert not site.accounts.list(only="other")
    for folder in PERSONAL:
        assert (site.root / "data/workspaces/alice" / folder).is_dir()
    for folder in SHARED:
        assert (site.root / "data/root-workspace" / folder).is_dir()
    assert site.api(api, "analysis.list")["result"] == site.tool(mcp, "analysis__list")
    for kind, key in keys.items():
        result = site.api(session, kind + "-token.revoke", args={"key_id": key.split(".")[1]})
        assert result["result"]["revoked"]
    site.api(api, "analysis.list", status=401)
    assert site.client.post("/mcp", json={}, headers={"Authorization": "Bearer " + mcp}).status_code == 401
    assert site.accounts.verify(session)["is_owner"]
    assert not any(secret in site.accounts.audit_path.read_text() for secret in (*keys.values(), ticket, session, PASSWORD))


def test_directories_block_creation_without_granting_login(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    shared = tmp_path / "data/root-workspace"
    shared.mkdir()
    conflict = shared / "operator-packages"
    conflict.write_text("keep")
    with pytest.raises(AccountsError):
        accounts.bootstrap("chief")
    assert conflict.read_text() == "keep" and accounts.bootstrap_present() and not accounts.list()
    conflict.unlink()
    accounts.bootstrap("chief")
    personal = tmp_path / "data/workspaces/alice"
    personal.mkdir()
    (personal / "data").write_text("unchanged")
    with pytest.raises(AccountsError):
        accounts.create("alice")
    assert not accounts.list(only="alice")
    assert (personal / "data").read_text() == "unchanged"


def test_cli_block_resume_and_verified_local_delivery(site, tmp_path, monkeypatch):
    data = os.urandom(680123)
    source = tmp_path / "备料.bin"
    source.write_bytes(data)
    remote = site.root / "data/workspaces/chief/data" / source.name
    target = tmp_path / "copy.bin"
    path = "~/data/" + source.name
    args = ["upload", "--from", str(source), "--to", "~/data"]
    get = ["download", "--from", path, "--to", str(target)]

    def disconnect(count, function):
        assert count > 2
        function(1)
        function(0)
        raise httpx.ReadError("transfer interrupted")

    with monkeypatch.context() as context:
        context.setattr(url_transfer, "_blocks", disconnect)
        site.cli(args, error="disconnected")
    assert not remote.exists()
    upload = site.cli(args, process=True)
    assert upload["sha256"] == hashlib.sha256(data).hexdigest() and remote.read_bytes() == data
    with monkeypatch.context() as context:
        context.setattr(url_transfer, "_blocks", disconnect)
        site.cli(get, error="disconnected")
    assert not target.exists()
    partial, = tmp_path.glob(".operonsi-*.part")
    with partial.open("r+b") as stream:
        stream.write(bytes([data[0] ^ 255]))
    assert site.cli(get, process=True) == upload
    assert target.read_bytes() == data and not partial.exists()
    limits, = site.cli(["account", "storage"])["result"]["accounts"]
    assert limits["uploaded_bytes"] == len(data)
    assert limits["downloaded_bytes"] == len(data) + 65536
    site.cli(get, error="client_error")
    assert target.read_bytes() == data


def test_modified_upload_never_commits(site, tmp_path, monkeypatch):
    source = tmp_path / "changing.bin"
    source.write_bytes(os.urandom(160000))
    def change(count, function):
        function(0)
        source.write_bytes(b"changed")
        function(1)
    monkeypatch.setattr(url_transfer, "_blocks", change)
    site.cli(["upload", "--from", str(source), "--to", "~/data/"], error="client_error")
    assert not (site.root / "data/workspaces/chief/data" / source.name).exists()
    assert not list((site.root / "data/accounts/storage").glob("*/transfers/*/info.json"))


TRANSFER_SCENARIO = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const page = q('#page-workspace');
  win.location.hash = '#/workspace';
  const idle = () => !page.hasAttribute('aria-busy');
  await wait('workspace ready', () => !page.hidden && page.querySelector('tbody .ws-dir') && idle());
  const original = win.fetch.bind(win);
  let uploads=0, downloads=0, starts=0, cancels=0, finished=0, drop=true, hold=false;
  const calls = new Set();
  win.fetch = async (url, options={}) => {
    const body = url === '/api/execute' ? JSON.parse(options.body) : {};
    if (body.command === 'transfer.start') starts++;
    if (body.command === 'transfer.cancel') cancels++;
    if (body.command === 'transfer.finish') finished++;
    if (body.command === 'transfer.put') {
      if (hold) {
        await new Promise(resolve => options.signal.addEventListener('abort',resolve,{once:true}));
        throw new win.DOMException('Aborted','AbortError');
      }
      uploads++;
      if (body.args.index === 4 && drop) {
        drop = false;
        throw new win.TypeError('interrupted');
      }
      calls.add(body.args.index);
    }
    if (body.command === 'transfer.get') downloads++;
    return original(url,options);
  };
  const data = new Uint8Array(2097208);
  for (let i=0; i<data.length; i++) data[i] = i % 251;
  const put = name => {
    const dataTransfer = new win.DataTransfer();
    dataTransfer.items.add(new win.File([data],name));
    page.dispatchEvent(new win.DragEvent('drop', {bubbles:true,dataTransfer}));
  };
  put('browser-test.bin');
  await wait('resume after interruption',()=>idle() && !q('[data-retry-transfer]').hidden);
  check(!page.querySelector('tbody').textContent.includes('browser-test.bin'), 'no partial');
  q('[data-retry-transfer]').click();
  await wait('published',()=>idle() && page.querySelector('tbody').textContent.includes('browser-test.bin'));
  const row = [...page.querySelectorAll('tbody tr')].find(item=>item.textContent.includes('browser-test.bin'));
  const download = [...row.querySelectorAll('button')].find(b=>/下载|Download/.test(b.textContent));
  check(download, 'download control');
  download.click();
  await wait('verified download',()=>idle() && finished === 2);
  hold = true;
  put('cancel-me.bin');
  await wait('in progress',()=>!idle() && starts===4 && q('[data-progress]').hasAttribute("value"));
  q('[data-stop-transfer]').click();
  await wait('cancelled',()=>idle() && cancels === 1 && q('[data-transfer]').hidden);
  check(!page.querySelector('tbody').textContent.includes('cancel-me.bin'),'cancelled file not published');
  await observe({starts,uploads,downloads,cancels,finished,unique:calls.size});
"""


@pytest.mark.parametrize("live_studio", [TRANSFER_SCENARIO], ids=["transfer"], indirect=True)
def test_studio_resume_cancel_and_download(live_studio, tmp_path, record_property):
    observed, _, accounts, _ = live_studio
    result = observed.get(timeout=60)
    assert "error" not in result, result
    record_property("browser_transfers", json.dumps(result))
    assert result["starts"] == 4 and result["finished"] == 2 and result["cancels"] == 1
    assert result["downloads"] == result["unique"] == 33
    assert result["uploads"] >= result["unique"] + 1
    expected = (bytes(range(251)) * 9000)[:2097208]
    workspace = accounts.workspace_directory(accounts.data_root, "alice")
    assert (workspace / "browser-test.bin").read_bytes() == expected
    assert not (workspace / "cancel-me.bin").exists()
    download = tmp_path / "Downloads/browser-test.bin"
    deadline = time.monotonic() + 15
    while not download.is_file() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert download.read_bytes() == expected
    assert not list((accounts.data_root / "accounts/storage").glob("*/transfers/*/info.json"))


def test_role_changes_and_transfer_are_immediate_on_both_credential_types(site):
    primary = site.accounts.issue_api_key("chief", scope="@all")["key"]
    created = site.accounts.create("second", password="Second-Test-12345")["account"]
    target = {"name": "second", "created_at": created["created_at"]}
    delegated = site.accounts.issue_mcp_key("second", scope="@all")["key"]
    secondary = site.accounts.issue_api_key("second", scope="@all")["key"]
    assert "account__create" not in site.tool(delegated)
    site.api(secondary, "account.create", status=403, args={"name": "unauthorized"})
    site.api(primary, "account.set-role", args={**target, "role": "admin"}, ticket=site.approve("account.set-role"))
    tools = site.tool(delegated)
    assert "account__create" in tools and "account__transfer_owner" not in tools
    ticket = site.approve("account.create")
    site.api(secondary, "account.create", status=403, ticket=ticket, args={"name": "unauthorized"})
    assert not site.accounts.list(only="unauthorized")
    granted = site.api(primary, "account.transfer-owner", args=target, ticket=site.approve("account.transfer-owner"))
    assert granted["result"]["account"]["is_owner"]
    assert "account__transfer_owner" in site.tool(delegated)
    site.api(primary, "account.set-role", status=403, args={**target, "role": "user"})
    former = site.accounts.list(only="chief")[0]
    session = site.client.post("/api/auth/login", json={"account": "second", "password": "Second-Test-12345"})
    approval = site.client.post("/api/elevated", headers={"Authorization": "Bearer " + session.json()["token"]},
                                json={"purpose": "account.set-role", "password": "Second-Test-12345"})
    site.api(secondary, "account.set-role", ticket=approval.raise_for_status().json()["ticket"],
             args={"name": "chief", "created_at": former["created_at"], "role": "user"})
    site.api(primary, "account.create", status=403, args={"name": "unauthorized"})
    assert [row["username"] for row in site.accounts.list() if row["is_owner"]] == ["second"]
    assert site.api(primary, "analysis.list")["ok"]


def test_mail_workspace_and_receipt_scopes_cover_actual_payload(site):
    names = ("workspace.save-graph", "workspace.save-capsule", "workspace.receipt", "capsule.extract",
             "mail.review", "mail.save", "mail.submit")
    limited = ",".join((*names, "mail.send", "mail.draft", "canvas.list"))
    api = site.accounts.issue_api_key("chief", scope=limited)["key"]
    mcp = site.accounts.issue_mcp_key("chief", scope=limited)["key"]
    names_seen = site.tool(mcp)
    assert {"mail__draft", "mail__send", "canvas__list"} <= names_seen.keys()
    for name in names:
        assert name.replace(".", "__").replace("-", "_") not in names_seen
        assert site.api(api, name, status=403)["error"]["code"] == "permission_denied"
    site.api(api, "canvas.create", status=403, args={"request_id": "a" * 32})
    recipient = site.accounts.create("reader")["account"]
    args = {"to": "reader", "created_at": recipient["created_at"], "subject": "Question", "body": "Review this."}
    (site.root / "data/workspaces/chief/data/file.txt").write_text("request")
    files = {**args, "attachments": ["~/data/file.txt"]}
    for action in ("draft", "send"):
        assert site.api(api, "mail." + action, status=403, args=files)["error"]["code"] == "permission_denied"
        assert site.tool(mcp, "mail__" + action, **files)["error"]["code"] == "scope_denied"
    assert site.tool(mcp, "mail__send", **args)["sender"] == "chief"
    scoped = site.accounts.issue_api_key("chief", scope="mail.draft,mail.read,mail.submit,mail.send,workspace.download")["key"]
    draft = site.api(scoped, "mail.draft", args=files)["result"]["message"]
    no_download = site.accounts.issue_api_key("chief", scope="mail.submit,mail.read,mail.send")["key"]
    site.api(no_download, "mail.submit", args={"message": draft}, status=403)
    assert site.api(scoped, "mail.submit", args={"message": draft})["result"]["attachments"][0]["name"] == "file.txt"
    full = site.accounts.issue_api_key("chief", scope="@all")["key"]
    for cmd in ("mail.bind", "mail.verify", "mail.unbind"):
        site.api(full, cmd, status=403)


def test_graph_delivery_counts_bytes_and_import_requires_workspace(site):
    api = site.accounts.issue_api_key("chief", scope="@all")["key"]
    mcp = site.accounts.issue_mcp_key("chief", scope="@all")["key"]
    graph = site.api(api, "analysis.discover")["result"]["example"]["graph"]
    args = {"graph": json.dumps(graph)}
    result = site.api(api, "analysis.export-graph", args=args)["result"]
    assert result == site.tool(mcp, "analysis__export_graph", **args)
    assert result == site.cli(["analysis", "export-graph", "--args", json.dumps(args)])["result"]
    path = "~/graphs/review.opgraph"
    site.api(api, "workspace.save-graph", args={**args, "path": path})
    info, = site.cli(["account", "storage"])["result"]["accounts"]
    assert info["downloaded_bytes"] == 3 * len(result["document"].encode())
    assert info["uploaded_bytes"] == 0
    imported = site.api(api, "analysis.import-graph", source_path=path)["result"]
    assert imported == site.tool(mcp, "analysis__import_graph", source_path=path)
    assert imported == site.cli(["analysis", "import-graph", "--source-path", path])["result"]
    site.api(api, "analysis.import-graph", status=400, args={"document": result["document"]})
    assert "error" in site.tool(mcp, "analysis__import_graph", document=result["document"])
    headers = {"Authorization": "Bearer " + api}
    assert site.client.get("/api/catalog", headers=headers).headers["cache-control"] == "no-store"
    for cmd in ("asset.resolve", "library-installer.deploy-assets"):
        assert site.api(api, cmd, status=404)["error"]["code"] == "unknown_command"
    for route in ("/api/tasks", "/api/mcp-service"):
        assert site.client.post(route, headers=headers, json={}).status_code == 405
    with pytest.raises(ValueError):
        create_gateway(site.root, mcp_token=mcp)


API_ACCOUNT_SCENARIO = r"""
  const q = sel => doc.querySelector(sel), win=doc.defaultView;
  await workspacePage('profile');
  await wait('keys ready',()=>!q('#token-issue-form').hidden && q('#token-account').value==='alice');
  q('#token-kind').value='api';
  q('#token-name').value='browser';
  q('#token-issue').click();
  const config = q('#token-client-config-text');
  await wait('API key issued',()=>config.textContent && q('#token-rows button[data-revoke]'));
  const access=JSON.parse(config.textContent);
  check(access.url===doc.location.origin + '/api/execute' && !access.mcpServers, 'one API service URL');
  const use = () => win.fetch(access.url,{method:'POST', headers:{...access.headers,'Content-Type':'application/json'},
                                                   body:JSON.stringify({command:'analysis.list',args:{}})});
  check((await use()).ok && q('#token-rows').textContent.includes('browser'), 'named credential works');
  win.confirm=()=>true;
  q('#token-rows button[data-revoke]').click();
  check(!config.textContent && q('#token-client-config').hidden, 'clear private configuration immediately');
  await wait('key revoked',()=>!q('#token-rows button[data-revoke]'));
  check((await use()).status===401, 'immediate revocation');
  await logout();
  await login('Owner', true);
  await workspacePage('accounts');
  const action = name => q('[data-account-action="'+name+'"][data-account-name="reviewer"]');
  const answer = async (type,value) => {
    const field = q('#credential-input');
    await wait('visible ' + type,()=>q('#credential-dialog').open && field.type===type);
    if(type==='password') check(q('#credential-detail').textContent.includes('reviewer'), 'specific target');
    field.value=value;
    q('#credential-form').requestSubmit();
    check(!field.value, 'prompt cleared');
  };
  await wait('create enabled',()=>!q('#create-account').hidden && q('#account-rows tr'));
  q('#create-account').click();
  await answer('text','reviewer');
  await answer('password','Owner-Test-12345');
  await wait('new account',()=>action('set-role'));
  check(!action('transfer-owner') && q('#account-detail').textContent.includes('reviewer'), 'ordinary first');
  action('set-role').click();
  await answer('password','Owner-Test-12345');
  await wait('second admin',()=>action('transfer-owner'));
  action('transfer-owner').click();
  await answer('password','Owner-Test-12345');
  await wait('transferred',()=>!action('transfer-owner') && !q('[data-account-action="set-role"]'));
  await logout();
  await login('Alice', true);
  check(q('#menu-accounts').hidden && !q('#token-client-config-text').textContent, 'no prior authority');
  await observe({issued:true,transferred:true});
"""


@pytest.mark.parametrize("live_studio", [API_ACCOUNT_SCENARIO], ids=["account"], indirect=True)
def test_studio_api_key_and_admin_transfer(live_studio):
    observed, _, accounts, _ = live_studio
    result = observed.get(timeout=45)
    assert result == {"issued": True, "transferred": True}, result
    assert not accounts.list_mcp_keys(kind="api")
    assert [row["username"] for row in accounts.list() if row["is_owner"]] == ["reviewer"]


def test_preferences_are_private_persistent_and_checked_against_current_authority(site):
    defaults = {"theme": "auto", "language": "zh", "start_page": "canvas"}
    password = "Alice-Account-12345"
    created = site.accounts.create("alice", password=password)["account"]
    target = {"name": "alice", "created_at": created["created_at"]}
    chief = site.cli(["login"])["token"]

    def sign_in():
        response = site.client.post("/api/auth/login", json={"account": "alice", "password": password})
        return response.raise_for_status().json()["token"]

    def preferences(token, patch=None, *, status=200):
        options = {"headers": {"Authorization": "Bearer " + token}}
        if patch is not None:
            options["json"] = patch
        response = site.client.request("GET" if patch is None else "POST", "/api/preferences", **options)
        assert response.status_code == status, response.text
        return response.json().get("preferences")

    assert site.client.get("/api/preferences").status_code == 401
    original = sign_in()
    assert preferences(original) == defaults
    assert preferences(original, {"language": "en"}) == {**defaults, "language": "en"}
    personal = {**defaults, "theme": "dark", "language": "en"}
    assert preferences(original, {"theme": "dark"}) == personal
    assert preferences(chief) == defaults
    for invalid in ({"start_page": "accounts"}, {"start_page": "update"}, {"theme": "invented"},
                    {"language": "../../path"}, {"account": "chief", "language": "zh"}):
        preferences(original, invalid, status=400)
    assert preferences(sign_in()) == personal
    site.api(chief, "account.set-role", args={**target, "role": "admin"}, ticket=site.approve("account.set-role"))
    assert preferences(original, {"start_page": "accounts"}) == {**personal, "start_page": "accounts"}
    site.api(chief, "account.set-role", args={**target, "role": "user"}, ticket=site.approve("account.set-role"))
    assert preferences(original) == personal
    preferences(original, {"start_page": "accounts"}, status=400)
    site.accounts.delete("alice")
    site.accounts.create("alice", password=password)
    preferences(original, status=401)
    assert preferences(sign_in()) == defaults


@pytest.mark.parametrize("relative", ["analysis", "workspaces/.accounts"])
def test_provisioning_rejects_linked_identity_directories(tmp_path, relative):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap("chief")
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "data" / relative
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Directory symlinks unavailable: {exc}")
    with pytest.raises(AccountsError) as caught:
        accounts.create("alice")
    assert caught.value.code == "state_corrupt" and not accounts.list(only="alice")
    assert link.is_symlink() and not list(outside.iterdir())

"""Check Studio, CLI and HTTPS authority under docs/protocol/identity.md."""

import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from operonsi.accounts import Accounts
from operonsi.lan_identity import ensure_identity
from operonsi.serve import create_gateway
from test_studio_analysis_live import _serve_studio, _studio_ca, live_studio, studio_chrome


def _lock(accounts, name="bob"):
    # Set a known fixture state directly, without failed login attempts.
    before = accounts._load_accounts()
    before["accounts"][name]["locked_until"] = (
        datetime.now(timezone.utc) + timedelta(minutes=10)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    accounts._save_accounts(before)
    assert next(row for row in accounts.list() if row["username"] == name)["locked"]


def _unlocked(accounts, before, name="bob"):
    expected = before["accounts"][name]
    expected["locked_until"] = None
    expected["failures"] = {}
    # Check the rest of the account store without putting it into an assertion message.
    unchanged = accounts._load_accounts()["accounts"] == before["accounts"]
    assert unchanged, "unlock is the only expected account change"


def _cli(*argv, secret="", error=None, plain=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    env.update(NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-m", "operonsi", *map(str, argv)],
        env=env, input=secret, capture_output=True, encoding="utf-8", timeout=20,
        cwd=Path(__file__).resolve().parents[1],
    )
    if error:
        assert result.returncode != 0
        assert json.loads(result.stderr)["error"]["code"] == error, result.stderr
        return
    assert result.returncode == 0, result.stderr
    return result.stdout if plain else json.loads(result.stdout)


def _curator(accounts):
    accounts.create("curator", password="Curator-Test-12345")
    accounts.set_role(accounts.list(only="owner")[0], "curator", "admin")


@pytest.mark.parametrize("actor,role", [("owner", "admin"), ("curator", "admin"), ("alice", "user")])
def test_cli_and_http_account_visibility_and_unlock(tmp_path, record_property, actor, role):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    initial = accounts.bootstrap("owner")
    accounts.change_password("owner", initial["password"], "Owner-Test-12345")
    _curator(accounts)
    for name in ("alice", "bob"):
        accounts.create(name, password=name.title() + "-Test-12345")
    password = actor.title() + "-Test-12345"
    own = actor == "owner"
    manager = role == "admin"
    names = ["alice", "bob", "curator", "owner"] if own else ["alice", "bob", "curator"] if manager else ["alice"]
    _lock(accounts)
    target = {"name": "bob", "created_at": accounts.list(only="bob")[0]["created_at"]}
    denied = "ticket_required" if manager else "permission_denied"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"https://127.0.0.1:{sock.getsockname()[1]}"
        cert, key, ca = ensure_identity(tmp_path, ["127.0.0.1"])
        endpoint = ("--url", url, "--ca-file", ca)
        app = create_gateway(tmp_path, allow_configured_mcp=True, advertised_endpoint=url + "/mcp")
        with _serve_studio(app, sock, ssl_certfile=cert, ssl_keyfile=key), httpx.Client(
                base_url=url, verify=_studio_ca(tmp_path), trust_env=False, timeout=15) as client:
            session = _cli(*endpoint, "--user", actor, "--password-stdin", "login", secret=password + "\n")
            assert session["account"]["role"] == role and session["account"]["is_owner"] == own

            def cli(*args, ticket=None, error=None):
                return _cli(*endpoint, "--session-stdin", *args, *(["--ticket-stdin"] if ticket else []),
                            secret=session["token"] + "\n" + (ticket + "\n" if ticket else ""), error=error)

            assert sorted(row["username"] for row in cli("account", "list")["result"]["accounts"]) == names
            before = accounts._load_accounts()
            unlock_args = ("account", "unlock", "--args", json.dumps(target))
            cli(*unlock_args, error=denied)
            cli("account", "create", "--args", '{"name":"fresh"}', error=denied)
            cli("account", "grant-compute", error="unknown_command")
            if manager:
                ticket = _cli(*endpoint, "--user", actor, "--password-stdin", "approve",
                              "--purpose", "account.unlock", secret=(password + "\n") * 2)["ticket"]
                unlocked = cli(*unlock_args, ticket=ticket)["result"]
                assert unlocked["action"] == "unlock" and unlocked["account"]["username"] == "bob"
                _unlocked(accounts, before)
                _lock(accounts)
            credential = cli("api-token", "issue", "--args",
                             json.dumps({"name": "account checks", "scope": "@all", "expires": "10m"}))["result"]
            session_auth = {"Authorization": "Bearer " + session["token"]}
            client.headers["Authorization"] = "Bearer " + credential["key"]
            assert client.post("/api/elevated", json={"password": password, "purpose": "account.unlock"}).status_code == 403
            commands = {item["id"]: item for item in client.get("/api/catalog").raise_for_status().json()["commands"]}
            owner_only = {"account.set-role", "account.transfer-owner"}
            assert commands.keys() & owner_only == (owner_only if own else set())
            managed = {"account.create", "account.reset", "account.disable", "account.enable", "account.unlock",
                       "account.set-storage", "account.delete"}
            assert commands.keys() & managed == (managed if manager else set())
            assert not {"account.grant-compute", "account.revoke-compute", "account.set-compute-limits"} & commands.keys()
            if manager:
                assert all(commands[key]["ticket"] == "command" for key in managed)
            rows = client.post("/api/execute", json={"command": "account.list"}).json()["result"]["accounts"]
            assert sorted(row["username"] for row in rows) == names
            for row in rows:
                if row["username"] != actor:
                    assert row.keys() == {"username", "role", "status", "created_at", "locked", "is_owner"}
            before = accounts._load_accounts()
            request = {"command": "account.unlock", "args": target}
            assert client.post("/api/execute", json=request).json()["error"]["code"] == denied
            assert accounts.list(only="bob")[0]["locked"]
            if manager:
                def approve(purpose):
                    approval = client.post("/api/elevated", headers=session_auth,
                                           json={"password": password, "purpose": purpose})
                    return approval.raise_for_status().json()["ticket"]

                request["ticket"] = approve("account.unlock")
                outcome = client.post("/api/execute", json=request).raise_for_status().json()
                assert outcome["ok"] and outcome["result"]["action"] == "unlock"
                assert outcome["result"]["account"]["username"] == "bob" and not outcome["result"]["account"]["locked"]
                _unlocked(accounts, before)
                invalid = {"command": "account.create", "args": {"name": "fresh", "role": "admin"},
                           "ticket": approve("account.create")}
                assert client.post("/api/execute", json=invalid).status_code == 400 and not accounts.list(only="fresh")
                if not own:
                    admin = {"name": "owner", "created_at": initial["account"]["created_at"]}
                    attempt = {"command": "account.disable", "args": admin, "ticket": approve("account.disable")}
                    assert client.post("/api/execute", json=attempt).status_code == 403
                    assert accounts.list(only="owner")[0]["status"] == "active"
                    # A ticket confirmed before demotion cannot preserve lost management rights.
                    pending = {"command": "account.disable", "args": target, "ticket": approve("account.disable")}
                    accounts.set_role(initial["account"], actor, "user", created_at=session["account"]["created_at"])
                    assert client.post("/api/execute", json=pending).status_code == 403
                    assert accounts.list(only="bob")[0]["status"] == "active"
                    assert [row["username"] for row in cli("account", "list")["result"]["accounts"]] == [actor]
                    reduced = client.get("/api/catalog").raise_for_status().json()["commands"]
                    assert managed.isdisjoint(item["id"] for item in reduced)
            cli("api-token", "revoke", "--args", json.dumps({"key_id": credential["key_id"]}))
            assert client.get("/api/catalog").status_code == 401
            assert client.get("/api/catalog", headers=session_auth).status_code == 200
            cli("logout")
            assert client.get("/api/catalog", headers=session_auth).status_code == 401
    record_property("account_access", json.dumps({"role": role, "visible": names, "owner_actions": own,
                                                 "unlock": manager, "surfaces": ["cli", "https-api"]}))


SCENARIO = r"""
  const q = selector => doc.querySelector(selector), win = doc.defaultView;
  const frame = win.frameElement, menu = q('#menu-accounts');
  const names = () => [...doc.querySelectorAll('#account-rows tr')].map(r => r.cells[0].innerText).sort();
  const visible = node => !!node?.getClientRects().length;
  const language = lang => {
    q('#lang').value = lang;
    q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const reset = async () => {
    await logout();
    check(!q('#account-rows').textContent && !q('#account-detail').textContent &&
          !q('#credential-input').value && !q('#credential-dialog').open, 'clear account fields and access on logout');
    win.location.hash = '#/canvas';
  };
  const open = async (name, manager) => {
    check(menu.hidden !== manager && q('#menu-update').hidden !== manager, 'admin navigation');
    if (manager) {
      await workspacePage('accounts');
      await wait('account list', () => names().includes(name) && visible(q('#create-account')));
      check(!q('#account-role') && !q('#compute-limits'), 'no direct role creation or delegation');
    } else {
      win.location.hash = '#/accounts';
      await wait('personal page', () => !q('#page-profile').hidden && win.location.hash === '#/profile');
      check(q('#page-accounts').hidden && !names().length && !visible(q('#create-account')), 'no authority');
    }
  };
  const action = (name,verb) => q('[data-account-name="'+name+'"][data-account-action="'+verb+'"]');
  const prompt = async (type, target) => {
    const input=q('#credential-input');
    await wait('confirmation '+type, () => q('#credential-dialog').open && input.type === type);
    if (target) check(q('#credential-detail').textContent.includes(target), 'target '+target);
    return input;
  };
  const create = async (actor,name) => {
    q('#create-account').click();
    const input=await prompt('text');
    check(!input.value, 'empty new username');
    input.value=name;
    q('#credential-form').requestSubmit();
    await prompt('password',name);
    approve(actor);
    await wait('created user '+name, () => names().includes(name) && q('#account-detail').textContent.includes(name));
    check(!action(name,'transfer-owner'), 'always ordinary at creation');
  };
  const widths = [];
  const fit = (name, lang) => {
    for (const width of [320,390,1050]) {
      frame.width = width;
      const root = doc.documentElement;
      check(root.scrollWidth <= root.clientWidth+1, ['width', name, lang, width, root.scrollWidth]);
      widths.push([name, lang, width]);
    }
  };
  const approve = name => {
    const input = q('#credential-input');
    input.value = name + '-Test-12345';
    q('#credential-form').requestSubmit();
    check(!input.value, 'cleared confirmation');
  };
  const requests = [], approvals = [];
  const real = win.fetch.bind(win);
  win.fetch = async (url, options) => {
    url = String(url);
    if (url === '/api/elevated') approvals.push(JSON.parse(options.body).purpose);
    if (url === '/api/execute') {
      const request = JSON.parse(options.body);
      if (request.command.startsWith('account.') && !['account.list','account.storage'].includes(request.command)) {
        requests.push([request.command, request.args.name, !!request.ticket]);
      }
    }
    return real(url, options);
  };
"""


DRAFT = SCENARIO + r"""
  await logout();
  await login('Owner',true);
  await open('owner',true);
  q('#create-account').click();
  (await prompt('text')).value='draft-only';
  await reset();
  await login('Alice',true);
  await open('alice',false);
  check(!q('#credential-input').value && !q('#credential-detail').textContent, 'empty draft after account change');
  await observe({draft:'cleared'});
"""


@pytest.mark.parametrize("live_studio", [DRAFT], indirect=True, ids=["account-form"])
def test_owner_create_draft_cleared_on_logout(live_studio):
    result = live_studio[0].get(timeout=40)
    assert result == {"draft": "cleared"}, result


ROLE_SWITCH = SCENARIO + r"""
  await logout();
  await observe({probe:'preset'});
  await login('Curator',true);
  await open('curator',true);
  check(names().join()==='alice,bob,curator', 'only ordinary accounts and self');
  await wait('quota controls loaded', () => visible(q('#limits-user')));
  check([...q('#limits-user').options].map(o => o.value).sort().join()==='alice,bob', 'ordinary quotas only');
  check(!q('[data-account-name="curator"]') && !q('[data-account-action="set-role"]'), 'no admin management');
  for (const lang of ['en','zh']) {
    language(lang);
    check(visible(action('bob','unlock')), 'locked user and translated action');
    fit('curator',lang);
  }
  action('bob','unlock').click();
  await prompt('password','bob');
  check(q('#credential-detail').textContent.includes('curator'), 'confirmation identifies acting administrator');
  q('#credential-cancel').click();
  await wait('cancelled', () => !q('#credential-dialog').open && !q('#account-detail').textContent);
  check(!approvals.length && visible(action('bob','unlock')), 'cancellation preserves lock');
  action('bob','unlock').click();
  await prompt('password','bob');
  approve('Curator');
  await wait('unlocked', () => !action('bob','unlock') && names().includes('bob'));
  await create('Curator','reviewer');
  await reset();
  await login('Owner',true);
  await open('owner',true);
  check(names().join()==='alice,bob,curator,owner,reviewer', 'full roster');
  check(action('curator','transfer-owner') && !action('reviewer','transfer-owner') &&
        !q('[data-account-name="owner"]'), 'ownership can only pass to another admin');
  for (const lang of ['zh','en']) {language(lang);fit('owner',lang);}
  await reset();
  await login('Alice',true);
  await open('alice',false);
  for (const lang of ['zh','en']) {language(lang);fit('alice',lang);}
  await observe({requests,approvals,widths});
"""


@pytest.mark.parametrize("live_studio", [ROLE_SWITCH], indirect=True, ids=["role-switch"])
def test_admin_unlock_and_ordinary_creation_are_separate_from_owner_grant(live_studio, record_property):
    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "preset"}
    _curator(accounts)
    _lock(accounts)
    resume.set()
    final = observed.get(timeout=55)
    assert final.get("requests") == [
        ["account.unlock", "bob", False], ["account.unlock", "bob", False],
        ["account.unlock", "bob", True], ["account.create", "reviewer", False],
        ["account.create", "reviewer", True],
    ], final
    assert final["approvals"] == ["account.unlock", "account.create"] and len(final["widths"]) == 18
    assert not accounts.list(only="bob")[0]["locked"]
    assert accounts.list(only="reviewer")[0]["role"] == "user"
    record_property("role_switch", json.dumps(final))


def test_first_owner_and_role_choices_are_explained_by_public_cli(tmp_path):
    root = tmp_path / "owner"
    help_text = " ".join(_cli("--help", plain=True).split())
    assert "--url" in help_text and "--password-stdin" in help_text and "--session-stdin" in help_text
    bootstrap = " ".join(_cli("--root", root, "account", "bootstrap", "--help", plain=True).split())
    assert "owner username (default: admin)" in bootstrap
    _cli("--root", root, "account", "bootstrap-token", plain=True)
    first_line = _cli("--root", root, "account", "bootstrap", plain=True).splitlines()[0]
    assert first_line == "Created owner account 'admin'."
    row, = Accounts(root / "data", root / "secrets").list()
    assert (row["username"], row["role"], row["is_owner"]) == ("admin", "admin", True)

    other = tmp_path / "custom"
    _cli("--root", other, "--json", "account", "bootstrap-token")
    result = _cli("--root", other, "--json", "account", "bootstrap", "--user", "casey")
    assert (result["account"]["username"], result["account"]["role"]) == ("casey", "admin")
    assert result["account"]["is_owner"] and result["password_delivery"] == "stderr" and result["password_created"]


def test_account_catalog_separates_username_and_role():
    from operonsi.command_catalog import load_commands
    from operonsi.url_operations import allowed, schema

    commands = {row.id: row for row in load_commands()}
    creation = commands["account.create"]
    assert creation.roles == ("admin",)
    assert not allowed({"role": "admin", "is_owner": True}, commands["account.bootstrap"])
    assert set(schema(creation)["properties"]) == {"name", "ticket"}
    assert set(schema(commands["account.set-role"])["required"]) == {"name", "created_at", "role", "ticket"}


DELAYED = SCENARIO + r"""
  await logout();
  await observe({probe:'preset'});
  await login('Curator',true);
  await open('curator',true);
  const fetch = win.fetch;
  let resume, paused;
  const gate = new Promise(resolve => resume = resolve);
  const ready = new Promise(resolve => paused = resolve);
  win.fetch = async (url, options) => {
    const response = await fetch(url, options);
    if (String(url)==='/api/execute' && response.ok && JSON.parse(options.body).command==='account.unlock') {
      paused();
      await gate;
    }
    return response;
  };
  action('bob','unlock').click();
  await prompt('password','bob');
  approve('Curator');
  await ready;
  await reset();
  await login('Alice',true);
  await open('alice',false);
  resume();
  await new Promise(resolve=>win.setTimeout(resolve,100));
  check(!q('#account-detail').textContent && !names().length, 'stale reply discarded after logout');
  await observe({names:names(), approvals});
"""


@pytest.mark.parametrize("live_studio", [DELAYED], indirect=True, ids=["late-reply"])
def test_confirmed_unlock_reply_does_not_follow_another_login(live_studio):
    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "preset"}
    _curator(accounts)
    _lock(accounts)
    resume.set()
    final = observed.get(timeout=45)
    assert final == {"names": [], "approvals": ["account.unlock"]}, final
    assert not accounts.list(only="bob")[0]["locked"]


CREATE = SCENARIO + r"""
  await logout();
  await login('Owner',true);
  await open('owner',true);
  await create('Owner','new-admin');
  await workspacePage('profile');
  check(!q('#account-detail').textContent, 'one-time receipt cleared when leaving');
  await open('owner',true);
  action('new-admin','set-role').click();
  await prompt('password','new-admin');
  approve('Owner');
  await wait('promoted', () => action('new-admin','transfer-owner'));
  await create('Owner','new-user');
  await reset();
  await observe({requests, approvals});
"""


@pytest.mark.parametrize("live_studio", [CREATE], indirect=True, ids=["new-roles"])
def test_create_one_admin_then_default_to_ordinary_account(live_studio):
    observed, _, accounts, _ = live_studio
    final = observed.get(timeout=50)
    assert final.get("requests") == [
        [operation, name, approved]
        for operation, name in [("account.create", "new-admin"), ("account.set-role", "new-admin"),
                                ("account.create", "new-user")] for approved in (False, True)
    ], final
    assert final["approvals"] == ["account.create", "account.set-role", "account.create"]
    assert {row["username"]: row["role"] for row in accounts.list() if row["username"].startswith("new-")} == {
        "new-admin": "admin", "new-user": "user",
    }


DOWNGRADE = SCENARIO + r"""
  await logout();
  await observe({probe:'preset'});
  await login('Curator',true);
  await open('curator',true);
  await wait('admin controls loaded', () => visible(q('#limits-user')) && visible(action('bob','disable')));
  await observe({probe:'downgrade'});
  q('#refresh-accounts').click();
  await wait('lost authority', () => menu.hidden && !visible(q('#create-account')) &&
    !q('[data-account-action]') && !q('[data-reset-password]'));
  check(!q('#account-detail').textContent && q('#storage-controls').hidden &&
    !q('#storage-controls').textContent, 'no retained details');
  await observe({names:names(), requests, approvals});
"""


@pytest.mark.parametrize("live_studio", [DOWNGRADE], indirect=True, ids=["admin-downgrade"])
def test_admin_downgrade_removes_management_controls_on_refresh(live_studio):
    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "preset"}
    _curator(accounts)
    resume.set()
    assert observed.get(timeout=35) == {"probe": "downgrade"}
    accounts.set_role(accounts.list(only="owner")[0], "curator", "user")
    resume.set()
    result = observed.get(timeout=45)
    assert result == {"names": ["curator"], "requests": [], "approvals": []}, result


ROOT_TOOLS = SCENARIO + r"""
  await observe({probe:'libraries'});
  const visit = async page => {
    if (page === 'root') {
      // The management bookmark remains addressable, not a primary navigation item.
      check(!visible(q('#nav a[href="#/root"]')), 'no root management link in workspace');
      win.location.hash = '#/root';
    } else await workspacePage(page);
    await wait(page, () => visible(q('#page-' + page)));
  };
  const listed = id => !!q('#command-list [data-id="' + id + '"]');
  const roles = {}, pending = [];
  const send = win.fetch;
  const catalog = async () => (await (await send('/api/catalog',
    {headers:{Authorization:'Bearer '+win.sessionStorage.getItem('operonsi.token')}})).json()).commands.map(row=>row.id);
  let release;
  const gate = new Promise(resolve => release = resolve);
  for (const user of ['Alice','Owner','Curator','Bob']) {
    if (user !== 'Alice') await login(user);
    await wait('shared commands', () => ['root.status','library-installer.list','asset.list'].every(listed));
    const commands = await catalog();
    const row = roles[user] = {
      catalog:['library.apply','library-installer.uninstall'].map(id=>commands.includes(id)),
      auditCommand:commands.includes('root.audit')
    };
    await visit('libraries');
    await wait('workspace library', () => q('#library-rows').innerText.includes('sample-sales'));
    check(!q('#library-tables') && visible(q('#library-rows')), 'one library list');
    row.install = ['#library-browse','#library-file','#library-install'].map(id => visible(q(id)));
    row.uninstall = visible(q('[data-uninstall="sample-sales"]'));
    row.store = ['#library-adopt-browse', '#library-adopt'].map(id => visible(q(id)));
    if (user === 'Curator') {
      win.fetch = async (url, options) => {
        const reply = await send(url, options);
        const stage = url.startsWith('/api/files?') && url.includes('kind=library');
        if (!stage) return reply;
        const data = await reply.json();
        check(reply.ok && data.path, 'real directory reply');
        pending.push('stage');
        await gate;
        return win.Response.json(data);
      };
      q('#library-browse').click();
      await wait('pending directory', () => pending.includes('stage'));
      q('#server-input-picker [data-dismiss]').click();
      q('#library-file').value = 'private/draft.whl';
    }
    await visit('root');
    await wait('read status', () => q('#root-status dl'));
    row.audit = ['#root-audit-limit','#root-audit-verify','#root-audit'].map(id => visible(q(id)));
    if (user !== 'Bob') {
      await logout();
      check(!q('#account-rows').textContent && !q('#account-detail').textContent, 'account reset');
      win.location.hash = '#/canvas';
      if (user === 'Curator') row.cleaned = !q('#library-file').value && !q('#root-status').textContent &&
        !q('#root-audit-verify').checked && q('#root-audit-limit').value === '20';
    }
  }
  release();
  await visit('assets');
  check(!visible(q('#asset-resolve-library')), 'only an administrator may generate a plan');
  const clean = ['#root-audit-rows','#root-audit-detail','#library-detail','#library-status']
    .every(id => !q(id).textContent) && !q('#library-file').value;
  await observe({roles, pending:pending.sort(), clean});
"""


@pytest.mark.parametrize("live_studio", [ROOT_TOOLS], indirect=True, ids=["root-tools"])
def test_root_and_library_controls_follow_command_access(live_studio, tmp_path, record_property):
    from sales_library import _install

    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "libraries"}
    _curator(accounts)
    _install(tmp_path, "https://example.invalid")
    resume.set()
    result = observed.get(timeout=55)
    record_property("root_tools", json.dumps(result))
    assert "error" not in result, result
    for user in ["Alice", "Owner", "Curator", "Bob"]:
        row = result["roles"][user]
        expected = user in {"Owner", "Curator"}
        assert row["catalog"] == [expected] * 2
        assert row["install"] == [expected] * 3
        assert not row["auditCommand"] and row["audit"] == [False] * 3
        assert row["uninstall"] is expected
        assert row["store"] == [expected, expected]
    assert result["roles"]["Curator"]["cleaned"] and result["clean"]
    assert result["pending"] == ["stage"]


REMOVE_LIBRARY = SCENARIO + r"""
  await logout();
  await observe({probe:'versions'});
  await login('Curator');
  await workspacePage('libraries');
  const versions = () => [...doc.querySelectorAll('#library-rows [data-uninstall="sample-sales"]')]
    .map(button => button.dataset.version).sort();
  await wait('two installed versions', () => versions().length === 2);
  const refreshed = new Promise(resolve => {
    const observer = new win.MutationObserver(() => { observer.disconnect(); resolve(versions()); });
    observer.observe(q('#library-rows'), {childList:true});
  });
  q('[data-uninstall="sample-sales"][data-version="1.0.0"]').click();
  await wait('confirm removal', () => q('#credential-dialog').open);
  approve('Curator');
  const remaining = await refreshed;
  check(JSON.parse(q('#library-detail').textContent).ok, 'uninstall succeeded');
  await reset();
  await login('Bob');
  await workspacePage('libraries');
  await wait('ordinary list', () => q('#library-rows').innerText.includes('2.0.0'));
  check(!q('#library-rows').innerText.includes('1.0.0') && !visible(q('#library-install')) &&
        !q('[data-uninstall]') && !q('#library-tables') && visible(q('#library-rows')), 'ordinary view');
  await observe({remaining, approvals});
"""


@pytest.mark.parametrize("live_studio", [REMOVE_LIBRARY], indirect=True, ids=["library-removal"])
def test_uninstall_refreshes_library_versions_without_manual_reload(live_studio, tmp_path, record_property):
    from operonsi.libraries import list_libraries
    from sales_library import _install

    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "versions"}
    _curator(accounts)
    for version in ["1.0.0", "2.0.0"]:
        _install(tmp_path, "https://example.invalid", version=version)
    resume.set()
    result = observed.get(timeout=40)
    versions = [item["version"] for item in list_libraries(tmp_path / "data")]
    record_property("library_removal", json.dumps({"installed": versions, "ui": result}))
    assert versions == ["2.0.0"]
    assert result == {"remaining": versions, "approvals": ["library-installer.uninstall"]}

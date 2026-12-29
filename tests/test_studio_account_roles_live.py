"""The account page uses the same role limits as the command catalog."""

import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from operon.accounts import Accounts
from src.web.v0 import create_app
from test_studio_analysis_live import _serve_studio, live_studio, studio_chrome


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


def _cli(root, *argv, password=None, ticket=None, error=None, plain=False):
    env = {k: v for k, v in os.environ.items() if k not in {
        "OPERON_DATA", "OPERON_SECRETS", "OPERON_ROOT", "OPERON_DATA_ROOT", "OPERON_TICKET", "OPERON_TOKEN"
    }}
    if ticket:
        env["OPERON_TICKET"] = ticket
    flags = () if plain else ("--json",)
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-m", "operon.entry", "--root", str(root), *flags, *argv],
        env=env, input=(password + "\n") if password else None, capture_output=True, encoding="utf-8", timeout=20,
        cwd=Path(__file__).resolve().parents[1],
    )
    if error:
        assert result.returncode != 0
        assert json.loads(result.stderr)["error"]["code"] == error
        return
    assert result.returncode == 0
    return result.stdout if plain else json.loads(result.stdout)


@pytest.mark.parametrize("actor,role", [("owner", "owner"), ("curator", "admin"), ("alice", "agent")])
def test_cli_and_http_account_visibility_and_unlock(tmp_path, record_property, actor, role):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    identities = {"owner": "owner", "curator": "admin", "alice": "agent", "bob": "agent"}
    for name, level in identities.items():
        accounts.create(name, level, password=name.title() + "-Test-12345")
    password = actor.title() + "-Test-12345"
    own = role == "owner"
    unlock = role in ("admin", "owner")
    names = sorted(identities) if own else [actor]
    _lock(accounts)
    before = accounts._load_accounts()
    assert _cli(tmp_path, "login", "--user", actor, "--password-stdin", password=password)["logged_in"]
    assert sorted(row["username"] for row in _cli(tmp_path, "account", "list")["accounts"]) == names
    for verb in ("create", "grant-compute"):
        _cli(tmp_path, "account", verb, "bob", error="ticket_required" if own else "forbidden")
    _cli(tmp_path, "account", "unlock", "bob", error="ticket_required" if unlock else "forbidden")
    assert next(row for row in accounts.list() if row["username"] == "bob")["locked"]
    if unlock:
        ticket = _cli(tmp_path, "elevated", "issue", "--purpose", "account.unlock",
                      "--password-stdin", password=password)["token"]
        outcome = _cli(tmp_path, "account", "unlock", "bob", ticket=ticket)
        assert outcome["action"] == "unlocked" and outcome["account"]["username"] == "bob"
        _unlocked(accounts, before)
        _lock(accounts)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        with _serve_studio(create_app(tmp_path), sock), httpx.Client(base_url=url, trust_env=False, timeout=15) as client:
            session = client.post("/api/auth/login", json={"account": actor, "password": password}).raise_for_status()
            client.headers["Authorization"] = "Bearer " + session.json()["token"]
            commands = {item["id"]: item for item in client.get("/api/catalog").raise_for_status().json()["commands"]}
            owner_only = {"account.create", "account.grant-compute", "account.set-compute-limits", "account.reset",
                          "account.enable", "account.disable", "account.delete", "account.revoke-compute"}
            assert commands.keys() & owner_only == (owner_only if own else set())
            assert ("account.unlock" in commands) is unlock
            if unlock:
                assert commands["account.unlock"]["ticket"] == "command"
            rows = client.post("/api/execute", json={"command": "account.list"}).json()["result"]["accounts"]
            assert sorted(row["username"] for row in rows) == names
            before = accounts._load_accounts()
            for verb in ("create", "grant-compute", "unlock"):
                request = {"command": "account." + verb, "args": {"name": "bob"}}
                if verb == "create":
                    request["args"]["role"] = "agent"
                outcome = client.post("/api/execute", json=request).json()
                code = "ticket_required" if (unlock if verb == "unlock" else own) else "permission_denied"
                assert outcome["error"]["code"] == code
            if unlock:
                approval = client.post("/api/elevated", json={"password": password, "purpose": "account.unlock"})
                request["ticket"] = approval.raise_for_status().json()["ticket"]
                outcome = client.post("/api/execute", json=request).raise_for_status().json()
                assert outcome["ok"] and outcome["result"]["action"] == "unlocked"
                assert outcome["result"]["account"]["username"] == "bob" and not outcome["result"]["account"]["locked"]
                assert outcome["receipt_id"].startswith("rcp1_")
                _unlocked(accounts, before)
            else:
                assert next(row for row in accounts.list() if row["username"] == "bob")["locked"]
    record_property("account_access", json.dumps({"role": role, "visible": names, "owner_actions": own,
                                                 "unlock": unlock, "surfaces": ["cli", "http"]}))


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
          q('#account-create-form').hidden && !q('#account-name').value && q('#account-role').value === 'agent',
          'clear account fields and access on logout');
    check(!q('#account-unlock-name').value && q('#account-unlock-form').hidden && !q('#account-role-note').textContent,
          'clear unlock and role note on logout');
    win.location.hash = '#/analysis';
  };
  const open = async (name, canList, entry) => {
    check(q('#topbar-accounts').hidden !== canList, 'owner navigation');
    if (entry) {
      q('#profile-menu-toggle').click();
      check(visible(menu), 'account menu');
      menu.click();
    } else {
      check(menu.hidden, 'ordinary account');
      win.location.hash = '#/accounts';
    }
    await wait('account list', () => !q('#page-accounts').hidden && names().includes(name));
    check(canList || names().join() === name, 'limited roster');
    check(visible(q('#account-create-form')) === canList, 'owner form');
    check(visible(q('#account-unlock-form')) === (entry && !canList), 'unlock by name');
    check(!q('[data-account-action], [data-limits-for], [data-reset-password]') === !canList, 'owner controls');
    check(q('#compute-limits').hidden, 'no implicit delegation');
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
    if (url === '/api/elevated') approvals.push(JSON.parse(options.body).purpose);
    if (url === '/api/execute') {
      const request = JSON.parse(options.body);
      if (request.command.startsWith('account.') && request.command !== 'account.list') {
        requests.push([request.command, request.args.name, !!request.ticket]);
      }
    }
    return real(url, options);
  };
"""


DRAFT = SCENARIO + r"""
  await logout();
  await login('Owner');
  await workspacePage('accounts');
  await wait('create form', () => visible(q('#account-create-form')) && names().length === 3);
  q('#account-name').value = 'draft-only';
  q('#account-role').value = 'admin';
  await reset();
  await login('Alice');
  await open('alice', false, false);
  check(!q('#account-name').value && q('#account-role').value === 'agent', 'empty draft after account change');
  await observe({draft:'cleared'});
"""


@pytest.mark.parametrize("live_studio", [DRAFT], indirect=True, ids=["account-form"])
def test_owner_create_draft_cleared_on_logout(live_studio):
    assert live_studio[0].get(timeout=40) == {"draft": "cleared"}


ROLE_SWITCH = SCENARIO + r"""
  await logout();
  await observe({probe:'preset'});
  await login('Curator');
  await open('curator', false, true);
  const form = q('#account-unlock-form'), name = q('#account-unlock-name'), button = q('#account-unlock');
  name.value = 'bob';
  for (const lang of ['en','zh']) {
    language(lang);
    check(name.value === 'bob' && names().join() === 'curator', 'retain input on language change');
    check(menu.textContent === (lang === 'zh' ? '解锁账户' : 'Unlock account'), 'translated menu');
    check(form.innerText.includes(lang === 'zh' ? '账户名' : 'account name'), 'explain limited list');
    fit('curator', lang);
  }
  const prompt = async () => {
    form.requestSubmit();
    form.requestSubmit();
    await wait('unlock approval', () => q('#credential-dialog').open);
    const detail = q('#credential-detail').innerText;
    check(button.disabled && name.disabled && detail.includes('bob') && detail.includes('curator') &&
          detail.includes('解锁'), 'confirm current and target accounts');
  };
  await prompt();
  q('#credential-cancel').click();
  await wait('cancelled', () => !button.disabled && !q('#credential-dialog').open);
  check(name.value === 'bob' && !name.disabled && !q('#account-detail').textContent && !approvals.length, 'cancel');
  await observe({probe:'cancelled'});
  await prompt();
  approve('Curator');
  await wait('unlocked', () => !button.disabled && q('#account-detail').innerText.includes('已解锁'));
  check(q('#account-detail').innerText.includes('bob') && !name.value && !name.disabled, 'confirmed');
  check(names().join() === 'curator' && !q('#account-detail').innerText.includes('created_at'), 'no target details');
  language('en');
  check(q('#account-detail').innerText.includes('Unlocked') && names().join() === 'curator', 'translate result');
  await observe({probe:'unlock-confirmed'});
  name.value = 'second-draft';
  await reset();

  await login('Owner');
  await open('owner', true, true);
  check(names().join() === 'alice,bob,curator,owner', 'full roster');
  check(!q('[data-account-action="unlock"]') && q('[data-account-action="grant-compute"]'), 'updated owner controls');
  const role = q('#account-role'), explanation = q('#account-role-note');
  check(role.value === 'agent' && explanation.hidden && !explanation.textContent, 'ordinary by default');
  role.value = 'admin';
  role.dispatchEvent(new win.Event('change', {bubbles:true}));
  q('#account-name').value = 'maintenance';
  for (const lang of ['zh', 'en']) {
    language(lang);
    check(visible(explanation) && explanation.innerText.includes(lang === 'zh' ? '只有所有者' : 'Only the owner') &&
          explanation.innerText.includes(lang === 'zh' ? '部署' : 'deploy'), 'delegation note');
    check(role.value === 'admin' && q('#account-name').value === 'maintenance', 'retained new account');
    fit('owner', lang);
  }
  q('#account-create').click();
  await wait('review new administrator', () => q('#credential-dialog').open);
  const review = q('#credential-detail').innerText;
  check(review.includes('maintenance') && review.includes('Admin') && review.includes('owner'), 'specific role review');
  q('#credential-cancel').click();
  await wait('cancel create', () => !q('#credential-dialog').open && q('#account-detail').hidden);
  await reset();
  await login('Alice');
  await open('alice', false, false);
  for (const lang of ['zh','en']) {
    language(lang);
    fit('alice', lang);
    check(!name.value && button.disabled && q('#account-role-note').hidden, 'no admin state');
    button.click();
  }
  await observe({widths, requests, approvals, names:names()});
"""


@pytest.mark.parametrize("live_studio", [ROLE_SWITCH], indirect=True, ids=["delegated-unlock"])
def test_admin_unlock_by_name_and_owner_only_creation(live_studio, record_property):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {"probe": "preset"}
    accounts.create("curator", "admin", password="Curator-Test-12345")
    _lock(accounts)
    before = accounts._load_accounts()
    resume.set()
    assert observations.get(timeout=45) == {"probe": "cancelled"}
    assert next(row for row in accounts.list() if row["username"] == "bob")["locked"]
    resume.set()
    assert observations.get(timeout=45) == {"probe": "unlock-confirmed"}
    _unlocked(accounts, before)
    resume.set()
    final = observations.get(timeout=45)
    assert final.get("names") == ["alice"], final
    assert final["requests"] == [
        ["account.unlock", "bob", False], ["account.unlock", "bob", False],
        ["account.unlock", "bob", True], ["account.create", "maintenance", False],
    ]
    assert final["approvals"] == ["account.unlock"]
    assert len(final["widths"]) == 18
    _unlocked(accounts, before)
    record_property("role_switch", json.dumps(final))


def test_first_owner_and_role_choices_are_explained_by_public_cli(tmp_path):
    root = tmp_path / "owner"
    help_text = " ".join(_cli(root, "account", "--help", plain=True).split())
    assert "create the owner account" in help_text
    bootstrap = " ".join(_cli(root, "account", "bootstrap", "--help", plain=True).split())
    assert "owner username (default: admin)" in bootstrap
    choices = " ".join(_cli(root, "account", "create", "--help", plain=True).split())
    assert "analysis" in choices and "maintenance" in choices and "read-only" not in choices
    _cli(root, "account", "bootstrap-token")
    first_line = _cli(root, "account", "bootstrap", plain=True).splitlines()[0]
    assert first_line == "Created owner account 'admin'."
    row, = Accounts(root / "data", root / "secrets").list()
    assert (row["username"], row["role"]) == ("admin", "owner")

    other = tmp_path / "custom"
    _cli(other, "account", "bootstrap-token")
    result = _cli(other, "account", "bootstrap", "--user", "casey")
    assert (result["account"]["username"], result["account"]["role"]) == ("casey", "owner")
    assert result["password_delivery"] == "stderr" and result["password_created"] is True


def test_account_catalog_separates_username_and_role():
    catalog = json.loads((Path(__file__).resolve().parents[1] / "operon" / "builtin.json").read_bytes())
    commands = {row["name"]: row for row in catalog["commands"]}
    user = next(opt for opt in commands["account.bootstrap"]["args"] if opt["name"] == "user")
    assert "owner" in user["description"] and "admin" in user["description"]
    creation = commands["account.create"]
    assert creation["roles"] == ["owner"]
    assert all(term in creation["description"] for term in ("owner", "analysis", "maintenance"))
    assert next(opt for opt in creation["args"] if opt["name"] == "role")["enum"] == ["admin", "agent"]


DELAYED = SCENARIO + r"""
  await logout();
  await observe({probe:'preset'});
  await login('Curator');
  await open('curator', false, true);
  const fetch = win.fetch;
  let resume, paused;
  const gate = new Promise(resolve => resume = resolve);
  const ready = new Promise(resolve => paused = resolve);
  win.fetch = async (url, options) => {
    const response = await fetch(url, options);
    if (url !== '/api/execute') return response;
    const body = JSON.parse(options.body);
    if (body.command !== 'account.unlock' || !body.ticket) return response;
    win.fetch = fetch;
    paused();
    await gate;
    return response;
  };
  q('#account-unlock-name').value = 'bob';
  q('#account-unlock').click();
  await wait('confirm unlock', () => q('#credential-dialog').open);
  approve('Curator');
  await ready;
  await reset();
  await login('Alice');
  await open('alice', false, false);
  resume();
  await new Promise(done => setTimeout(done, 200));
  check(!q('#account-detail').textContent && q('#account-unlock-form').hidden && !q('#account-unlock-name').value,
        'late response cleared');
  check(!q('#credential-dialog').open && !q('#credential-detail').textContent && menu.hidden, 'confirmation cleared');
  await observe({names:names(), approvals});
"""


@pytest.mark.parametrize("live_studio", [DELAYED], indirect=True, ids=["reply-after-logout"])
def test_confirmed_unlock_reply_does_not_follow_another_login(live_studio):
    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "preset"}
    accounts.create("curator", "admin", password="Curator-Test-12345")
    _lock(accounts)
    before = accounts._load_accounts()
    resume.set()
    assert observed.get(timeout=45) == {"names": ["alice"], "approvals": ["account.unlock"]}
    _unlocked(accounts, before)


CREATE = SCENARIO + r"""
  await logout();
  await login('Owner');
  await open('owner', true, true);
  for (const role of ['admin', 'agent']) {
    const field = q('#account-role');
    check(field.value === 'agent', 'ordinary default');
    field.value = role;
    field.dispatchEvent(new win.Event('change', {bubbles:true}));
    const target = 'new-' + role;
    q('#account-name').value = target;
    q('#account-create-form').requestSubmit();
    q('#account-create-form').requestSubmit();
    await wait('create prompt', () => q('#credential-dialog').open);
    check(q('#credential-detail').textContent.includes(target) &&
          q('#credential-detail').textContent.includes(role === 'admin' ? '管理员' : '普通用户'), 'confirm role');
    approve('Owner');
    const end = Date.now() + 15000;
    while (!names().includes(target) && Date.now() < end) await new Promise(done => setTimeout(done, 40));
    const receipt = q('#account-detail');
    check(names().includes(target) && !receipt.hidden && receipt.innerText.includes(target) &&
          receipt.innerText.includes('随机密码'), 'new account receipt');
    check(field.value === 'agent' && !q('#account-name').value && q('#account-role-note').hidden, 'reset role');
    if (role === 'admin') {
      language('en');
      language('zh');
    } else {
      const navigated = new Promise(resolve => win.addEventListener('hashchange', resolve, {once:true}));
      win.location.hash = '#/analysis';
      await navigated;
    }
    check(receipt.hidden && !receipt.textContent, 'one-time receipt cleared');
  }
  await reset();
  await observe({requests, approvals});
"""


@pytest.mark.parametrize("live_studio", [CREATE], indirect=True, ids=["new-roles"])
def test_create_one_admin_then_default_to_ordinary_account(live_studio):
    observed, _, accounts, _ = live_studio
    final = observed.get(timeout=50)
    assert final.get("requests") == [
        ["account.create", name, approved]
        for name in ("new-admin", "new-agent") for approved in (False, True)
    ]
    assert final["approvals"] == ["account.create", "account.create"]
    assert {row["username"]: row["role"] for row in accounts.list() if row["username"].startswith("new-")} == {
        "new-admin": "admin", "new-agent": "agent",
    }


NO_UNLOCK = SCENARIO + r"""
  await logout();
  await observe({probe:'preset'});
  const fetch = win.fetch;
  let filtered = false;
  win.fetch = async (url, options) => {
    const reply = await fetch(url, options);
    if (url !== '/api/catalog') return reply;
    const data = await reply.json();
    filtered = data.commands.some(item => item.id === 'account.unlock');
    data.commands = data.commands.filter(item => item.id !== 'account.unlock');
    return win.Response.json(data);
  };
  await login('Curator');
  await open('curator', false, false);
  check(filtered && q('#account-unlock').disabled && q('#account-unlock-name').disabled, 'catalog gates unlock');
  await observe({names:names(), requests, approvals});
"""


@pytest.mark.parametrize("live_studio", [NO_UNLOCK], indirect=True, ids=["no-unlock"])
def test_admin_without_catalog_unlock_sees_only_their_own_account(live_studio):
    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "preset"}
    accounts.create("curator", role="admin", password="Curator-Test-12345")
    resume.set()
    assert observed.get(timeout=45) == {"names": ["curator"], "requests": [], "approvals": []}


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
  let release;
  const gate = new Promise(resolve => release = resolve);
  for (const user of ['Alice','Owner','Curator','Bob']) {
    if (user !== 'Alice') await login(user);
    check(['root.status','library-installer.list','mailbox.put','asset.resolve'].every(listed), 'shared commands');
    const row = roles[user] = {
      catalog:['root.audit','library-installer.install','library-installer.uninstall'].map(listed)
    };
    await visit('libraries');
    await wait('workspace library', () => q('#library-rows').innerText.includes('sample-sales'));
    check(!q('#library-tables') && visible(q('#library-rows')), 'one library list');
    row.install = ['#library-browse','#library-file','#library-install'].map(id => visible(q(id)));
    row.uninstall = visible(q('[data-uninstall="sample-sales"]'));
    if (user === 'Curator') {
      win.fetch = async (url, options) => {
        const reply = await send(url, options);
        const stage = url.startsWith('/api/packages/stage');
        if (!stage && !(url === '/api/execute' && JSON.parse(options.body).command === 'root.audit')) return reply;
        const data = await reply.json();
        check(reply.ok && (stage ? data.path : data.ok), 'real staff reply');
        pending.push(stage ? 'stage' : 'audit');
        await gate;
        return win.Response.json(data);
      };
      const files = new win.DataTransfer();
      files.items.add(new win.File(['fixture'], 'draft.whl'));
      q('#library-picker').files = files.files;
      q('#library-picker').dispatchEvent(new win.Event('change'));
      q('#library-file').value = 'private/draft.whl';
    }
    await visit('root');
    await wait('read status', () => q('#root-status dl'));
    row.audit = ['#root-audit-limit','#root-audit-verify','#root-audit'].map(id => visible(q(id)));
    if (user === 'Curator') {
      q('#root-audit-limit').value = '3';
      q('#root-audit-verify').click();
      q('#root-audit').click();
      await wait('pending replies', () => pending.length === 2);
    }
    if (user !== 'Bob') {
      await reset();
      if (user === 'Curator') row.cleaned = !q('#library-file').value && !q('#root-status').textContent &&
        !q('#root-audit-verify').checked && q('#root-audit-limit').value === '20';
    }
  }
  release();
  await visit('assets');
  await wait('available asset plan', () => q('#asset-plan-library').textContent.includes('sample-sales'));
  check(visible(q('#asset-resolve-library')), 'extract from library');
  const clean = ['#root-audit-rows','#root-audit-detail','#library-detail','#library-status']
    .every(id => !q(id).textContent) && !q('#library-file').value;
  await observe({roles, pending:pending.sort(), clean});
"""


@pytest.mark.parametrize("live_studio", [ROOT_TOOLS], indirect=True, ids=["root-tools"])
def test_root_and_library_controls_follow_command_access(live_studio, tmp_path, record_property):
    from sales_library import _install

    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "libraries"}
    accounts.create("curator", "admin", password="Curator-Test-12345")
    _install(tmp_path, "https://example.invalid")
    resume.set()
    result = observed.get(timeout=55)
    record_property("root_tools", json.dumps(result))
    assert "error" not in result, result
    for user in ["Alice", "Owner", "Curator", "Bob"]:
        row = result["roles"][user]
        expected = user in {"Owner", "Curator"}
        assert row["catalog"] == row["install"] == row["audit"] == [expected] * 3
        assert row["uninstall"] is expected
    assert result["roles"]["Curator"]["cleaned"] and result["clean"]
    assert result["pending"] == ["audit", "stage"]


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
    from operon.libraries import list_libraries
    from sales_library import _install

    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "versions"}
    accounts.create("curator", "admin", password="Curator-Test-12345")
    for version in ["1.0.0", "2.0.0"]:
        _install(tmp_path, "https://example.invalid", version=version)
    resume.set()
    result = observed.get(timeout=40)
    versions = [item["version"] for item in list_libraries(tmp_path / "data")]
    record_property("library_removal", json.dumps({"installed": versions, "ui": result}))
    assert versions == ["2.0.0"]
    assert result == {"remaining": versions, "approvals": ["library-installer.uninstall"]}

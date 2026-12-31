"""Studio account changes and the one service URL in docs/protocol/remote-connection.md."""

import ssl

import httpx
import pytest

from test_studio_analysis_live import live_studio, studio_chrome


COMMON = r"""
  const el = id => doc.getElementById(id);
  const win = doc.defaultView;
  const send = win.fetch.bind(win), commands = [];
  const old = id => id.startsWith('remote.') || [
    'analysis.delegate', 'analysis.collect', 'analysis.cancel-remote', 'analysis.stage-file',
    'analysis.link', 'analysis.request-assets', 'analysis.request-plan', 'library-installer.install',
    'library-installer.deploy-assets', 'asset.resolve', 'asset.add', 'root.uninstall', 'root.update',
  ].includes(id);
  win.fetch = async (url, options) => {
    if (url === '/api/execute') commands.push(JSON.parse(options.body).command);
    return send(url, options);
  };
  const noDelegation = () => {
    check(!doc.querySelector('[data-remote-use],[data-remote-check],[data-remote-workspace],#run-target,#canvas-target'),
          'no other compute target');
    check(!commands.some(id => old(id) || id === 'analysis.submit' || id === 'analysis.run'), 'no implicit work');
  };
  const service = async account => {
    el('menu-remotes').click();
    await wait('service URL for ' + account, () => !el('page-remotes').hidden &&
      el('remote-workspace').textContent.endsWith(' · ' + account));
    check(el('studio-url').textContent === win.location.origin &&
          el('mcp-url').textContent === win.location.origin + '/mcp', 'one service URL');
    noDelegation();
  };
"""


NAMES = COMMON + r"""
  const page = el('page-workspace'), q = sel => page.querySelector(sel);
  const field = key => q('[data-' + key + ']'), idle = () => !page.hasAttribute('aria-busy');
  const item = name => [...page.querySelectorAll('[data-select-path]')].find(
    row => row.dataset.selectPath.split('/').filter(Boolean).pop() === name);
  const dialog = () => q('dialog[open]'), opened = () => dialog() && field('name-input') === doc.activeElement;
  const writes = [];
  const api = win.fetch;
  let releaseUsage;
  const holdUsage = new Promise(resolve => { releaseUsage = resolve; });
  win.prompt = () => {throw new Error('native prompt unavailable');};
  win.fetch = (url, options) => {
    if (url === '/api/execute' && JSON.parse(options.body).command === 'account.storage')
      return holdUsage.then(() => api(url, options));
    if (url.startsWith('/api/workspace/files?')) writes.push(new URL(url,win.location.origin).searchParams.get('action'));
    return api(url, options);
  };
  const submit = name => {
    field('name-input').value = name;
    field('name-input').dispatchEvent(new win.Event('input'));
    field('name-form').requestSubmit();
  };
  const create = async (button, name) => {
    field(button).click();
    await wait('prompt ' + name, opened);
    check(field('name-location').textContent === field('cwd').textContent, 'destination');
    check(!field('name-input').value, 'clear stale names');
    submit(name);
    await wait('created ' + name, () => idle() && !dialog() && item(name));
  };
  await workspacePage('workspace');
  await wait('home folder', () => idle() && field('cwd')?.textContent === '~/');
  const position = () => field('new').getBoundingClientRect().top;
  const usageLayout = () => [position(), field('usage').clientWidth, field('usage').clientHeight,
    field('usage').parentNode.clientWidth, win.getComputedStyle(field('usage')).lineHeight];
  const initialLayout = usageLayout();
  const beforeUsage = position();
  check(!field('usage').textContent, 'usage still pending');
  releaseUsage();
  await wait('account usage', () => field('usage').textContent);
  check(Math.abs(position() - beforeUsage) < 1, 'usage must not move the file controls ' + initialLayout + ' -> ' + usageLayout());
  field('new').click();
  await wait('name input', opened);
  submit('../elsewhere');
  check(dialog() && el('ws-name-error').textContent && !writes.length, 'reject paths');
  field('name-cancel').click();
  await wait('cancelled', () => !dialog() && idle());
  check(!writes.length, 'cancel did not create');
  await create('mkdir', '试用 资料');
  item('试用 资料').closest('tr').querySelector('.ws-dir').click();
  await wait('new folder', () => idle() && field('cwd').textContent.includes('试用 资料'));
  await create('new','空文件.txt');
  field('new').click();
  await wait('duplicate name', opened);
  submit('空文件.txt');
  await wait('duplicate rejected', () => opened() && el('ws-name-error').textContent);
  submit('另一份.txt');
  await wait('retry', () => !dialog() && idle() && item('另一份.txt'));
  item('空文件.txt').closest('tr').querySelector('button.ghost:not(.danger):nth-last-child(2)').click();
  await wait('rename', opened);
  check(field('name-input').value === '空文件.txt', 'existing name');
  submit('新名称.txt');
  await wait('renamed', () => idle() && item('新名称.txt') && !item('空文件.txt'));
  field('new').click();
  await wait('navigate with dialog open', opened);
  field('name-input').value = 'abandoned.txt';
  win.location.hash = '#/profile';
  await wait('closed on leave', () => !dialog() && idle() && !field('name-input').value);
  await logout();
  await login('Owner', 'canvas');
  await workspacePage('workspace');
  await wait('admin', () => idle() && field('root') && !field('root').hidden);
  field('root').click();
  await wait('root folder', () => idle() && field('cwd').textContent === '@root/');
  const restricted = () => {
    for (const key of ['mkdir','new','copy','cut','paste']) {
      check(field(key).disabled && field(key).hidden, 'shared ' + key);
      field(key).click();
    }
    check(!dialog() && !q('[data-select-path]') && !field('upload').disabled, 'staging only');
  };
  restricted();
  [...page.querySelectorAll('.ws-dir')].find(b=>b.textContent.startsWith('operator-packages')).click();
  await wait('shared staging', () => idle() && field('cwd').textContent.startsWith('@root/operator-packages'));
  restricted();
  field('cli').click();
  check(!/mkdir|touch|New-Item/.test(field('log').textContent), 'shared help');
  for (const cmd of ['mkdir temp','touch file']) {
    field('cmd').value = cmd;
    field('prompt').requestSubmit();
    await wait('shared command refusal', () => idle() && field('note').classList.contains('error'));
  }
  field('ui').click();
  field('mine').click();
  await wait('personal again', () => idle() && field('cwd').textContent === '~/');
  check(!field('new').hidden && !field('mkdir').hidden && field('paste').disabled, 'personal controls');
  await create('new','记录.txt');
  item('记录.txt').click();
  field('cut').click();
  check(!field('paste').disabled, 'personal cut');
  field('root').click();
  await wait('clear clipboard', () => idle() && field('cwd').textContent === '@root/');
  restricted();
  await observe({writes});
"""


@pytest.mark.parametrize("live_studio", [NAMES], indirect=True, ids=["embedded-browser"])
def test_workspace_names_do_not_require_native_prompts(live_studio):
    observations, _, _, _ = live_studio
    result = observations.get(timeout=45)
    assert result == {"writes": ["mkdir", "touch", "touch", "touch", "rename", "touch"]}, result


def timed_files(request):
    import os
    from operonsi import analysis
    from operonsi.accounts import Accounts
    from operonsi.file_browse import workspace_root

    root = request.getfixturevalue("tmp_path")
    accounts = Accounts(root / "data", root / "secrets")
    alice = analysis.Workspace(accounts.data_root, accounts.list(only="alice")[0], root=root)
    folder = workspace_root(alice) / "data"
    for index, name in enumerate(("b.txt", "c.txt", "a.txt")):
        file = folder / name
        file.write_text(name)
        os.utime(file, (1735689600 + index,) * 2)
    return SORTING


SORTING = COMMON + r"""
  const page = el("page-workspace"), field = key => page.querySelector("[data-" + key + "]");
  const idle = () => !page.hasAttribute("aria-busy");
  const names = () => [...page.querySelectorAll("[data-select-path]")].map(
    row => row.dataset.selectPath.split("/").pop()).join();
  await workspacePage("workspace");
  const folder = () => [...page.querySelectorAll(".ws-dir")].find(btn => btn.textContent === "data/");
  await wait("home", () => idle() && folder());
  folder().click();
  await wait("file names", () => idle() && names() === "a.txt,b.txt,c.txt");
  const order = async desc => {
    const sorted = desc ? "descending" : "ascending";
    await wait(sorted, () => idle() && field("sort-time").parentElement.getAttribute("aria-sort") === sorted);
    check(names() === (desc ? "a.txt,c.txt,b.txt" : "b.txt,c.txt,a.txt"), names());
    const time = page.querySelector("tbody time");
    check(time.dateTime === "2025-01-01T00:00:0" + (desc ? 2 : 0) + ".000Z" &&
          /\d\d:\d\d:\d\d/.test(time.textContent), "modified time " + time.dateTime);
  };
  field("sort-time").click();
  await order(true);
  field("sort-time").click();
  await order(false);
  const select = value => {
    field("sort").value = value;
    field("sort").dispatchEvent(new win.Event("change"));
  };
  select("name");
  await wait("restore alphabetical order", () => idle() && names() === "a.txt,b.txt,c.txt");
  select("modified");
  await order(true);
  field("order").click();
  await order(false);
  await observe({names:names()});
"""


@pytest.mark.parametrize("live_studio", [timed_files], indirect=True, ids=["modified"])
def test_workspace_time_header_and_sort_menu(live_studio):
    result = live_studio[0].get(timeout=45)
    assert result == {"names": "b.txt,c.txt,a.txt"}, result


SWITCH = COMMON + r"""
  const page = el('page-workspace');
  const field = key => page.querySelector('[data-' + key + ']');
  const idle = () => !page.hasAttribute('aria-busy');
  const file = name => page.querySelector('[data-select-path="~/data/' + name + '"]');
  const workspace = async name => {
    el('menu-workspace').click();
    const data = () => [...page.querySelectorAll('.ws-dir')].find(n => n.textContent === 'data/');
    await wait('own workspace', () => !page.hidden && idle() && data());
    check(field('root').hidden, 'no shared workspace');
    data().click();
    await wait('personal file ' + name, () => idle() && file(name));
  };
  await observe({probe:'setup'});
  await workspace('alice.txt');
  file('alice.txt').click();
  field('copy').click();
  check(!field('paste').disabled, 'initial clipboard');
  field('cli').click();

  // Delay only delivery of Alice's real, already received JSON. The new login uses its own URL session.
  let release, arrived = false;
  const hold = new Promise(done => release = done);
  const transport = win.fetch;
  win.fetch = async (url, options) => {
    const reply = await transport(url, options);
    if (url.startsWith('/api/workspace/text?') && !arrived) {
      const read = reply.json.bind(reply);
      reply.json = async () => {
        const body = await read();
        arrived = true;
        await hold;
        return body;
      };
    }
    return reply;
  };
  field('cmd').value = 'edit alice.txt';
  field('prompt').requestSubmit();
  await wait('first edit received', () => arrived);
  await logout();
  check(!page.children.length, 'workspace reset');
  await login('Bob','canvas');
  await workspace('bob.txt');
  check(field('paste').disabled && !file('alice.txt'), 'fresh clipboard and directory');
  field('cli').click();
  field('cmd').dispatchEvent(new win.KeyboardEvent('keydown', {key:'ArrowUp', bubbles:true}));
  check(!field('cmd').value && !field('log').textContent.includes('alice.txt'), 'fresh history');
  release();
  await new Promise(done => setTimeout(done, 50));
  check(field('editor').hidden && !page.querySelector('textarea').value && !field('editname').textContent,
        'late reply reopened the old editor');
  field('cmd').value = 'edit bob.txt';
  field('prompt').requestSubmit();
  await wait('current account editor', () => !field('editor').hidden && idle());
  check(page.querySelector('textarea').value === 'Bob document', 'own contents');
  field('cancel').click();
  await service('bob');
  await observe({probe:'disable'});
  el('refresh-remotes').click();
  await wait('disabled account signed out', () => !el('login-view').hidden);
  check(!el('whoami').textContent && !page.children.length && !el('remote-workspace').textContent,
        'disabled account workspace cleared');
  await login('Alice','canvas');
  await workspace('alice.txt');
  check(!file('bob.txt') && field('paste').disabled, 'original private files preserved');
  noDelegation();
  await observe({actor:el('whoami').textContent});
"""


@pytest.mark.parametrize("live_studio", [SWITCH], indirect=True, ids=["url-account-switch"])
def test_studio_account_switch_discards_late_workspace_reply_and_checks_revocation(live_studio, tmp_path):
    observations, resume, accounts, url = live_studio
    assert observations.get(timeout=35) == {"probe": "setup"}
    verify = ssl.create_default_context(cafile=str(tmp_path / "data/OperonSI-Trust.cer"))
    with httpx.Client(base_url=url, trust_env=False, verify=verify) as client:
        def login(name):
            reply = client.post("/api/auth/login", json={"account": name.lower(), "password": name + "-Test-12345"})
            return {"Authorization": "Bearer " + reply.raise_for_status().json()["token"]}

        for name in ("Alice", "Bob"):
            params = {"directory": "~/data/", "name": name.lower() + ".txt"}
            result = client.post("/api/workspace/upload", params=params, headers=login(name), content=name + " document")
            assert result.status_code == 201
        resume.set()
        ready = observations.get(timeout=35)
        assert ready == {"probe": "disable"}, ready
        owner = login("Owner")
        ticket = client.post("/api/elevated", headers=owner, json={
            "purpose": "account.disable", "password": "Owner-Test-12345"}).raise_for_status().json()["ticket"]
        command = {"command": "account.disable", "ticket": ticket,
                   "args": {"name": "bob", "created_at": accounts.list(only="bob")[0]["created_at"]}}
        assert client.post("/api/execute", headers=owner, json=command).raise_for_status().json()["ok"]
        resume.set()
        result = observations.get(timeout=35)
        assert result == {"actor": "alice"}, result
    assert not (accounts.data_root / "incoming").exists()


CATALOG = COMMON + r"""
  for (const account of ['alice','owner']) {
    if (account === 'owner') {
      await logout();
      await login('Owner','canvas');
    }
    await service(account);
    el('refresh-remotes').click();
    await wait('local service', () => el('remote-rows').textContent.includes('HTTP API'));
    win.location.hash = '#/commands';
    const ids = () => [...el('command-list').querySelectorAll('[data-id]')].map(n => n.dataset.id);
    const filter = text => {
      el('command-filter').value = text;
      el('command-filter').dispatchEvent(new win.Event('input', {bubbles:true}));
    };
    await wait('catalog', () => !el('page-commands').hidden && ids().includes('analysis.list'));
    for (const lang of ['en','zh']) {
      el('lang').value = lang;
      el('lang').dispatchEvent(new win.Event('change', {bubbles:true}));
      await wait('language ' + lang, () => doc.documentElement.lang.startsWith(lang));
      for (const query of ['', 'remote.', 'analysis.delegate', 'workspace.', 'asset.resolve']) {
        filter(query);
        check(!ids().some(id => old(id) || id.startsWith('workspace.')), 'retired command in search');
      }
      filter('');
      check(ids().includes('analysis.list'), 'active commands available');
    }
    noDelegation();
  }
  await observe({catalog:true});
"""


@pytest.mark.parametrize("live_studio", [CATALOG], indirect=True, ids=["one-url"])
def test_studio_shows_single_service_and_no_retired_commands_for_either_role(live_studio):
    observations, _, accounts, _ = live_studio
    result = observations.get(timeout=45)
    assert result == {"catalog": True}, result
    assert not (accounts.data_root / "incoming").exists()

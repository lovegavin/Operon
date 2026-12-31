"""Account switching in one Studio browser. See docs/protocol/identity.md."""

import json

import pytest

from operonsi import account_settings
from test_studio_analysis_live import live_studio, studio_chrome


KEY_FORM = r"""
  await workspacePage('profile');
  const el = id => doc.getElementById('token-' + id);
  await wait('credential form', () => el('name').getClientRects().length);
  const sizes = [];
  for (const kind of ['mcp', 'api']) {
    el('kind').value = kind;
    el('kind').dispatchEvent(new doc.defaultView.Event('change'));
    for (const width of [320, 420, 960, 1440]) {
      doc.defaultView.frameElement.width = width;
      const bounds = id => el(id).getBoundingClientRect();
      const box = bounds('name');
      sizes.push({kind, width, height:box.height, client:bounds('kind').height,
        access:bounds('preset').height, expiry:bounds('expires').height,
        fits:box.left >= 0 && box.right <= width && box.width > 0});
    }
  }
  await observe({sizes});
"""


@pytest.mark.parametrize("live_studio", [KEY_FORM], indirect=True, ids=["key-name"])
def test_credential_name_matches_single_line_selects(live_studio, record_property):
    observations, _, _, _ = live_studio
    result = observations.get(timeout=45)
    assert len(result.get("sizes", [])) == 8, result
    record_property("credential_form", json.dumps(result))
    for box in result["sizes"]:
        assert box["fits"] and 0 < box["height"] <= 40, box
        assert box["height"] == box["client"] == box["access"] == box["expiry"], box


PROFILE_ON_LOGIN = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  await workspacePage("profile");
  await wait("Alice's credentials", () => q("#token-account").value === "alice" &&
    q("#personal-mcp-status").textContent);
  await logout();
  const send = win.fetch.bind(win);
  const reads = [];
  let catalog, receipts, finished = false;
  win.fetch = async (url, options) => {
    if (url === "/api/execute") {
      const command = JSON.parse(options.body).command;
      if (command.endsWith("-token.list")) reads.push(command);
    }
    const reply = await send(url, options);
    if (url === "/api/catalog" && !catalog) await new Promise(done => { catalog = done; });
    if (url.startsWith("/api/receipts?") && !receipts) await new Promise(done => { receipts = done; });
    if (url.startsWith("/api/tasks?") && receipts) finished = true;
    return reply;
  };
  const signedIn = login("Owner", false, true);
  await wait("hold catalog", () => catalog);
  check(q("#app-view").hidden && !q("#token-account").value, "old controls exposed");
  catalog();
  await signedIn;
  await wait("owner controls before slow receipts", () => receipts && !q("#profile-mcp").hidden &&
    q("#token-account").value === "owner" && /独立连接|connects independently/.test(q("#personal-mcp-status").textContent));
  receipts();
  await wait("login refresh complete", () => finished);
  check(!q("#page-profile").hidden && !q("#token-client-config-text").textContent &&
    !q("#token-rows").textContent, "private credentials");
  await observe({reads:reads.sort()});
"""


@pytest.mark.parametrize("live_studio", [PROFILE_ON_LOGIN], indirect=True, ids=["late-catalog"])
def test_personal_credentials_are_ready_on_immediate_navigation(live_studio):
    assert live_studio[0].get(timeout=45) == {"reads": ["api-token.list", "mcp-token.list"]}


SWITCH_ACCOUNTS = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const send = win.fetch.bind(win), reads = [], writes = [], visits = [];
  win.fetch = async (url, options) => {
    const response = await send(url, options);
    if (url === '/api/preferences') {
      const {ok, preferences} = await response.clone().json();
      check(response.ok && ok && preferences, 'account preferences response');
      if (options?.method === 'POST') writes.push({patch:JSON.parse(options.body), preferences});
      else reads.push(preferences);
    }
    return response;
  };
  function settings() {
    const theme = q('#theme').value, language = q('#lang').value, root = doc.documentElement;
    check((root.dataset.theme ?? 'auto') === theme, 'applied theme');
    check(theme === 'auto' || win.getComputedStyle(root).colorScheme === theme, 'rendered color scheme');
    check(root.lang === (language === 'zh' ? 'zh-CN' : 'en'), 'applied language');
    const label = language === 'zh' ? '个性化' : 'Personalization';
    check(q('#menu-preferences').textContent.trim() === label &&
          q('#page-preferences h2').textContent.trim() === label, 'localized menu and heading');
    return {theme, language, start_page:q('#start-page').value};
  }
  async function visit(user, page) {
    if (visits.length) {
      await logout();
      check(!win.location.hash && !doc.documentElement.dataset.theme &&
            !q('#start-page').options.length && !q('#preferences-status').textContent, 'logout clears settings');
      await login(user);
    }
    await wait(user + ' landing page', () => q('#page-' + page).getClientRects().length);
    check(win.location.hash === '#/' + page && q('#whoami').textContent === user.toLowerCase(), 'initial route');
    const landing = settings();
    check(landing.start_page === page && !q('#preferences-status').textContent, 'restored start page');
    await workspacePage('preferences');
    for (const width of [320, 420, 760, 1280]) {
      win.frameElement.width = width;
      for (const label of doc.querySelectorAll('#page-preferences .profile-preference label')) {
        const range = doc.createRange();
        range.selectNodeContents(label);
        const select = label.control.getBoundingClientRect();
        check(range.getClientRects().length === 1 && label.getBoundingClientRect().right < select.left &&
          select.right <= width && select.width > 60, 'single-line preference ' + label.htmlFor + ' at ' + width);
      }
    }
    for (const name of ['accounts', 'update']) {
      check(q('#menu-' + name).hidden && !q('#start-page option[value="' + name + '"]'), 'private pages');
    }
    check(JSON.stringify(settings()) === JSON.stringify(landing), 'menu preserves restored preferences');
    visits.push({user, landing});
  }
  async function select(id, value) {
    const picker = q('#' + id), before = writes.length;
    check(picker.getClientRects().length && !picker.disabled && picker.value !== value, id + ' editable');
    picker.value = value;
    check(picker.value === value, id + ' available');
    picker.dispatchEvent(new win.Event('change', {bubbles:true}));
    await wait('saved ' + id, () => writes.length === before + 1 &&
      q('#preferences-status').textContent === (q('#lang').value === 'zh' ? '已保存到账户。' : 'Saved to your account.'));
    const rendered = settings();
    check(Object.entries(rendered).every(([key, val]) => writes[before].preferences[key] === val),
          'screen matches stored preferences');
  }
  await visit('Alice', 'canvas');
  await select('theme', 'dark');
  await select('lang', 'en');
  await select('start-page', 'capsules');
  await visit('Bob', 'canvas');
  await select('theme', 'light');
  await select('lang', 'en');
  await select('lang', 'zh');
  await select('start-page', 'receipts');
  await visit('Alice', 'capsules');
  await visit('Bob', 'receipts');
  await observe({reads, writes, visits});
"""


@pytest.mark.parametrize("live_studio", [SWITCH_ACCOUNTS], indirect=True, ids=["same-browser"])
def test_studio_restores_each_accounts_appearance_language_and_start_page(live_studio, record_property):
    observations, _, accounts, _ = live_studio
    result = observations.get(timeout=45)
    defaults = {"theme": "auto", "language": "zh", "start_page": "canvas"}
    alice = {"theme": "dark", "language": "en", "start_page": "capsules"}
    bob = {"theme": "light", "language": "zh", "start_page": "receipts"}
    assert result.get("visits") == [
        {"user": "Alice", "landing": defaults}, {"user": "Bob", "landing": defaults},
        {"user": "Alice", "landing": alice}, {"user": "Bob", "landing": bob},
    ], result
    assert result["reads"] == [defaults, alice, bob]
    assert [item["patch"] for item in result["writes"]] == [
        {"theme": "dark"}, {"language": "en"}, {"start_page": "capsules"},
        {"theme": "light"}, {"language": "en"}, {"language": "zh"}, {"start_page": "receipts"},
    ]
    data = accounts.data_root
    for name, expected in (("alice", alice), ("bob", bob)):
        actor, = accounts.list(only=name)
        path = account_settings.settings_path(data, actor)
        document = json.loads(path.read_bytes())
        assert document["owner"] == path.stem and document["preferences"] == expected
        assert account_settings.read_preferences(data, actor) == expected
    record_property("studio_personal_settings", json.dumps(result))

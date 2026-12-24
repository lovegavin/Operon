"""Studio account list must show the transient lock flag, not only status.

account.list keeps ``status='active'`` when an account is temporarily locked
(the row also carries ``locked=True``). The status column and row actions
must both follow that effective state until an owner unlocks the account.

The effective state is computed for every row, before the manager-only action
branch: ordinary accounts (and manager-denied callers) still need the label.
"""

import json
from pathlib import Path

import pytest

from test_studio_analysis_live import live_studio, studio_chrome


APP = Path(__file__).resolve().parents[1] / "src" / "web" / "v0" / "studio" / "app.js"


def _account_row_renderer(source: str) -> str:
    start = source.index('$("#account-rows").innerHTML = state.accounts.map((row) => {')
    end = source.index('}).join("");', start)
    return source[start:end]


def test_locked_flag_overrides_active_status_for_every_account_row() -> None:
    source = APP.read_text(encoding="utf-8")
    renderer = _account_row_renderer(source)
    before_manager = renderer.split("if (manager) {", 1)[0]

    assert 'const stateName = String(row.status || "").toLowerCase();' in before_manager
    assert 'const displayState = row.locked ? "locked" : stateName;' in before_manager
    # A compute grant adds a second line to the cell. The effective state stays first.
    assert '<td>${esc(accountStatusLabel(displayState))}${row.compute_granted === true ?' in renderer
    assert 'if (!row.locked && stateName === "disabled") buttons.push' in renderer
    assert 'else if (role !== "owner" && !row.locked && stateName === "active") buttons.push' in renderer


def test_status_translations_cover_effective_locked_state() -> None:
    source = APP.read_text(encoding="utf-8")

    assert 'locked: L("已锁定", "Locked")' in source


# Use a fixture for the public flags. No sign-in failure is needed to test their presentation.
LOCKED_ROWS = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const fetch = win.fetch;
  let member = true;
  win.fetch = async (url, options) => {
    const reply = await fetch.call(win, url, options);
    if (url !== '/api/execute' || JSON.parse(options.body).command !== 'account.list') return reply;
    const data = await reply.json();
    const row = data.result.accounts.find(r => r.username === 'alice');
    check(row && row.status === 'active' && data.result.accounts.length === (member ? 1 : 3), 'account scope');
    row.locked = true;
    row.compute_granted = true;
    return new win.Response(JSON.stringify(data));
  };
  const snapshots = [];
  win.frameElement.height = 900;
  const accountRow = (name = 'alice') => [...doc.querySelectorAll('#account-rows tr')].find(row => row.cells[0].innerText === name);
  const actions = name => [...accountRow(name).querySelectorAll('[data-account-action]')].map(button => button.dataset.accountAction);
  const permissions = [];
  for (const user of ['alice', 'owner']) {
    if (user === 'alice') {
      win.location.hash = '#/accounts';
    } else {
      await logout();
      member = false;
      win.location.hash = '#/analysis';
      await login('Owner');
      q('#profile-menu-toggle').click();
      q('#menu-accounts').click();
    }
    await wait('account list', () => !q('#page-accounts').hidden && accountRow());
    for (const lang of ['zh', 'en']) {
      q('#lang').value = lang;
      q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
      const expected = lang === 'en' ? 'Locked' : '已锁定';
      await wait('locked flag', () => accountRow()?.cells[2].innerText.startsWith(expected));
      const row = accountRow();
      const status = row.cells[2].innerText;
      check(row.cells[2].firstChild.textContent === expected, 'effective state comes first');
      check(status.includes(lang === 'en' ? 'Compute access granted' : '已授权委托计算'), 'grant retained');
      check(!row.querySelector('[data-account-action=enable], [data-account-action=disable], [data-limits-for]'),
            'no active or disabled actions');
      check(member ? !row.querySelector('button') : row.querySelector('[data-account-action=unlock]'),
            'unlock control only for owner');
      if (!member) {
        const owner = actions('owner'), bob = actions('bob');
        check(accountRow('owner').querySelector('[data-reset-password=owner]') &&
              owner.includes('grant-compute'), 'retain password and compute controls');
        check(!owner.includes('delete') && !owner.includes('disable'), 'owner cannot be deleted or disabled');
        check(bob.includes('delete') && bob.includes('disable'), 'ordinary account remains manageable');
        permissions.push({lang, owner, bob});
      }
      for (const width of [320, 540, 800, 1240]) {
        win.frameElement.width = width;
        const root = doc.documentElement;
        snapshots.push([user, lang, width, root.clientWidth, root.scrollWidth]);
      }
    }
  }
  await observe({snapshots, permissions});
"""


@pytest.mark.parametrize("live_studio", [LOCKED_ROWS], indirect=True, ids=["active-with-grant"])
def test_chrome_shows_temporary_lock_and_compute_grant_together(live_studio, record_property):
    seen = live_studio[0].get(timeout=45)
    assert not seen.get("error"), seen
    assert len(seen["snapshots"]) == 16
    assert [row["lang"] for row in seen["permissions"]] == ["zh", "en"]
    record_property("account_actions", json.dumps(seen["permissions"]))
    record_property("locked_rows", json.dumps(seen["snapshots"]))
    assert not [row for row in seen["snapshots"] if row[3] != row[4]]

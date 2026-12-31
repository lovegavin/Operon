"""Check the temporary lock display and account authority from docs/protocol/identity.md."""

import json
from pathlib import Path

import pytest

from test_studio_account_roles_live import _curator, _lock
from test_studio_analysis_live import live_studio, studio_chrome


APP = Path(__file__).resolve().parents[1] / "src" / "web" / "v0" / "studio" / "app.js"


def _account_row_renderer(source: str) -> str:
    start = source.index('$("#account-rows").innerHTML = state.accounts.map((row) => {')
    end = source.index('}).join("");', start)
    return source[start:end]


def test_locked_flag_overrides_active_status_for_every_account_row() -> None:
    source = APP.read_text(encoding="utf-8")
    renderer = _account_row_renderer(source)
    before_manager = renderer.split("if (manager", 1)[0]

    assert 'const stateName = String(row.status || "").toLowerCase();' in before_manager
    assert 'const displayState = row.locked ? "locked" : stateName;' in before_manager
    assert '<td>${esc(accountStatusLabel(displayState))}</td>' in renderer
    assert 'if (row.locked) action("unlock",' in renderer
    assert "data-limits-for" not in renderer


def test_status_translations_cover_effective_locked_state() -> None:
    source = APP.read_text(encoding="utf-8")

    assert 'locked: L("已锁定", "Locked")' in source


LOCKED_ROWS = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const snapshots = [], permissions = [];
  win.frameElement.height = 900;
  const accountRow = name => [...doc.querySelectorAll('#account-rows tr')].find(row => row.cells[0].innerText === name);
  const actions = name => [...accountRow(name).querySelectorAll('[data-account-action]')]
    .map(button => button.dataset.accountAction).sort();
  check(q('#menu-accounts').hidden, 'ordinary accounts have no management entry');
  await logout();
  await observe({probe:'preset'});
  await login('Owner', 'canvas');
  await workspacePage('accounts');
  await wait('account list', () => !q('#page-accounts').hidden && accountRow('alice') && q('#limits-user'));
  for (const lang of ['zh', 'en']) {
    q('#lang').value = lang;
    q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
    const expected = lang === 'en' ? 'Locked' : '已锁定';
    await wait('locked flag', () => accountRow('alice')?.cells[2].innerText === expected);
    const row = accountRow('alice');
    check(!row.querySelector('[data-limits-for]') && row.querySelector('[data-reset-password=alice]'),
          'locked account has a password reset without compute controls');
    check(!accountRow('owner').querySelector('button'), 'ownership holder protected');
    check(accountRow('bob').cells[2].innerText === (lang === 'en' ? 'Active' : '正常'), 'active peer');
    permissions.push({lang, alice:actions('alice'), bob:actions('bob'), curator:actions('curator'),
                      limits:[...q('#limits-user').options].map(item => item.value).sort()});
    for (const width of [320, 540, 800, 1240]) {
      win.frameElement.width = width;
      const root = doc.documentElement;
      snapshots.push(['owner', lang, width, root.clientWidth, root.scrollWidth]);
    }
  }
  await observe({snapshots, permissions});
"""


@pytest.mark.parametrize("live_studio", [LOCKED_ROWS], indirect=True, ids=["active-locked"])
def test_chrome_shows_temporary_lock_and_only_permitted_controls(live_studio, record_property):
    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {"probe": "preset"}
    _curator(accounts)
    _lock(accounts, "alice")
    resume.set()
    seen = observed.get(timeout=45)
    assert not seen.get("error"), seen
    alice, = accounts.list(only="alice")
    assert alice["status"] == "active" and alice["locked"]
    assert len(seen["snapshots"]) == 8
    assert seen["permissions"] == [
        {"lang": lang, "alice": ["delete", "disable", "unlock"], "bob": ["delete", "disable", "set-role"],
         "curator": ["delete", "disable", "set-role", "transfer-owner"],
         "limits": ["alice", "bob", "curator", "owner"]}
        for lang in ("zh", "en")
    ]
    record_property("account_actions", json.dumps(seen["permissions"]))
    record_property("locked_rows", json.dumps(seen["snapshots"]))
    assert not [row for row in seen["snapshots"] if row[3] != row[4]]

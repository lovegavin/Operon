"""The saved-plan list never guesses that a partial result is complete."""

import json
import pytest

from test_saved_plan_inventory import selection
from test_studio_analysis_live import live_studio, studio_chrome


PARTIAL = r"""
  const win = doc.defaultView, q = s => doc.querySelector(s);
  const warning = () => q('#asset-saved-warning');
  const rows = () => [...doc.querySelectorAll('#asset-saved-rows .asset-plan-row')];
  const status = () => q('#asset-saved-status').textContent;
  const language = lang => {
    q('#lang').value = lang;
    q('#lang').dispatchEvent(new win.Event('change',{bubbles:true}));
  };
  const refresh = async expected => {
    q('#asset-saved-refresh').click();
    await wait('refreshed ' + expected, () => rows().length === expected && /已读取|Loaded/.test(status()));
  };
  await observe({probe:'prepare'});
  q('#nav a[href="#/assets"]').click();
  await wait('visible plans', () => status().includes('已读取'));
  const read = () => ({warning:warning()?.innerText || '',ids:rows().map(row => row.dataset.planId),
                       text:q('#asset-saved-rows').innerText});
  const zh = read();
  language('en');
  const en = read();
  check(rows().length === 1, 'single intact entry');
  rows()[0].querySelector('[data-asset-plan-action="edit"]').click();
  await wait('intact editor', () => !q('#asset-plan-editor').hidden);
  q('#asset-plan-verify').click();
  await wait('missing', () => q('#asset-verification [data-asset-check="missing"]'));
  check(!q('#asset-deployment') || q('#asset-deployment').hidden, 'ordinary reader');
  await observe({probe:'restore',zh,en});
  await refresh(2);
  check(warning()?.hidden && !warning().textContent, 'no stale warning after repair');
  check(q('#asset-verification [data-asset-check="missing"]'), 'unchanged verification');
  await observe({probe:'both'});
  await refresh(0);
  const none = read();
  check(q('#asset-plan-verify').disabled &&
        !q('#asset-verification [data-asset-check]'), 'old results no longer attributed');
  await logout();
  check(warning().hidden && !warning().textContent, 'no previous warning');
  win.location.hash = '#/analysis';
  await login('Bob');
  q('#nav a[href="#/assets"]').click();
  await wait('other account', () => status().includes('Loaded'));
  const other = read();
  await observe({none,other});
"""


@pytest.mark.parametrize("live_studio", [PARTIAL], indirect=True, ids=["partial"])
def test_partial_plan_warning_survives_language_switch_then_clears_after_repair(live_studio, record_property):
    from operonsi.assets.plan import plan_path

    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=45) == {"probe": "prepare"}
    first = selection(accounts, "alice", "table.m49_region")
    second = selection(accounts, "alice", "table.group", "table.m49_region")
    bob = selection(accounts, "bob", "table.group")
    damaged = plan_path(accounts.data_root, second["plan_id"])
    saved = damaged.read_bytes()
    damaged.chmod(0o600)
    damaged.write_bytes(b'{"hidden":"never-render-0099"')
    resume.set()
    partial = observations.get(timeout=45)
    assert partial.get("probe") == "restore", partial
    for lang in ("zh", "en"):
        assert partial[lang]["ids"] == [first["plan_id"]]
    assert "不完整" in partial["zh"]["warning"] and "incomplete" in partial["en"]["warning"]
    damaged.write_bytes(saved)
    resume.set()
    assert observations.get(timeout=30) == {"probe": "both"}
    only = plan_path(accounts.data_root, first["plan_id"])
    only.chmod(0o600)
    only.write_bytes(b"not-a-plan")
    damaged.write_bytes(b"invalid")
    resume.set()
    final = observations.get(timeout=45)
    assert "none" in final and not final["none"]["ids"], final
    assert "incomplete" in final["none"]["warning"]
    assert "yet" not in final["none"]["text"]
    assert final["other"]["ids"] == [bob["plan_id"]]
    assert second["plan_id"] not in str([partial, final]) and "never-render-0099" not in str([partial, final])
    record_property("studio_partial_plans", json.dumps([partial, final], ensure_ascii=False))

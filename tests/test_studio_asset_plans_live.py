"""Browser checks for docs/protocol/asset-plan.md."""

import json

import pytest

from operon.assets.plan import finalize_plan, load_plan, publish_plan
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def saved_library(tmp_path):
    plan = finalize_plan({
        "schema": "asset-plan/1",
        "source": {"type": "library", "name": "demo", "library_version": "1.2.0"},
        "created_by": {"username": "alice"},
        "operators": {"group": ["regions@any@1.0"], "report": []},
        "entries": [{"id": "regions", "version": "1.0", "kind": "resource",
                     "platform": "any", "unpack": "none", "size": 7, "sha256": "a" * 64,
                     "sources": [{"kind": "http", "url": "https://example.invalid/regions.csv"}]}],
    })
    return publish_plan(tmp_path / "data", plan)


INSPECT = r"""
  const q = selector => doc.querySelector(selector);
  const el = name => q('#asset-' + name);
  const assets = async () => {
    q('#nav a[href="#/assets"]').click();
    await wait('saved plans', () => !q('#page-assets').hidden && el('saved-count').textContent);
  };
  await assets();
  const edit = () => q('[data-asset-plan-action="edit"]');
  await wait('own saved plan', edit);
  edit().click();
  const rows = () => [...doc.querySelectorAll('[data-asset-dep-view]')];
  await wait('operator references', () => !el('plan-editor').hidden && rows().length === 2);
  check(el('plan-run').disabled && !el('plan-save').disabled, 'ordinary account');
  check(!el('dep-editor-requirements') && !el('dep-editor-apply'), 'no environment controls');
  rows()[0].click();
  const panel = el('dep-editor'), title = el('dep-editor-title'), keys = el('dep-editor-selector');
  check(!panel.hidden && title.innerText.includes('demo.group') && title.innerText.includes('1.2.0'),
    'inspect operator from library');
  check(keys.innerText.includes('regions@any@1.0') && !panel.querySelector('input,textarea,select'),
    'read-only references');
  el('dep-filter').value = 'report';
  el('dep-filter').dispatchEvent(new Event('input', {bubbles:true}));
  check(rows().length === 1 && panel.hidden && !keys.textContent, 'filter clears stale references');
  rows()[0].click();
  check(title.innerText.includes('report') && !keys.querySelector('li'), 'no assets');
  el('deps-toggle').click();
  check(panel.hidden && !keys.textContent && el('deps-list').hidden, 'collapse');
  el('deps-toggle').click();
  rows()[0].click();
  el('dep-editor-cancel').click();
  check(panel.hidden && rows()[0].getAttribute('aria-expanded') === 'false', 'close details');
  el('plan-save').click();
  await wait('save sources', () => !el('plan-save').disabled && !el('plan-edit-status').hidden);
  check(!el('plan-edit-status').classList.contains('error'), el('plan-edit-status').textContent);
  const saved = el('plan-edit-status').textContent;
  await logout();
  check(!keys.textContent && !title.textContent && !el('saved-rows').textContent, 'logout clears assets');
  doc.defaultView.location.hash = '#/analysis';
  await login('Bob');
  await assets();
  check(!edit() && el('plan-editor').hidden && !keys.textContent, 'second account cannot see plan');
  await observe({saved});
"""


@pytest.mark.parametrize("live_studio", [INSPECT], indirect=True, ids=["asset-references"])
def test_operator_assets_read_only_and_scoped_to_account(saved_library, live_studio, record_property):
    original = load_plan(saved_library)
    observed = live_studio[0].get(timeout=40)
    assert original["plan_id"] in observed.get("saved", ""), observed
    saved = load_plan(saved_library)
    assert saved["entries"] == original["entries"]
    assert saved["operators"] == original["operators"]
    assert saved["plan_id"] == saved["content_sha256"] == original["plan_id"]
    assert {"environment", "environments", "requirements"}.isdisjoint(saved)
    record_property("saved_plan", json.dumps(saved))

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


def _upload(name):
    return finalize_plan({
        "schema": "asset-plan/1",
        "source": {"type": "library", "name": name, "library_version": "1.0.0"},
        "created_by": {"username": "bob", "root_id": "foreign"},
        "operators": {"report": []}, "entries": [],
    })


UPLOAD = r"""
  const win = doc.defaultView;
  const el = name => doc.getElementById('asset-' + name);
  const assets = async () => {
    doc.querySelector('#nav a[href="#/assets"]').click();
    await wait('no saved plans', () => !doc.querySelector('#page-assets').hidden &&
      el('saved-count').textContent.includes('0 ') && !el('saved-rows').querySelector('button'));
  };
  await assets();
  el('upload-panel').querySelector('summary').click();
  const file = el('upload-file'), submit = el('upload-submit'), notice = el('upload-status');
  const pick = plan => {
    const transfer = new win.DataTransfer();
    transfer.items.add(new win.File([JSON.stringify(plan)], '表资产.json', {type:'application/json'}));
    file.files = transfer.files;
    file.dispatchEvent(new win.Event('change', {bubbles:true}));
    check(!submit.disabled && notice.hidden, 'can submit');
    submit.click();
  };
  const uploaded = async code => {
    await wait('upload response', () => !notice.hidden && !submit.disabled);
    check(notice.textContent.includes(code), notice.textContent);
    return notice.textContent;
  };
  const original = __FIRST__;
  pick({...original, source:{...original.source, name:'changed'}});
  const invalid = await uploaded('asset_plan_id_mismatch');
  check(el('plan-editor').hidden && !el('saved-rows').querySelector('button'), 'invalid not saved');
  pick(original);
  const saved = await uploaded('alice');
  check(!file.value && !el('plan-editor').hidden && el('plan-run').disabled && !el('plan-save').disabled,
        'own file can be edited but not deployed');
  pick(original);
  const duplicate = await uploaded('asset_plan_exists');
  check(el('saved-rows').querySelectorAll('[data-asset-plan-action="edit"]').length === 1, 'one file');
  const real = win.fetch.bind(win);
  let release, received, delivered;
  const blocked = new Promise(resolve => { release = resolve; });
  win.fetch = async (...args) => {
    const response = await real(...args);
    if (String(args[0]).endsWith('/api/asset-plans/save')) {
      received = await response.clone().json();
      await blocked;
      delivered = true;
    }
    return response;
  };
  pick(__SECOND__);
  await wait('second response', () => received?.plan?.plan_id);
  await logout();
  doc.defaultView.location.hash = '#/analysis';
  await login('Bob');
  await assets();
  release();
  await wait('late response released', () => delivered);
  await new Promise(resolve => win.requestAnimationFrame(() => win.requestAnimationFrame(resolve)));
  check(!file.value && !submit.disabled && notice.hidden && !notice.textContent &&
        el('plan-editor').hidden && !el('saved-rows').querySelector('button') &&
        !doc.querySelector('#page-assets').textContent.includes(received.plan.plan_id), 'account changed');
  await observe({invalid, saved, duplicate, late:received.plan.plan_id});
""".replace("__FIRST__", json.dumps(_upload("first"))).replace("__SECOND__", json.dumps(_upload("second")))


@pytest.mark.parametrize("live_studio", [UPLOAD], indirect=True, ids=["asset-upload"])
def test_upload_and_delayed_response_after_login(tmp_path, live_studio, record_property):
    observed = live_studio[0].get(timeout=45)
    assert "late" in observed, observed
    plans = [load_plan(p) for p in (tmp_path / "data/asset-plans").glob("*.json")]
    assert len(plans) == 2
    assert {doc["source"]["name"] for doc in plans} == {"first", "second"}
    for doc in plans:
        assert doc["created_by"]["username"] == "alice"
        assert doc["created_by"]["account_created_at"]
        assert doc["plan_id"] in observed["saved" if doc["source"]["name"] == "first" else "late"]
    record_property("asset_upload", json.dumps(observed, ensure_ascii=False))

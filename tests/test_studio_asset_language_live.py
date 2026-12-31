"""Browser feedback on saved plans, per docs/protocol/asset-plan.md."""

import json

import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_stage_file_live import CHECK_VIEW
from test_table_asset_downloads import published


PLAN_PROGRESS = CHECK_VIEW + r"""
  frame.width = 1080;
  const el = name => doc.getElementById('asset-' + name);
  const submit = el('plan-run'), savePlan = el('plan-save');
  const card = await openPlan();
  const operator = () => q('#asset-operators input[value="table.m49_region"]');
  const picker = operator();
  const desc = picker.closest('label').querySelector('.asset-operator-title');
  const findings = [];
  const scan = async (phase, lang) => {
    language(lang);
    await new Promise(resolve => setTimeout(resolve, 80));
    const nodes = ['status','saved-count','saved-status','saved-rows','plan-edit-status','editor-title',
                   'operators','operator-count','plan-library','plan-capsule','resolve-library','resources-list',
                   'editor-note','verification','dependencies'];
    const left = [];
    for (const name of nodes) {
      const item = el(name);
      if (!item || !item.getClientRects().length) continue;
      const attrs = [...item.querySelectorAll('[title], [aria-label]')].flatMap(n => [n.title, n.ariaLabel]);
      // The selected filename is user content; its visible name and tooltip must survive translation.
      const text = [item.innerText, item.title, ...attrs].join(' ').replaceAll('下载 (1).csv', '');
      if (name === 'resources-list' && phase === 'selection') {
        const file = item.querySelector('.canvas-file-status');
        check(file.innerText === '下载 (1).csv' && file.title === file.innerText, 'preserve the original filename');
      }
      if (lang === 'en' && /[\u3400-\u9fff]/.test(text)) left.push(name);
    }
    findings.push({phase,lang,left, checked:picker===operator() && picker.checked,
      translated:desc.textContent.includes(lang === 'en' ? 'UN M49' : '联合国 M49'),
      saved:el('saved-status').textContent, notice:el('plan-edit-status').textContent,
      extraction:el('status').textContent});
  };
  await scan('extracted','en');
  pick(card);
  await wait('selection', () => !ready(card).disabled);
  await scan('selection','zh');
  await scan('selection','en');
  check(card.isConnected && !ready(card).disabled, 'keep selected file');
  ready(card).click();
  await wait('save reference', () => !submit.disabled);
  const workspace = message(card);
  const filter = el('operator-filter');
  filter.value = 'UN M49';
  filter.dispatchEvent(new win.Event('input', {bubbles:true}));
  const filtered = !picker.closest('label').hidden;
  filter.value = '';
  filter.dispatchEvent(new win.Event('input', {bubbles:true}));
  await scan('source','zh');
  q('[data-asset-resource-edit]').click();
  el('rs-path').value = 'draft.csv';
  await scan('draft','en');
  check(el('rs-path').value === 'draft.csv', 'preserve pending path');
  q('[data-asset-resource-cancel]').click();
  savePlan.click();
  await wait('saved plan', () => !savePlan.disabled);
  await scan('saved','zh');
  await scan('saved','en');
  submit.click();
  await wait('prompt', () => q('#credential-dialog').open);
  const confirmation = q('#credential-detail').innerText;
  q('#credential-cancel').click();
  await wait('cancel', () => !submit.disabled);
  await scan('cancelled','zh');
  await scan('cancelled','en');
  submit.click();
  await wait('prompt', () => q('#credential-dialog').open);
  q('#credential-input').value = 'Owner-Test-12345';
  q('#credential-confirm').click();
  await wait('accepted', () => !submit.disabled && el('plan-edit-status').textContent.includes('task1_'));
  await scan('submitted','en');
  await scan('submitted','zh');
  await scan('submitted','en');
  await observe({findings, filtered, workspace, localized:!(/[\u3400-\u9fff]/.test(confirmation))});
"""


@pytest.mark.parametrize("live_studio", [PLAN_PROGRESS], indirect=True, ids=["feedback"])
def test_plan_feedback_and_picker_follow_active_language(published, live_studio, tmp_path, record_property):
    import re
    from operonsi import command_tasks

    from runtime_assets import runtime_path
    owner = tmp_path / "data/workspaces/owner"
    owner.mkdir(exist_ok=True, parents=True)
    (owner / "independent.zip").write_bytes(runtime_path().read_bytes())
    seen = live_studio[0].get(timeout=60)
    assert "findings" in seen, seen
    record_property("asset_feedback", json.dumps(seen, ensure_ascii=False))
    assert not [(x["phase"], x["left"]) for x in seen["findings"] if x["left"]]
    assert all(x["translated"] and x["checked"] for x in seen["findings"])
    assert seen["filtered"] and seen["localized"]
    assert "workspace" in seen["workspace"].lower() and "verified" in seen["workspace"].lower()
    assert len(seen["findings"]) == 12
    tasks = command_tasks.list_tasks(tmp_path / "data")
    assert len(tasks) == 1
    for item in seen["findings"]:
        english = item["lang"] == "en"
        assert (("Loaded" if english else "已读取") in item["saved"])
        assert bool(re.search(r"\b[a-f0-9]{64}\b", item["extraction"]))
        if item["phase"] == "cancelled":
            assert ("cancelled" if english else "已取消部署") in item["notice"]
        if item["phase"] == "submitted":
            assert tasks[0]["task_id"] in item["notice"]


DELAYED = CHECK_VIEW + r"""
  const el = name => doc.getElementById('asset-' + name);
  const resolve = el('resolve-library'), status = el('status'), notices = [];
  const send = win.fetch.bind(win);
  let release, received = 0, saved = '';
  win.fetch = async (url, options) => {
    const reply = await send(url, options);
    if (url === '/api/execute' && JSON.parse(options.body).command === 'asset.resolve') {
      const body = await reply.clone().json();
      saved = body.result.plan.plan_id;
      received++;
      await new Promise(done => {release = done;});
    }
    return reply;
  };
  const opening = openPlan();
  await wait('server saved', () => release);
  language('en');
  check(resolve.disabled && resolve.textContent.includes('Extracting') &&
        status.textContent.includes('1 operator '), 'pending language');
  release();
  const card = await opening;
  const expect = (en, text, label) => {
    check(!/[\u3400-\u9fff]/.test(text) === en && text.includes(label), text);
    notices.push(text);
  };
  expect(true, resolve.innerText, 'Extract asset plan');
  expect(true, status.innerText, saved);
  q('[data-asset-resource-edit]').click();
  el('rs-path').value = '../not-accepted.csv';
  q('[data-asset-resource-apply]').click();
  expect(true, el('plan-edit-status').innerText, 'relative');
  q('#nav a[href="#/analysis"]').click();
  await wait('other view', () => !q('#page-analysis').hidden);
  language('zh');
  q('#nav a[href="#/assets"]').click();
  await wait('back in assets', () => !q('#page-assets').hidden && el('saved-status').innerText.includes('已读取'));
  check(el('rs-path').value === '../not-accepted.csv', 'draft stays in editor');
  expect(false, el('plan-edit-status').innerText, '相对路径');
  expect(false, q('[data-link-label]').innerText, '相对路径');
  q('[data-asset-resource-cancel]').click();
  language('en');
  el('saved-id').value = saved;
  el('saved-load').click();
  await wait('reopened by id', () => el('saved-status').innerText.includes(saved));
  expect(true, el('saved-status').innerText, 'Opened plan');
  language('zh');
  expect(false, el('saved-status').innerText, '已载入');
  const picker = el('upload-file');
  el('upload-panel').querySelector('summary').click();
  const transfer = new win.DataTransfer();
  transfer.items.add(new win.File(['{"malformed":"internal-value"'], 'data.json', {type:'application/json'}));
  picker.files = transfer.files;
  picker.dispatchEvent(new win.Event('change', {bubbles:true}));
  el('upload-submit').click();
  await wait('local error', () => !el('upload-submit').disabled);
  expect(false, el('upload-status').innerText, '有效的 JSON');
  language('en');
  expect(true, el('upload-status').innerText, 'valid JSON');
  check(!el('upload-status').innerText.includes('internal-value'), 'no file data in the error');
  await logout();
  win.location.hash = '#/analysis';
  await login('Bob');
  language('zh');
  q('#nav a[href="#/assets"]').click();
  await wait('another account', () => !q('#page-assets').hidden && el('saved-count').textContent.includes('0 '));
  language('en');
  check(!q('#page-assets').textContent.includes(saved) && !el('plan-edit-status').textContent &&
        !el('upload-status').textContent && !el('status').textContent, 'account isolated');
  await observe({notices, received, saved});
"""


@pytest.mark.parametrize("live_studio", [DELAYED], indirect=True, ids=["delayed"])
def test_localize_delayed_save_while_away_and_clear_at_logout(published, live_studio, record_property):
    seen = live_studio[0].get(timeout=45)
    assert seen.get("received") == 1 and len(seen["notices"]) == 9 and len(seen["saved"]) == 64, seen
    record_property("asset_language_delay", json.dumps(seen, ensure_ascii=False))


LATE_LIST = CHECK_VIEW + r"""
  const card = await openPlan();
  const el = name => doc.getElementById('asset-' + name);
  const id = q('.asset-plan-row').dataset.planId;
  const send = win.fetch.bind(win);
  q('#nav a[href="#/analysis"]').click();
  await wait('other view', () => !q('#page-analysis').hidden);
  let release, returned=0;
  win.fetch = async (url, options) => {
    const reply = await send(url, options);
    if (url === '/api/execute' && JSON.parse(options.body).command === 'library-installer.list' && !release) {
      await reply.clone().json();
      await new Promise(done => {release = done;});
    }
    if (url === '/api/asset-plans') returned++;
    return reply;
  };
  q('#nav a[href="#/assets"]').click();
  await wait('deferred list', () => release);
  el('saved-id').value = id;
  el('saved-load').click();
  await wait('opened by id', () => el('saved-status').innerText.includes(id));
  language('en');
  const opened = el('saved-status').innerText;
  release();
  await wait('delayed list returned', () => returned);
  await new Promise(resolve => setTimeout(resolve,150));
  const later = el('saved-status').innerText;
  language('zh');
  const translated = el('saved-status').innerText;
  el('saved-refresh').click();
  await wait('manual refresh', () => returned === 2 && el('saved-status').innerText.includes('已读取'));
  await observe({opened, id, later, translated, returned});
"""


@pytest.mark.parametrize("live_studio", [LATE_LIST], indirect=True, ids=["late-list"])
def test_slow_page_entry_cannot_replace_manual_open_feedback(published, live_studio, record_property):
    seen = live_studio[0].get(timeout=50)
    assert "id" in seen and seen["returned"] == 2, seen
    record_property("deferred_asset_list", json.dumps(seen, ensure_ascii=False))
    assert seen["opened"] == seen["later"] and seen["id"] in seen["translated"]
    assert "Opened plan" in seen["later"] and "已载入" in seen["translated"]

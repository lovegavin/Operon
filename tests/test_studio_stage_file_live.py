"""Local file choice and independent approval, docs/protocol/asset-library.md."""

import json

import pytest

from test_stage_table_file import RAW
from test_studio_analysis_live import live_studio, studio_chrome
from test_table_asset_downloads import published


CHOOSE = r"""
  const win = doc.defaultView;
  const download = await fetch('/downloads/m49-regions.csv');
  check(download.ok, 'public release');
  const data = await download.arrayBuffer();
  check(data.byteLength === 68, 'downloaded size');
  const pick = (card, bytes=data) => {
    const file = card.querySelector('input[type=file]');
    const transfer = new win.DataTransfer();
    transfer.items.add(new win.File([bytes], '下载 (1).csv', {type:'text/csv'}));
    file.files = transfer.files;
    file.dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const ready = card => card.querySelector('button');
  const message = card => card.querySelector('[role=status]').textContent;
  const fileName = card => card.querySelector('.canvas-file-status').innerText;
"""


ANALYSIS = CHOOSE + r"""
  await click('library-files');
  const picker = () => field('sources').querySelector('.reference-picker');
  check(!picker() && field('link-controls').hidden, 'no administrator step');
  await logout();
  await login('Owner');
  await click('library-files');
  const card = picker(), [runtime, source] = field('sources').querySelectorAll('[data-digest]');
  check(runtime.placeholder.endsWith('.zip') && !runtime.value, 'runtime choice is empty');
  runtime.value = 'independent.zip';
  runtime.dispatchEvent(new win.Event('input', {bubbles:true}));
  check(card && card.textContent.includes('owner / m49-regions.csv') &&
        card.textContent.includes(source.dataset.digest), 'destination and digest');
  check(fileName(card) === '未选择文件', 'empty lookup picker');
  const send = win.fetch, calls = [];
  let lose, alter;
  win.fetch = async (url, options) => {
    const reply = await send.call(win, url, options);
    if (url !== '/api/execute') return reply;
    const {command, args} = JSON.parse(options.body);
    calls.push(command);
    if (command !== 'analysis.stage-file') return reply;
    check(args.csv === new TextDecoder().decode(data) && args.sha256 === source.dataset.digest &&
          !options.body.includes('下载 (1)'), 'only checked bytes');
    if (lose) {
      lose = false;
      return new win.Response((await reply.text()).slice(0, 6));
    }
    if (alter) {
      alter = false;
      const body = await reply.json();
      body.result.path = 'wrong.csv';
      return new win.Response(JSON.stringify(body));
    }
    return reply;
  };
  const stages = () => calls.filter(c => c === 'analysis.stage-file').length;
  const invalid = new Uint8Array(data.slice(0));
  invalid[0] = 0;
  for (const bytes of [data.slice(1), invalid]) {
    pick(card, bytes);
    await wait('refuse wrong file', () => message(card).includes('未发送'));
    check(ready(card).disabled && field('link').disabled && !stages(), 'did not send wrong file');
  }
  pick(card);
  await wait('verify locally', () => !ready(card).disabled);
  check(!stages() && !source.value && field('link').disabled, 'no send on selection');
  const language = doc.querySelector('#lang');
  language.value = 'en';
  language.dispatchEvent(new win.Event('change', {bubbles:true}));
  check(ready(card).textContent.includes('Save to my workspace') &&
        message(card).includes('Checked locally'), 'English, keep selected file');
  lose = true;
  ready(card).click();
  ready(card).click();
  await wait('truncated reply', () => message(card).includes('unconfirmed'));
  check(stages() === 1 && !source.value && field('link').disabled, 'unknown state');
  alter = true;
  ready(card).click();
  await wait('mismatched path', () => stages() === 2 && !ready(card).disabled);
  check(message(card).includes('unconfirmed') && !source.value && field('link').disabled, 'wrong receipt');
  ready(card).click();
  await wait('verified repeat', () => message(card).includes('reused'));
  check(fileName(card) === 'No file selected', 'save clears the lookup filename');
  check(stages() === 3 && source.value === 'm49-regions.csv' && !field('link').disabled &&
        !calls.includes('analysis.link') && !calls.includes('analysis.run'), 'stage separately');
  check(!JSON.stringify([win.localStorage, win.sessionStorage]).includes('code,region'), 'no stored contents');
  await observe({probe:'staged', calls:stages(), digest:source.dataset.digest});
  await click('link');
  check(!picker() && field('file-list').textContent.includes('Verified'), 'separately linked');
  check(calls.filter(c => c === 'analysis.link').length === 1, 'single link');
  await observe({verified:true});
"""


LATE = CHOOSE + r"""
  await logout();
  await login('Owner');
  await click('library-files');
  const card = field('sources').querySelector('.reference-picker');
  check(card, 'admin picker');
  const send = win.fetch;
  let release, sent = 0;
  win.fetch = async (url, options) => {
    const reply = await send.call(win, url, options);
    if (url === '/api/execute' && JSON.parse(options.body).command === 'analysis.stage-file') {
      sent++;
      await reply.clone().arrayBuffer();
      await new Promise(resolve => {release = resolve;});
    }
    return reply;
  };
  const source = field('sources').querySelectorAll('[data-digest]')[1];
  pick(card);
  source.value = '更换/大区.csv';
  source.dispatchEvent(new win.Event('input', {bubbles:true}));
  await new Promise(resolve => setTimeout(resolve, 150));
  check(ready(card).disabled && !sent, 'stale file read after path change');
  pick(card);
  await wait('new path', () => !ready(card).disabled);
  ready(card).click();
  await wait('in flight', () => release);
  await logout();
  await login('Bob');
  release();
  await new Promise(resolve => setTimeout(resolve, 250));
  check(!card.isConnected && !doc.querySelector('.reference-picker') &&
    !doc.body.textContent.includes('更换/大区.csv') && !field('sources').children.length &&
    field('link-controls').hidden && sent === 1, 'session isolation');
  await observe({signed_out:true, sent});
"""


@pytest.mark.parametrize("live_studio", [ANALYSIS, LATE], indirect=True, ids=["direct", "late"])
def test_stage_before_link_in_browser(published, live_studio, tmp_path, record_property):
    observations, resume, _, _ = live_studio
    before = observations.get(timeout=45)
    data = tmp_path / "data"
    assert not (data / "assets/blobs").exists()
    assert not list((data / "analysis").glob("*/inputs"))
    owner = data / "workspaces/owner"
    if before.get("signed_out") is True:
        assert before["sent"] == 1
        assert (owner / "更换/大区.csv").read_bytes() == RAW
        assert not (data / "workspaces/bob").exists()
        record_property("late_save", json.dumps(before))
        return
    assert before == {"probe": "staged", "calls": 3, "digest": published["sha256"]}
    source = owner / published["name"]
    assert source.read_bytes() == RAW and source.stat().st_nlink == 1
    from runtime_assets import runtime_path
    from scripts.build_operator_runtime import SHA256
    (owner / "independent.zip").write_bytes(runtime_path().read_bytes())
    resume.set()
    assert observations.get(timeout=30) == {"verified": True}
    assert (owner / "independent.zip").samefile(data / "assets/blobs" / SHA256)
    assert source.samefile(data / "assets/blobs" / published["sha256"])
    record_property("direct_link", json.dumps({**published, "calls": before["calls"], "separate_link": True}))


CHECK_VIEW = CHOOSE + r"""
  const q = selector => doc.querySelector(selector);
  const frame = win.frameElement;
  frame.height = 900;
  frame.width = 390;
  q('#profile-menu-toggle').click();
  check(q('#menu-accounts').hidden && q('#topbar-accounts').hidden, 'no owner entry for ordinary accounts');
  q('#profile-menu-toggle').click();
  await logout();
  await login('Owner');
  const language = lang => {
    q('#lang').value = lang;
    q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const openPlan = async () => {
    q('#nav a[href="#/assets"]').click();
    const option = () => q('#asset-operators input[value="table.m49_region"]');
    await wait('table library', () => q('#asset-plan-library').value === 'tables' && option());
    if (!option().checked) option().click();
    q('#asset-resolve-library').click();
    await wait('saved plan', () => !q('#asset-resolve-library').disabled &&
      q('#asset-resources-list .asset-download-sources') && q('[data-asset-plan-action="run"]'));
    check(!q('#asset-resources-list .reference-picker') &&
      doc.querySelectorAll('#asset-resources-list .asset-download-sources code').length === 4, 'public sources only');
    for (const [index, path] of ['independent.zip', 'm49-regions.csv'].entries()) {
      q('[data-asset-resource-edit="' + index + '"]').click();
      const box = q('#asset-rs-path');
      check(!box.value && !q('#asset-rs-urls'), 'blank private override');
      box.value = path;
      q('[data-asset-resource-apply="' + index + '"]').click();
    }
    q('#asset-plan-save').click();
    await wait('save user links', () => !q('#asset-plan-save').disabled &&
      !q('#asset-plan-verify').disabled && q('#asset-resources-list .reference-picker'));
    check(!q('#asset-plan-edit-status').classList.contains('error'), 'user links saved');
    return q('#asset-resources-list .reference-picker');
  };
"""


LAYOUT = CHECK_VIEW + r"""
  const phase = '__PHASE__';
  if (phase === 'analysis') await click('library-files');
  const card = phase === 'analysis' ? q('#analysis-sources .reference-picker') : await openPlan();
  pick(card);
  await wait('ready', () => !ready(card).disabled);
  const samples = [], issues = [];
  const fits = (width, lang, name) => {
    frame.width = width;
    const root = doc.documentElement;
    const top = q('.topbar').getBoundingClientRect();
    const note = item => issues.push([width, lang, name.length, item]);
    if (root.scrollWidth !== root.clientWidth) note('page ' + root.scrollWidth + '/' + root.clientWidth);
    let right = 0;
    for (const element of [q('.brand'), q('#connection'), q('#topbar-accounts'), q('#profile-menu-toggle')]) {
      const r = element.getBoundingClientRect();
      if (!r.width && element.id === 'topbar-accounts') continue;
      if (!r.width || r.x < right - 1 || r.right > root.clientWidth + 1 ||
          r.y < top.y - 1 || r.bottom > top.bottom + 1 || element.scrollWidth > element.clientWidth + 1)
        note(element.id || element.className);
      right = r.right;
    }
    const toggle = q('#profile-menu-toggle');
    toggle.click();
    const menu = q('#profile-menu').getBoundingClientRect();
    if (!q('#menu-accounts').getClientRects().length || menu.left < -1 || menu.right > root.clientWidth + 1)
      note('owner menu');
    toggle.click();
    for (const element of [card, ready(card), q('#asset-resolve-library'), q('#asset-resources-list'),
                           q('#asset-plan-run'), q('#analysis-link')]) {
      if (element.getClientRects().length && (element.scrollWidth > element.clientWidth + 1 ||
          element.tagName === 'BUTTON' && element.scrollHeight > element.clientHeight + 1))
        note(element.id || element.className || 'button');
    }
    samples.push([width, lang, name.length, root.clientWidth, root.scrollWidth]);
  };
  const who = q('#whoami'), identity = q('#menu-identity');
  const short = who.textContent, old = identity.textContent;
  for (const lang of ['en','zh']) {
    language(lang);
    await new Promise(resolve => setTimeout(resolve, 60));
    check(card.isConnected && !ready(card).disabled && card.querySelector('input').files.length === 1,
          'selection survives language switch');
    for (const name of [short, 'employee'.repeat(4)]) {
      who.textContent = identity.textContent = name;
      for (const width of [320, 390, 540, 680, 800, 1080, 1240]) fits(width, lang, name);
    }
    who.textContent = short;
    identity.textContent = old;
  }
  await observe({phase, issues, samples});
"""


@pytest.mark.parametrize("live_studio", [LAYOUT.replace("__PHASE__", name) for name in ("analysis", "plan")],
                         indirect=True, ids=["analysis", "plan"])
def test_file_layout_across_widths_and_languages(published, live_studio, record_property):
    seen = live_studio[0].get(timeout=45)
    assert not seen.get("error"), seen
    assert len(seen["samples"]) == 28
    record_property("layout_" + seen["phase"], json.dumps(seen))
    assert not seen["issues"], seen["issues"][:12]


PLAN_LABELS = CHECK_VIEW + r"""
  frame.width = 1080;
  const card = await openPlan();
  pick(card);
  await wait('local check', () => !ready(card).disabled);
  const labels = [];
  for (const lang of ['en', 'zh', 'en']) {
    language(lang);
    await new Promise(resolve => setTimeout(resolve, 90));
    const title = q('#asset-file-guidance')?.innerText || q('#asset-resources-list').previousElementSibling.innerText;
    check(fileName(card) === '下载 (1).csv' && fileName(card) === card.querySelector('input').files[0].name,
      'the local filename is independent of the language');
    const editor = q('#asset-plan-editor').innerText.replace(fileName(card), '');
    const info = q('#asset-saved-rows').innerText;
    labels.push({lang, title, count:q('#asset-res-count').textContent,
      untranslated:lang === 'en' && /[\u3400-\u9fff]/.test(editor + info),
      plural:editor.includes('2 assets') || editor.includes('2 resources'),
      selected:card.isConnected && !ready(card).disabled && card.querySelector('input').files.length === 1});
  }
  await observe({labels});
"""


@pytest.mark.parametrize("live_studio", [PLAN_LABELS], indirect=True, ids=["plan"])
def test_pinned_source_labels_survive_language_changes(published, live_studio, record_property):
    seen = live_studio[0].get(timeout=45)
    assert not seen.get("error"), seen
    record_property("source_labels", json.dumps(seen["labels"]))
    en, zh, again = seen["labels"]
    assert en == again and en["selected"] and zh["selected"]
    assert "relative" in en["title"].lower() and "absolute" not in en["title"].lower()
    assert "相对" in zh["title"] and "绝对" not in zh["title"]
    assert en["plural"] and not en["untranslated"] and "条" not in en["count"]


PREPARING = CHECK_VIEW + r"""
  const card = await openPlan();
  const rowRun = () => q('[data-asset-plan-action="run"]');
  const editPath = () => q('[data-asset-resource-edit]');
  const formRun = q('#asset-plan-run');
  const clear = card.querySelector('button.ghost');
  const send = win.fetch;
  let release, submitted = 0, prepared = 0;
  win.fetch = async (url, options) => {
    if (url === '/api/tasks' && options?.method === 'POST') submitted++;
    const reply = await send.call(win, url, options);
    if (url === '/api/execute' && JSON.parse(options.body).command === 'analysis.stage-file') {
      prepared++;
      await reply.clone().arrayBuffer();
      await new Promise(resolve => {release = resolve;});
    }
    return reply;
  };
  check(!rowRun().disabled && !formRun.disabled && !editPath().disabled, 'initial permissions');
  pick(card);
  await wait('ready', () => !ready(card).disabled);
  const selected = formRun.disabled && rowRun().disabled;
  clear.click();
  check(fileName(card) === '未选择文件', 'clear removes the lookup filename');
  check(!formRun.disabled && !rowRun().disabled && !prepared, 'clear local selection');
  pick(card);
  await wait('select again', () => !ready(card).disabled);
  ready(card).click();
  await wait('waiting on save', () => release);
  language('en');
  const locked = () => rowRun().disabled && formRun.disabled && editPath().disabled &&
    q('#asset-plan-save').disabled && q('#asset-editor-close').disabled && ready(card).disabled;
  const waiting = locked();
  q('#asset-saved-refresh').click();
  await wait('refresh rows', () => q('#asset-saved-status').textContent.includes('Loaded'));
  const refreshed = locked();
  if (waiting && refreshed) {
    editPath().click(); rowRun().click(); formRun.click(); q('#asset-editor-close').click();
    check(card.isConnected && !q('#credential-dialog').open && !q('#asset-rs-path'), 'no concurrent write');
  }
  release();
  await wait('confirmed', () => message(card).includes('verified') && !formRun.disabled);
  const released = !rowRun().disabled && !editPath().disabled && !q('#asset-plan-save').disabled &&
    !q('#asset-editor-close').disabled && clear.hidden;
  await observe({selected, waiting, refreshed, released, submitted, prepared});
"""


@pytest.mark.parametrize("live_studio", [PREPARING], indirect=True, ids=["plan"])
def test_preparation_and_deployment_do_not_overlap(published, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=45)
    assert not seen.get("error"), seen
    record_property("waiting_stage", json.dumps(seen))
    assert seen == dict(selected=True, waiting=True, refreshed=True, released=True, submitted=0, prepared=1)
    assert (tmp_path / "data/workspaces/owner" / published["name"]).read_bytes() == RAW
    assert not (tmp_path / "data/assets/blobs").exists()

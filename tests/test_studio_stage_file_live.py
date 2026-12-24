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
"""


ANALYSIS = CHOOSE + r"""
  await click('library-files');
  const picker = () => field('sources').querySelector('.reference-picker');
  check(!picker() && field('link-controls').hidden, 'no administrator step');
  await logout();
  await login('Owner');
  await click('library-files');
  const card = picker(), source = field('sources').querySelector('[data-digest]');
  check(card && card.textContent.includes('owner / m49-regions.csv') &&
        card.textContent.includes(source.dataset.digest), 'destination and digest');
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
  const source = field('sources').querySelector('[data-digest]');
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
    resume.set()
    assert observations.get(timeout=30) == {"verified": True}
    assert source.samefile(data / "assets/blobs" / published["sha256"])
    record_property("direct_link", json.dumps({**published, "calls": before["calls"], "separate_link": True}))

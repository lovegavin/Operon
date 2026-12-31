"""Studio selection on the serving root per docs/protocol/remote-connection.md."""

import hashlib
import json

import pytest

from operonsi import analysis
from test_analysis_files import put
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import SETUP, CHART
from test_studio_operator_catalog_live import official_library, tables


SELECT = r"""
  await observe({lease:'file'});
  const choose = () => inspector('[data-server-input]');
  const path = () => inspector('[data-server-path]');
  const picker = () => q('#server-input-picker[open]');
  check(!inspector('input[type=file], [data-input-text], [data-input-name], [data-reader-text], [data-connection="csv"]') &&
      visible(path()) && !path().value && visible(choose()), 'path and server picker only');
  const hint = inspector('[data-reader-format]');
  check(hint.innerText === '仅限 .csv' && visible(hint), 'explicit CSV extension');
  for (const text of ['a,b\n1,2', 'a\tb', 'not a path', '']) {
    const data = new win.DataTransfer();
    if (text) data.setData('text/plain', text);
    else data.items.add(new win.File(['browser-only'], 'secret.csv'));
    check(!path().dispatchEvent(new win.ClipboardEvent('paste', {bubbles:true,cancelable:true,clipboardData:data})),
      'reject clipboard file or content');
    check(!path().dispatchEvent(new win.DragEvent('drop', {bubbles:true,cancelable:true,dataTransfer:data})), 'reject drops');
    check(!path().value, 'no clipboard contents in path');
  }
  await selectServer(choose(), '子目录/收入.csv');
  check(path().value === '子目录/收入.csv' && path().title.startsWith('SHA-256 '), 'server path and digest');
  choose().click();
  const available = () => picker() && !picker().querySelector('[data-refresh]').disabled;
  await wait('resume folder', available);
  check(picker().querySelector('[data-folder]').textContent === '~/data/子目录/', 'reopen same folder');
  const beforeRefresh = picker().querySelector('.asset-file-name');
  check(beforeRefresh?.isConnected, 'folder has an entry');
  picker().querySelector('[data-refresh]').click();
  await wait('refreshed', () => available() && !beforeRefresh.isConnected && picker().querySelector('.asset-file-name'));
  picker().querySelector('[data-parent]').click();
  await wait('inputs', () => available() && picker().querySelector('[data-folder]').textContent === '~/data/');
  picker().querySelector('[data-dismiss]').click();
  check(path().value === '子目录/收入.csv', 'cancel preserves binding');
  await selectServer(choose(), '收入.csv');
  check(path().value === '收入.csv', 'replace file');
  await bindPath('子目录/收入.csv');
"""
SCENARIO = SETUP.replace("await bindFixture('csv', csv);", SELECT) + CHART + r"""
  press('save');
  const version = () => c('revision').textContent.trim();
  await wait('saved', () => !page.inert && /^[a-f0-9]{64}$/.test(version()));
  const saved = version();
  check(!calls('save')[0].args.graph.includes('子目录'), 'save only graph filename');
  press('check');
  await wait('review', () => dialog.open && visible(c('local-inputs')));
  check(!c('local-inputs').checked && dialog.textContent.includes('~/data/子目录/收入.csv'), 'review exact address');
  c('local-inputs').click();
  press('confirm-build');
  await wait('local preview', () => dialog.dataset.view === 'preview' && visible(c('confirm-submit')));
  check(!c('target') && c('target-summary').textContent === win.location.origin + ' · alice', 'current URL account only');
  const local = c('result').textContent;
  press('close-review');
  await workspacePage('capsules');
  const graph = () => q('[data-capsule-graph-choice="' + saved + '"]');
  await wait('saved choice', () => visible(graph()));
  graph().click();
  const field = sel => q('#capsule-inputs ' + sel);
  const build = q('#build-capsule');
  await wait('saved binding', () => !build.disabled && field('code')?.textContent.includes('子目录/收入.csv'));
  check(!q('#capsule-inputs').querySelector('input,button,textarea') && !q('#capsule-local-inputs').checked, 'read-only file binding');
  build.click();
  const result = () => q('#run-capsule').value;
  await wait('embedded capsule', () => !build.disabled && result() && result() !== local);
  const embedded = result();
  const requests = calls('build-files').map(call => call.args);
  check(requests.length === 2 && requests[0].local_inputs && !requests[1].local_inputs &&
    !calls('build').length && !calls('submit').length && !calls('run').length &&
    !/browser-only|manual-only|私密值|secret\.txt/.test(JSON.stringify(trace)), 'only metadata in requests');
  await observe({local, embedded, requests, saved});
"""


@pytest.mark.parametrize('live_studio', [SCENARIO], indirect=True, ids=['server-files'])
def test_studio_chooses_exact_server_file_without_upload(live_studio, tmp_path, record_property):
    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=35) == {'lease': 'file'}
    ws = analysis.Workspace(accounts.data_root, accounts._peer_account('alice'), root=tmp_path)
    text = '\ufeff门店,金额\r\n私密值,7\r\n'
    raw = text.encode()
    path = '子目录/收入.csv'
    put(ws, path, raw)
    put(ws, '收入.csv', '门店,金额\n同名,4\n'.encode())
    put(ws, 'custom.tsv', b'other')
    resume.set()
    row = observed.get(timeout=50)
    assert 'local' in row, row
    local, embedded = row['local'], row['embedded']
    assert local != embedded
    spec = {'path': path, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
    shown = ws.show(row['saved'], graph_inputs=True)
    assert shown['files'] == {'source1': spec}
    args = {'revision': row['saved'], 'files': {}, 'binding_sha256': shown['binding_sha256']}
    assert row['requests'] == [dict(args, local_inputs=True), args]
    assert ws.show(row['saved'])['graph']['inputs']['source1'] == {'type': 'text'}
    assert ws._verified(local)[1] == {}
    assert ws._runnable(local)[1] == ws._verified(embedded)[1] == {'source1': text}
    for cap in (local, embedded):
        assert path not in (ws.capsules / cap / 'plan.json').read_text(encoding='utf-8')
    assert '私密值' not in (ws.capsules / local / 'plan.json').read_text(encoding='utf-8')
    record_property('studio_server_inputs', json.dumps(row))


PORT = SETUP.split("  operator('table.group').click();")[0] + r"""
  win.frameElement.width = 1240;
  win.frameElement.height = 870;
  await observe({lease:'port'});
  const node = key => q('.workflow-node[data-node="' + key + '"]');
  const reader = () => operator('operonsi-seed.read_table');
  const picker = () => q('#server-input-picker[open]');
  const choose = () => inspector('[data-reader-port="text"] [data-server-input]');
  const path = () => inspector('[data-server-path]')?.value;
  const hint = () => inspector('[data-reader-format]')?.innerText;
  const format = value => {
    const field = inspector('[data-param="format"]');
    field.value = value;
    field.dispatchEvent(new win.Event('input', {bubbles:true}));
  };
  const bare = () => !inspector('[data-connection="text"],[data-reader-text],[data-input-text],input[type=file]');
  const count = () => c('edges').querySelectorAll('path.canvas-edge').length;
  const history = action => {
    const menu = q('.canvas-edit-menu');
    if (!menu.open) menu.querySelector('summary').click();
    press(action);
    if (menu.open) menu.querySelector('summary').click();
  };
  edit(c('search'),'chart.bar');
  press('empty-add');
  check(!c('search').value && visible(reader()) && !operator('table.group') &&
    !operator('table.m49_region') && !choose() && !node('n1'), 'manual reader selection');
  reader().click();
  check(visible(choose()) && !node('input.source1') && bare() && hint() === '仅限 .csv / .tsv / .json', 'port without an input');
  choose().click();
  const ready = () => picker() && !picker().querySelector('[data-refresh]').disabled;
  const measure = () => {
    const {width,height} = picker().getBoundingClientRect();
    return [width,height];
  };
  await wait('folder', ready);
  check(!picker().querySelector('select') && picker().querySelector('[data-address]'), 'address without a location select');
  check(!picker().querySelector('[data-folders]') && picker().querySelector('[data-address]').value === '~/'
    && picker().querySelector('[data-parent]').disabled, 'start in private workspace');
  check(picker().textContent.includes(hint()), 'picker repeats extensions');
  await goToInputs();
  const names = () => [...picker().querySelectorAll('.asset-file-name')].map(el => el.textContent);
  check(names().includes('second.csv') && !names().includes('arbitrary.txt') && !names().includes('matrix.mtx'), 'only table files');
  const size = measure();
  const next = [...picker().querySelectorAll('.asset-file-name')].find(el => el.textContent === 'samples/');
  next.click();
  await wait('subfolder', () => ready() && !next.isConnected);
  check(size.join() === measure().join(), 'fixed picker geometry in different folders');
  picker().querySelector('[data-dismiss]').click();
  check(!node('input.source1') && !count(), 'cancel leaves no placeholder');
  await selectServer(choose(), 'samples/first.tsv');
  check(node('input.source1') && count() === 1 && bare() &&
    path().includes('samples/first.tsv'), 'select and connect as one action');
  const filename = () => node('input.source1').querySelector('.node-copy strong').textContent;
  check(filename() === 'first.tsv' && !node('input.csv1') && bare(),
    'real filename on canvas, format-neutral exchange ID');
  history('undo');
  check(!node('input.source1') && node('n1') && !count(), 'one undo');
  history('redo');
  node('n1').click();
  check(bare() && count() === 1 && path().includes('samples/first.tsv'), 'one redo');
  format('tsv_header');
  check(hint() === '仅限 .tsv', 'layout narrows allowed suffix');
  edit(fileField(), 'second.csv');
  fileField().dispatchEvent(new win.Event('change', {bubbles:true}));
  check(!fileField().validity.valid && inspector('[data-path-error]').innerText.includes('.tsv') &&
    c('save').disabled && filename() === 'first.tsv', 'typed extension check before binding');
  fileField().dispatchEvent(new win.KeyboardEvent('keydown', {key:'Escape',bubbles:true}));
  check(fileField().value === 'samples/first.tsv' && !c('save').disabled, 'discard invalid draft');
  format('csv_header');
  check(hint() === '仅限 .csv' && c('save').disabled, 'format mismatch invalidates the saved selection');
  format('tsv_header');
  reader().click();
  dragInput('input.source1','n2','text');
  check(count() === 2 && path() === 'samples/first.tsv', 'shared input by edge');
  await bindPath('second.csv');
  check(node('input.source2') && path().includes('second.csv') && count() === 2, 'port rebind');
  node('n1').click();
  check(bare() && path().includes('samples/first.tsv'), 'other consumer untouched');
  format('csv_header');
  await selectServer(choose(), 'second.csv');
  check(bare() && !node('input.source3') && path().includes('second.csv'), 'no orphan');
  check(filename() === 'second.csv', 'automatic filename follows new selection');
  history('undo');
  node('n1').click();
  check(filename() === 'first.tsv' && path().includes('samples/first.tsv') && count() === 2, 'restore the exact binding');
  check(!calls('save').length && !calls('build').length && !calls('submit').length, 'no implicit action');
  await observe({size,edges:count()});
"""


@pytest.mark.parametrize('live_studio', [PORT], indirect=True, ids=['reader-first'])
def test_reader_first_port_binding_and_history(official_library, live_studio, tmp_path, record_property):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {'lease': 'port'}
    ws = analysis.Workspace(accounts.data_root, accounts._peer_account('alice'), root=tmp_path)
    put(ws, 'arbitrary.txt', b'id,x\nB,9\n')
    put(ws, 'matrix.mtx', b'%%MatrixMarket matrix coordinate integer general\n')
    put(ws, 'samples/first.tsv', b'id\tx\nA\t7\n')
    put(ws, 'second.csv', b'id,x\nB,9\n')
    for i in range(15):
        put(ws, f'file{i}.csv', b'x\n42\n')
    resume.set()
    seen = observations.get(timeout=45)
    assert seen.get('edges') == 2 and seen['size'] == [660, 650], seen
    record_property('reader_binding', json.dumps(seen))

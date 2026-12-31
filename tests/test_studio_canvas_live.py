"""Real Studio canvas authoring for docs/protocol/{graph,capsule,capsule-run}.md."""

import asyncio
import hashlib
import json
import subprocess
import sys
import time

import httpx
import pytest

from test_analysis_stdio_live import SOURCE, stdio
from test_studio_analysis_live import live_studio, operator_runtime, studio_chrome


SALES = '\ufeff门店,实收\r\n"西,一",5\r\n"西,一",7\r\n东,3\r\n'
COSTS = '部门,支出\n研发,8\n研发,-2\n研发,\n'
INPUTS = {'source1': SALES, 'source2': COSTS}
EXPECTED = {
    'sales': [{'group': '东', 'sum': 3, 'count': 1, 'mean': 3},
              {'group': '西,一', 'sum': 12, 'count': 2, 'mean': 6}],
    'costs': [{'group': '研发', 'sum': 6, 'count': 2, 'mean': 3}],
}


DRIVER = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const panel = id => q('#canvas-' + id);
  const find = attr => panel('inspector').querySelector(attr);
  const enabled = el => el?.getClientRects().length && !el.matches(':disabled') && !el.closest('[inert]');
  const change = (element, value, type='input') => {
    check(enabled(element), 'enabled field ' + value);
    element.value = value;
    check(element.value === value, 'available value ' + value);
    element.dispatchEvent(new win.Event(type, {bubbles:true}));
  };
  const operator = () => q('#canvas-palette [data-operator="table.group"]');
  const saved = hash => q('#canvas-saved-rows [data-canvas-graph-load="' + hash + '"]');
  const node = key => q('.workflow-node[data-node="' + key + '"]');
  const enter = async () => {
    await workspacePage('canvas');
    await wait('canvas palette', () => enabled(operator()));
  };
  const language = async value => {
    await workspacePage('preferences');
    change(q('#lang'), value, 'change');
    await enter();
  };
  const historical = run => q('[data-run="' + run + '"].canvas-job');
  const commands = [], paths = [], send = win.fetch;
  const filename = '个人目录-非公开 2026.csv';
  let sentName = false, rawBeforeBuild = false;
  win.fetch = async (url, init) => {
    const path = new URL(url, win.location.href).pathname;
    paths.push(path);
    if (path === '/api/execute') {
      const request = JSON.parse(init.body);
      commands.push(request.command);
      sentName ||= init.body.includes(filename);
      if (request.command !== 'analysis.build') rawBeforeBuild ||= init.body.includes('西,一');
    }
    return send.call(win, url, init);
  };
  await wait('default canvas palette', () => enabled(operator()));
  await language(startLanguage);
  check(!node('n1') && !node('input.source1'), 'blank canvas');
  const saveLabel = panel('save').textContent;
  doc.getElementById('canvas-details').click();
  change(panel('graph-id'), 'store_accounts');
  doc.getElementById('canvas-details').click();
  operator().click();
  find('[data-reader-text]').click();
  await wait('raw input', () => node('input.source1') && find('[data-server-input]'));
  check(!find('input[type=file]'), 'no native file picker for raw data');
  const transfer = new win.DataTransfer();
  transfer.items.add(new win.File([source1], filename, {type:'text/csv'}));
  const field = find('[data-input-text]');
  check(!field.dispatchEvent(new win.DragEvent('drop', {dataTransfer:transfer,cancelable:true,bubbles:true})) &&
    !field.value, 'no implicit file upload');
  pasteText(field, source1);
  operator().click();
  find('[data-reader-text]').click();
  await wait('pasted input', () => node('input.source2') && find('[data-input-text]'));
  change(find('[data-input-text]'), source2);
  async function group(number, column, value) {
    node('n' + number).click();
    await wait('group node ' + number, () => node('n' + number) && find('select[data-connection="csv"]'));
    check(find('select[data-connection="csv"]').value === 'input.source' + number, 'bound to this reader');
    change(find('[data-param="group"]'), column);
    change(find('[data-param="value"]'), value);
    check(!find('[data-final="groups"]'), 'reader has no file output');
  }
  await group(1, '门店', '实收');
  await language(startLanguage === 'zh' ? 'en' : 'zh');
  await wait('translated canvas', () => saveLabel !== panel('save').textContent);
  check(node('n1') && panel('graph-id').value === 'store_accounts', 'draft survived language change');
  await group(2, '部门', '支出');
  for (const [id, name] of [['n1','sales'],['n2','costs']]) {
    q('#canvas-palette [data-operator="report.summary"]').click();
    change(find('select[data-connection="groups"]'), id + '.form', 'change');
    change(find('[data-final="report"]'), name);
  }
  check(!commands.includes('analysis.build') && !commands.includes('analysis.save'), 'explicit save only');
  panel('save').click();
  const version = () => panel('revision').textContent.trim();
  await wait('saved revision', () => /^[0-9a-f]{64}$/.test(version()) && !panel('build').disabled);
  const hash = version();
  check(!commands.includes('analysis.build') && !rawBeforeBuild && !sentName, 'save graph only');
  const dialog = panel('review-dialog'), receipt = panel('receipt');
  panel('check').click();
  await wait('checked revision', () => dialog.open && dialog.dataset.view === 'check' &&
    enabled(panel('confirm-build')));
  check(!commands.includes('analysis.build') && !rawBeforeBuild, 'check sends no input data');
  panel('confirm-build').click();
  await wait('verified plan', () => dialog.open && dialog.dataset.view === 'preview' &&
    enabled(panel('confirm-submit')));
  const capsule = panel('result').textContent;
  check(/^cap_[a-f0-9]{64}$/.test(capsule) && dialog.innerText.includes(capsule) &&
    dialog.innerText.includes(hash) && panel('target').value === 'local', 'review exact plan and target');
  check(!sentName && !commands.includes('analysis.run') && !commands.includes('analysis.submit') &&
    !receipt.dataset.run, 'no filename transfer or implicit run');
  panel('confirm-submit').click();
  await wait('completed in canvas', () => receipt.dataset.state === 'succeeded' && enabled(q('#canvas-output-cards [data-output="sales"]')) &&
    enabled(q('#canvas-output-cards [data-output="costs"]')));
  const run = receipt.dataset.run, canvasOutputs = JSON.parse(panel('outputs').textContent);
  check(run && !dialog.open && !q('#page-analysis') && receipt.dataset.capsule === capsule &&
    panel('progress').value === 4 && panel('progress').max === 4, 'same capsule and complete receipt');
  const logs = {};
  for (const [id, name] of [['n1','sales'],['n2','costs']]) {
    const el = q('#canvas-log-cards [data-source="' + id + '.groups"]');
    check(enabled(el), 'reader log visible ' + id);
    el.click();
    logs[name] = JSON.parse(panel('output-view').querySelector('pre').textContent);
    panel('close-review').click();
  }
  check(enabled(historical(run)), 'submitted job visible in canvas history');
  const read = async () => {
    const data = {};
    for (const key of Object.keys(canvasOutputs)) {
      q('#canvas-output-cards [data-output="' + key + '"]').click();
      const link = () => q('#canvas-downloads a[download="result.txt"]');
      await wait('verified writer downloads', () => enabled(link()));
      data[key] = await (await win.fetch(link().href)).text();
      check(data[key] === panel('output-view').querySelector('pre').textContent, 'verified output text');
      panel('close-review').click();
    }
    return data;
  };
  const outputs = await read();
  panel('export').click();
  const download = () => q('#canvas-downloads a[download="' + run + '.json"]');
  await wait('verified run record', () => enabled(download()));
  download().click();
  panel('close-review').click();
  await observe({downloading:true, hash, capsule, run, outputs, canvasOutputs, logs, raw:panel('outputs').textContent});
  await logout();
  const privateStateGone = () => !saved(hash) && !node('n1') && !node('input.source1') &&
    panel('graph-id').value !== 'store_accounts' && !panel('revision').textContent.includes(hash) &&
    !q('#page-canvas').textContent.includes('西,一') && !find('[data-input-text]')?.value &&
    !receipt.dataset.run && !receipt.dataset.capsule && !receipt.textContent;
  check(privateStateGone(), 'clear canvas on sign-out');
  await login('Bob');
  check(!historical(run) && !receipt.dataset.run, 'private job history');
  await enter();
  check(privateStateGone() && !q('#canvas-saved-rows [data-canvas-graph-load]'), 'private graph history');
  await logout();
  await login('Alice');
  await enter();
  panel('open').click();
  await wait('saved graph', () => enabled(saved(hash)));
  saved(hash).click();
  await wait('reloaded graph', () => node('n2') && version() === hash);
  node('n2').click();
  check(find('[data-connection="csv"]').value === 'input.source2' &&
    find('[data-param="value"]').value === '支出' && !find('[data-final="groups"]'), 'reload exact reader');
  node('n4').click();
  check(find('[data-connection="groups"]').value === 'n2.form' && find('[data-final="report"]').value === 'costs',
    'reload exact writer');
  node('input.source1').click();
  check(!find('[data-input-text]').value && find('[data-server-path]').hidden, 'graph stores no raw files');
  await wait('run history restored', () => enabled(historical(run)));
  historical(run).click();
  await wait('read prior result', () => receipt.dataset.run === run && receipt.dataset.state === 'succeeded' &&
    enabled(q('#canvas-output-cards [data-output="sales"]')));
  check(JSON.stringify(await read()) === JSON.stringify(outputs), 'recovered result');
  await observe({restored:run, commands, paths});
"""


def _scenario(language):
    return (f"/* canvas */\nconst startLanguage='{language}', source1={json.dumps(SALES)}, source2={json.dumps(COSTS)};\n" + DRIVER)


@pytest.mark.parametrize('live_studio', [_scenario('zh'), _scenario('en')], indirect=True, ids=['zh-en', 'en-zh'])
def test_canvas_two_inputs_run_download_reload_and_switch_account(operator_runtime, live_studio, tmp_path, record_property):
    observations, resume, accounts, url = live_studio
    first = observations.get(timeout=50)
    assert first.get('downloading') and first.get('logs') == EXPECTED, first
    assert first['outputs'] == first['canvasOutputs'] and first['outputs'].keys() == EXPECTED.keys()
    for name, rows in EXPECTED.items():
        for row in rows:
            assert f'"{row["group"]}"：有效值 {row["count"]} 个，合计 {row["sum"]}，均值 {row["mean"]}' in first['outputs'][name]
    revision = first['hash']
    ids = {'capsule': first['capsule'], 'run': first['run']}
    file = tmp_path / 'Downloads' / (ids['run'] + '.json')
    deadline = time.monotonic() + 10
    while not file.is_file() and time.monotonic() < deadline:
        time.sleep(.05)
    data = first['raw'].encode()
    downloaded = json.loads(file.read_bytes())['record']
    assert json.loads(data) == downloaded['result'] == first['outputs']
    resume.set()
    seen = observations.get(timeout=45)
    assert seen.get('restored') == ids['run'], seen
    commands = seen['commands']
    assert 'analysis.preview' in commands
    for verb in ('save', 'check', 'build', 'submit'):
        assert commands.count('analysis.' + verb) == 1, commands
    assert 'analysis.run' not in commands and 'analysis.group' not in commands
    assert 'analysis.status' in commands and 'analysis.result' in commands
    assert 'analysis.show' in commands and 'analysis.export' in commands
    assert not any(cmd.startswith(('graph.', 'slot.', 'slot-installer.')) for cmd in commands), commands
    assert not any(p.startswith(('/api/graphs', '/api/slots', '/api/plans')) for p in seen['paths'])
    record_property('canvas_commands', json.dumps(commands))

    base = ['-B', '-X', 'utf8', '-m', 'operonsi.entry', '--root', str(tmp_path)]

    def cli(*args, stdin=b''):
        result = subprocess.run([sys.executable, *base, '--json', *args], input=stdin, cwd=SOURCE,
                                capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    assert cli('login', '--user', 'alice', '--password-stdin', stdin=b'Alice-Test-12345\n')['logged_in']
    saved = cli('analysis', 'show', '--revision', revision)
    graph = saved['graph']
    assert graph['graph_id'] == 'store_accounts'
    assert graph['inputs'] == {key: {'type': 'text'} for key in INPUTS}
    assert graph['outputs'] == {'sales': 'n3.report', 'costs': 'n4.report'}
    assert [node['inputs'] for node in graph['nodes']] == [
        {'csv': 'input.source1'}, {'csv': 'input.source2'}, {'groups': 'n1.form'}, {'groups': 'n2.form'}]
    assert cli('analysis', 'build', '--revision', revision, '--inputs-stdin',
               stdin=json.dumps(INPUTS, ensure_ascii=False).encode()) == {'revision': revision, 'capsule_id': ids['capsule']}
    flags = ['--capsule', ids['capsule'], '--run', ids['run']]
    record = cli('analysis', 'result', *flags)
    bundle = cli('analysis', 'export', *flags, '--format', 'json')
    assert record == downloaded and record['revision'] == revision and record['result'] == first['outputs']
    assert [step['outputs']['groups'] for step in record['steps'][:2]] == list(EXPECTED.values())
    assert bundle['files']['outputs.json']['content'].encode() == data
    assert record['result_sha256'] == hashlib.sha256(data).hexdigest()
    history = cli('analysis', 'list')
    assert history['capsules'] == [{'capsule_id': ids['capsule'], 'revision': revision, 'runs': [ids['run']]}]
    assert len(history['graphs']) == 1

    with httpx.Client(base_url=url, trust_env=False, timeout=15) as web:
        def login(user):
            response = web.post('/api/auth/login', json={'account': user, 'password': user.capitalize() + '-Test-12345'})
            web.headers['Authorization'] = 'Bearer ' + response.raise_for_status().json()['token']

        def request(verb, **args):
            result = web.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
            return result.raise_for_status().json()

        login('bob')
        assert request('list')['result'] == {'graphs': [], 'capsules': []}
        assert request('show', revision=revision)['error']['code'] == 'not_found'
        assert request('result', **ids)['error']['code'] == 'not_found'
        login('alice')
        assert request('show', revision=revision)['result'] == saved
        assert request('result', **ids)['result'] == record
        assert request('export', **ids, format='json')['result'] == bundle

    async def verify():
        key = accounts.issue_mcp_key('alice', scope='analysis.*')
        try:
            async with stdio(base, key['key']) as (_, call):
                assert await call('show', revision=revision) == saved
                assert await call('result', **ids) == record
                assert await call('export', **ids, format='json') == bundle
                assert await call('list') == history
        finally:
            accounts.revoke_mcp_key(key['key_id'])

    asyncio.run(asyncio.wait_for(verify(), timeout=45))

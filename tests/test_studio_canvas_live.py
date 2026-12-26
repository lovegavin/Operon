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
from test_studio_analysis_live import live_studio, studio_chrome


SALES = '\ufeff门店,实收\r\n"西,一",5\r\n"西,一",7\r\n东,3\r\n'
COSTS = '部门,支出\n研发,8\n研发,-2\n研发,\n'
INPUTS = {'csv1': SALES, 'csv2': COSTS}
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
    await workspacePage('profile');
    change(q('#lang'), value, 'change');
    await enter();
  };
  const openHistory = async () => {
    // The legacy download view is still addressable by bookmark.
    win.location.hash = '#/analysis';
    await wait('analysis page', () => !q('#page-analysis').hidden && !field('controls').disabled);
  };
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
  check(!node('n1') && !node('input.csv1'), 'blank canvas');
  const saveLabel = panel('save').textContent;
  change(panel('graph-id'), 'store_accounts');
  q('#canvas-palette [data-add-input]').click();
  await wait('file input', () => node('input.csv1') && find('[data-input-file]'));
  const file = find('[data-input-file]'), transfer = new win.DataTransfer();
  transfer.items.add(new win.File([csv1], filename, {type:'text/csv'}));
  file.files = transfer.files;
  file.dispatchEvent(new win.Event('change', {bubbles:true}));
  await wait('local preview', () => find('[data-input-text]')?.value.includes('西,一'));
  q('#canvas-palette [data-add-input]').click();
  await wait('pasted input', () => node('input.csv2') && find('[data-input-text]'));
  change(find('[data-input-text]'), csv2);
  async function group(number, column, value) {
    operator().click();
    await wait('group node ' + number, () => node('n' + number) && find('select[data-connection="csv"]'));
    change(find('select[data-connection="csv"]'), 'input.csv' + number, 'change');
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
  check(run && !dialog.open && q('#page-analysis').hidden && receipt.dataset.capsule === capsule &&
    panel('progress').value === 4 && panel('progress').max === 4, 'same capsule and complete receipt');
  const logs = {};
  for (const [id, name] of [['n1','sales'],['n2','costs']]) {
    const el = q('#canvas-log-cards [data-source="' + id + '.groups"]');
    check(enabled(el), 'reader log visible ' + id);
    el.click();
    logs[name] = JSON.parse(panel('output-view').querySelector('pre').textContent);
    panel('close-review').click();
  }
  await openHistory();
  check(options('capsules').includes(capsule), 'submitted capsule visible in history');
  input('capsule', capsule);
  check(options('runs').includes(run), 'submitted run visible in history');
  input('run-id', run);
  await click('lookup');
  check(!field('named').hidden && field('result').hidden, 'named outputs');
  const read = () => {
    const data = {};
    for (const key of options('output-names')) {
      change(field('output-names'), key, 'change');
      data[key] = field('output-value').textContent;
    }
    return data;
  };
  const outputs = read();
  field('download-outputs').click();
  await observe({downloading:true, hash, capsule, run, outputs, canvasOutputs, logs});
  await logout();
  const privateStateGone = () => !saved(hash) && !node('n1') && !node('input.csv1') &&
    panel('graph-id').value !== 'store_accounts' && !panel('revision').textContent.includes(hash) &&
    !q('#page-canvas').textContent.includes('西,一') && !find('[data-input-text]')?.value &&
    !receipt.dataset.run && !receipt.dataset.capsule && !receipt.textContent;
  check(privateStateGone(), 'clear canvas on sign-out');
  await login('Bob');
  check(!options('capsules').includes(capsule) && !field('run-id').value, 'private analysis');
  await enter();
  check(privateStateGone() && !q('#canvas-saved-rows [data-canvas-graph-load]'), 'private graph history');
  await openHistory();
  await logout();
  await login('Alice');
  await enter();
  panel('open').click();
  await wait('saved graph', () => enabled(saved(hash)));
  saved(hash).click();
  await wait('reloaded graph', () => node('n2') && version() === hash);
  node('n2').click();
  check(find('[data-connection="csv"]').value === 'input.csv2' &&
    find('[data-param="value"]').value === '支出' && !find('[data-final="groups"]'), 'reload exact reader');
  node('n4').click();
  check(find('[data-connection="groups"]').value === 'n2.form' && find('[data-final="report"]').value === 'costs',
    'reload exact writer');
  node('input.csv1').click();
  check(!find('[data-input-text]').value && !find('[data-input-file]').files.length, 'graph stores no raw files');
  await openHistory();
  input('capsule', capsule);
  input('run-id', run);
  await click('lookup');
  check(!field('named').hidden && JSON.stringify(read()) === JSON.stringify(outputs), 'recovered result');
  await observe({restored:run, commands, paths});
"""


def _scenario(language):
    return (f"/* canvas */\nconst startLanguage='{language}', csv1={json.dumps(SALES)}, csv2={json.dumps(COSTS)};\n" + DRIVER)


@pytest.mark.parametrize('live_studio', [_scenario('zh'), _scenario('en')], indirect=True, ids=['zh-en', 'en-zh'])
def test_canvas_two_inputs_run_download_reload_and_switch_account(live_studio, tmp_path, record_property):
    observations, resume, accounts, url = live_studio
    first = observations.get(timeout=50)
    assert first.get('downloading') and first.get('logs') == EXPECTED, first
    assert first['outputs'] == first['canvasOutputs'] and first['outputs'].keys() == EXPECTED.keys()
    for name, rows in EXPECTED.items():
        for row in rows:
            assert f'"{row["group"]}"：有效值 {row["count"]} 个，合计 {row["sum"]}，均值 {row["mean"]}' in first['outputs'][name]
    revision = first['hash']
    ids = {'capsule': first['capsule'], 'run': first['run']}
    file = tmp_path / 'Downloads/outputs.json'
    deadline = time.monotonic() + 10
    while not file.is_file() and time.monotonic() < deadline:
        time.sleep(.05)
    data = file.read_bytes()
    assert json.loads(data) == first['outputs']
    resume.set()
    seen = observations.get(timeout=45)
    assert seen.get('restored') == ids['run'], seen
    commands = seen['commands']
    for verb in ('save', 'check', 'build', 'preview', 'submit'):
        assert commands.count('analysis.' + verb) == 1, commands
    assert 'analysis.run' not in commands and 'analysis.group' not in commands
    assert 'analysis.status' in commands and 'analysis.result' in commands
    assert 'analysis.show' in commands and 'analysis.export' in commands
    assert not any(cmd.startswith(('graph.', 'slot.', 'slot-installer.')) for cmd in commands), commands
    assert not any(p.startswith(('/api/graphs', '/api/slots', '/api/plans')) for p in seen['paths'])
    record_property('canvas_commands', json.dumps(commands))

    base = ['-B', '-X', 'utf8', '-m', 'operon.entry', '--root', str(tmp_path)]

    def cli(*args, stdin=b''):
        result = subprocess.run([sys.executable, *base, '--json', *args], input=stdin, cwd=SOURCE,
                                capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    assert cli('login', '--user', 'alice', '--password-stdin', stdin=b'Alice-Test-12345\n')['logged_in']
    saved = cli('analysis', 'show', '--revision', revision)
    graph = saved['graph']
    assert graph['graph_id'] == 'store_accounts'
    assert graph['inputs'] == {key: {'file': key + '.csv', 'type': 'text'} for key in INPUTS}
    assert graph['outputs'] == {'sales': 'n3.report', 'costs': 'n4.report'}
    assert [node['inputs'] for node in graph['nodes']] == [
        {'csv': 'input.csv1'}, {'csv': 'input.csv2'}, {'groups': 'n1.form'}, {'groups': 'n2.form'}]
    assert cli('analysis', 'build', '--revision', revision, '--inputs-stdin',
               stdin=json.dumps(INPUTS, ensure_ascii=False).encode()) == {'revision': revision, 'capsule_id': ids['capsule']}
    flags = ['--capsule', ids['capsule'], '--run', ids['run']]
    record = cli('analysis', 'result', *flags)
    bundle = cli('analysis', 'export', *flags, '--format', 'json')
    assert record['revision'] == revision and record['result'] == first['outputs']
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

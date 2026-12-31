"""Check saved results on the local surfaces under docs/protocol/capsule-run.md."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from xml.etree import ElementTree

import pytest

from operonsi import analysis, mcp_server
from operonsi.accounts import Accounts
from operonsi.capsules import exchange, frozen, interpreter
from test_analysis_named_outputs import _json, _verify
from test_analysis_queue import snapshot
from test_analysis_surfaces import analysts, provisioned
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_queue_live import QUEUE_DRIVER, _alice, _hold_queue, _wait_for


pytestmark = pytest.mark.usefixtures('provisioned')


RESULT_DRIVER = QUEUE_DRIVER + r"""
  const trouble = 'FAULT', win = doc.defaultView, send = win.fetch.bind(win);
  const status = () => field('status').textContent;
  let ran = 0, reads = 0;
  win.fetch = async (url, init) => {
    const {command, args} = JSON.parse(init?.body || '{}');
    if (command === 'analysis.run') ran++;
    if (command !== 'analysis.export' || reads++ > 0) return send(url, init);
    await observe({lease:'export', run:args.run});
    if (trouble === 'offline') throw new win.TypeError('Failed to fetch');
    const reply = await send(url, init);
    if (trouble !== 'download') return reply;
    const body = await reply.json();
    body.result.files['report.txt'].bytes++;
    return win.Response.json(body);
  };
  await click('run');
  const run = field('run-id').value;
  check(run && !field('lookup').disabled && field('recovery').hidden && field('result').hidden &&
    !field('download-report').hasAttribute('href'), 'keep ID without claiming a download');
  const zh = status();
  language('en');
  const en = status();
  await observe({lease:'noticed', run, zh, en});
  await click('lookup');
  check((await result()).run === run && ran === 1 && reads === 2, 'recover without replay');
  await observe({restored:run});
"""


@pytest.mark.parametrize('live_studio,fault,zh,en', [
    (RESULT_DRIVER.replace('FAULT', key), key, zh, en)
    for key, zh, en in [
        ('truncated', '无法核验', 'verify'),
        ('missing', '找不到', 'No such analysis record'),
        ('offline', '连接', 'connection'),
        ('download', '下载文件核验失败', 'Download verification failed'),
    ]
], indirect=['live_studio'], ids=['truncated', 'missing', 'offline', 'download'])
def test_studio_keeps_run_id_and_distinguishes_result_errors(live_studio, fault, zh, en, record_property):
    seen, resume, accounts, _ = live_studio
    ready = seen.get(timeout=35)
    assert ready.get('lease') == 'ready', ready
    capsule = ready['capsule']
    resume.set()
    export = seen.get(timeout=25)
    assert export.get('lease') == 'export', export
    run = export['run']
    path = _alice(accounts).workspace.capsules / capsule / 'runs' / (run + '.json')
    original = path.read_bytes()
    assert json.loads(original)['record']['status'] == 'succeeded'
    if fault == 'truncated':
        path.write_bytes(original[:16])
    if fault == 'missing':
        path.unlink()
    resume.set()
    notice = seen.get(timeout=25)
    assert notice.get('lease') == 'noticed' and notice['run'] == run, notice
    record_property('notice', json.dumps(notice, ensure_ascii=False))
    assert zh in notice['zh'] and en in notice['en'], notice
    assert '查询结果' in notice['zh'] and 'Look up result' in notice['en']
    assert '运行失败' not in notice['zh'] and 'run failed' not in notice['en'].lower()
    if fault in ('truncated', 'missing'):
        assert '成功' not in notice['zh'] and 'succeeded' not in notice['en'].lower()
        path.write_bytes(original)
    resume.set()
    assert seen.get(timeout=25) == {'restored': run}
    assert list(path.parent.glob('*.json')) == [path] and path.read_bytes() == original


HISTORY_DRIVER = QUEUE_DRIVER + r"""
  await click('run');
  const sibling = (await result()).run, run = await start();
  await openRun(run);
  await observe({lease:'queued', run, state:selected().dataset.state, notice:field('status').textContent});
  await click('job-refresh');
  await requireState(run, 'succeeded');
  await click('find');
  const matches = field('matches');
  const label = id => [...matches.options].find(row => row.value === id)?.textContent || '';
  matches.value = run;
  matches.dispatchEvent(new Event('change', {bubbles:true}));
  await click('lookup');
  check((await result()).run === run && label(run).includes('成功') &&
    field('job-status').textContent.includes('成功'), 'history and queue agree');
  await observe({lease:'displayed', run});
  await click('lookup');
  check(field('result').hidden && field('named').hidden && field('run-id').value === run &&
    !field('chart').hasAttribute('src') && !field('report').textContent &&
    !field('rows').rows.length && ['chart','groups','report','outputs'].every(
      name => !field('download-' + name).hasAttribute('href')), 'discard old output');
  const view = () => [field('status').textContent, label(run), selected()?.textContent, field('job-status').textContent];
  const zh = view();
  language('en');
  await observe({lease:'noticed', zh, en:view(), sibling:label(sibling)});
  await click('lookup');
  check((await result()).run === run && label(run).includes('Succeeded') &&
    field('job-status').textContent.includes('Succeeded'), 'verified status restored');
  await observe({restored:run});
"""


@pytest.mark.parametrize('live_studio', [HISTORY_DRIVER], indirect=True, ids=['history'])
def test_studio_rechecks_displayed_history_and_background_status(live_studio, tmp_path, record_property):
    seen, resume, accounts, _ = live_studio
    ready = seen.get(timeout=35)
    assert ready.get('lease') == 'ready', ready
    queue = _alice(accounts)
    with _hold_queue(tmp_path):
        resume.set()
        queued = seen.get(timeout=25)
        assert queued.get('lease') == 'queued' and queued['state'] == 'queued', queued
        run = queued['run']
    _wait_for(queue, run, 'succeeded')
    resume.set()
    assert seen.get(timeout=25) == {'lease': 'displayed', 'run': run}
    path = queue.workspace.capsules / ready['capsule'] / 'runs' / (run + '.json')
    original = path.read_bytes()
    path.write_bytes(original[:16])
    resume.set()
    notice = seen.get(timeout=25)
    assert notice.get('lease') == 'noticed', notice
    record_property('notice', json.dumps(notice, ensure_ascii=False))
    record_property('pending', queued['notice'])
    assert 'Succeeded' in notice['sibling']
    assert all('无法核验' in line and '成功' not in line for line in notice['zh']), notice
    assert all('verif' in line.lower() and 'Succeeded' not in line for line in notice['en']), notice
    assert '刷新后台运行' in queued['notice'], queued
    path.write_bytes(original)
    resume.set()
    assert seen.get(timeout=25) == {'restored': run}


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _check_outputs(plan, graph, record, bundle, audited):
    files = plan['files']
    ports = {}
    assert audited['retain_forms'] is True and 'retain_forms' not in record
    assert audited['run_id'] != record['run_id'] and audited['capsule_id'] == record['capsule_id']
    assert audited['result'] == record['result'] and audited['result_sha256'] == record['result_sha256']
    for node, step, full in zip(graph['nodes'], record['steps'], audited['steps'], strict=True):
        assert step['status'] == 'succeeded'
        assert step['id'] == node['id'] and step['operator'] == node['operator']
        metadata, = [p for p, text in files.items() if p.endswith('/operator.json')
                     and json.loads(text).items() >= step['operator'].items()]
        declared = json.loads(files[metadata])
        assert {field: declared[field] for field in step['operator']} == step['operator']
        assert step['metadata_sha256'] == _digest(files[metadata])
        assert step['source_sha256'] == _digest(files[metadata.removesuffix('json') + 'py'])
        assert full['outputs'].keys() == declared['outputs'].keys()
        retained = {k: v for k, v in full['outputs'].items() if declared['outputs'][k] != 'form'}
        assert step == {**full, 'outputs': retained}
        assert step['outputs_sha256'] == _digest(_json(full['outputs']))
        assert step['port_sha256'] == {k: _digest(_json(v)) for k, v in full['outputs'].items()}
        ports.update({f"{node['id']}.{port}": value for port, value in step['outputs'].items()})
    result = record['result']
    assert result == {name: ports[ref] for name, ref in graph['outputs'].items()}
    assert result.keys() == {'chart', 'report'}
    assert record['file_sha256'] == audited['file_sha256'] == {k: _digest(v) for k, v in result.items()}
    assert ports['grouped.groups'] == [
        {'group': '北区', 'count': 2, 'sum': 8, 'mean': 4},
        {'group': '南,区', 'count': 1, 'sum': -2, 'mean': -2},
    ]
    assert {'北区: 4', '南,区: -2'} <= set(ElementTree.fromstring(result['chart']).itertext())
    assert '"北区"：有效值 2 个，合计 8，均值 4' in result['report']
    assert '"南,区"：有效值 1 个，合计 -2，均值 -2' in result['report']
    reader = audited['steps'][0]['outputs']['form']
    assert reader['labels'] == {'sample': {'北区': 0, '南,区': 1}, 'feature': {'count': 0, 'sum': 1, 'mean': 2}}
    assert reader['data'] == [[2, 8, 4], [1, -2, -2]]
    exports = {'report.txt': (result['report'], 'text/plain'), 'chart.svg': (result['chart'], 'image/svg+xml')}
    header = {k: record[k] for k in ('revision', 'capsule_id', 'run_id', 'status', 'result_sha256')}
    assert bundle == {**header, 'groups_source': 'grouped.groups', 'files': {
        name: {'content': text, 'bytes': len(text.encode()), 'sha256': _digest(text), 'media_type': media}
        for name, (text, media) in exports.items()}}


def test_offline_revision_replay_preserves_siblings_and_failure(analysts, tmp_path, monkeypatch, record_property):
    alice, _ = analysts
    source = Path(__file__).resolve().parents[1]
    install = tmp_path / 'isolated'
    shutil.copytree(source / 'operonsi', install / 'operonsi', ignore=shutil.ignore_patterns('__pycache__'))
    tables = shutil.copytree(analysis.TABLES, install / 'library/tables')
    monkeypatch.setattr(analysis, 'TABLES', tables)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('OPERONSI_', 'PYTHONPATH', 'PYTHONHOME'))}
    env.update(PYTHONPATH=str(source), PYTHONUTF8='1')

    def restart(*args, stdin=''):
        proc = subprocess.run([sys.executable, '-B', '-m', 'operonsi.entry', '--root', str(tmp_path), '--json', *args],
                              cwd=install, env=env, input=stdin, encoding='utf-8', capture_output=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    assert restart('login', '--user', 'alice', '--password-stdin', stdin='alice-Test-12345\n')['logged_in']
    graph = alice.http('discover')['example']['graph']
    params = next(n for n in graph['nodes'] if n['operator']['operator_id'] == 'table.group')['params']
    params.update(group='地区', value='金额')
    old = alice.http('save', graph=_json(graph))
    revision = old['revision']
    params.update(value='预算')
    newer = alice.cli('save', graph=_json(graph), base_revision=revision)
    assert revision != newer['revision']
    csv = '\ufeff地区,金额,预算\r\n北区,1,9\r\n"南,区",-2,33\r\n北区,7,10\r\n'

    def build(text):
        return alice.http('build', revision=revision, inputs=_json({'csv': text}))['capsule_id']

    bad = build(csv.replace(',1,', ',错,'))
    failure = alice.http('run', capsule=bad, error='step_failed')['detail']
    assert failure['failed_step'] == 'grouped' and failure['status'] == 'failed'
    capsule = build(csv)
    path, = (tmp_path / 'data/analysis').glob(f'*/capsules/{capsule}/plan.json')
    frozen = path.read_bytes()
    plan = json.loads(frozen)
    assert plan['manifest'] == {k: _digest(v) for k, v in plan['files'].items()}
    assert plan['manifest']['graph.json'] == revision
    assert plan['files']['graph.json'] == _json(old['graph'])
    assert [v for k, v in plan['files'].items() if k.startswith('inputs/')] == [csv]
    assert capsule == 'cap_' + _digest(_json(plan['manifest']))
    tables.rename(install / 'removed')
    assert not alice.http('discover')['operators'] and not restart('analysis', 'discover')['operators']
    first = restart('analysis', 'run', '--capsule', capsule, '--request-id', 'one')
    original = dict(capsule=capsule, run=first['run_id'])
    assert restart('analysis', 'result', '--capsule', capsule, '--run', first['run_id']) == first
    assert alice.http('run', capsule=capsule, request_id='one') == first
    second = restart('analysis', 'run', '--capsule', capsule, '--request-id', 'two')
    assert first['run_id'] != second['run_id'] and second == {**first, 'run_id': second['run_id']}
    audited = restart('analysis', 'run', '--capsule', capsule, '--retain-forms', '--request-id', 'audit')
    assert len({first['run_id'], second['run_id'], audited['run_id']}) == 3
    assert alice.http('result', capsule=capsule, run=audited['run_id']) == audited
    reference = alice.cli('export-capsule', capsule=capsule, run=audited['run_id'])['files']['record.json']['content']
    assert json.loads(reference)['record'] == audited
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    key = accounts.issue_mcp_key('alice', scope='analysis.compare,analysis.result')['key']
    monkeypatch.setattr(alice, 'server', mcp_server.build_server(tmp_path, key))
    reports = []
    for record in (first, second):
        assert record['revision'] == revision and record['capsule_id'] == capsule
        ids = dict(capsule=capsule, run=record['run_id'])
        assert alice.http('result', **ids) == record
        bundle = alice.http('export', **ids)
        named = alice.cli('export', format='json', **ids)
        assert alice.cli('export', **ids) == bundle and alice.http('export', format='json', **ids) == named
        _verify(record, named)
        _check_outputs(plan, old['graph'], record, bundle, audited)
        report = alice.http('compare', **ids, reference=reference)
        assert alice.cli('compare', **ids, reference=reference) == report
        assert alice.mcp('compare', **ids, reference=reference) == report
        assert report['reference_run_id'] == audited['run_id'] and report['run_id'] == ids['run']
        assert report['match'] and report['result_match'] and not report['port_differences']
        assert not report['reused_steps'] and not report['reference_reused_steps']
        assert [step['id'] for step in report['steps']] == ['grouped', 'chart', 'summary']
        assert all(step['match'] for step in report['steps'])
        assert {output['name']: output['match'] for output in report['outputs']} == {'chart': True, 'report': True}
        reports.append(report)
    record_property('comparisons', _json(reports))
    damaged = path.parent / 'runs' / (first['run_id'] + '.json')
    assert {p.stem for p in damaged.parent.glob('*.json')} == {first['run_id'], second['run_id'], audited['run_id']}
    assert path.read_bytes() == frozen and not list((path.parents[2] / 'cache').iterdir())
    damaged.write_bytes(damaged.read_bytes()[:24])
    for code in ('integrity_error', 'not_found'):
        if code == 'not_found':
            damaged.unlink()
        before = snapshot(path.parents[1])
        for surface, key in ((alice.cli, 'details'), (alice.http, 'detail')):
            for verb in ('result', 'export'):
                surface(verb, **original, error=code)
                assert surface(verb, capsule=bad, run=failure['run_id'], error='step_failed')[key] == failure
            assert surface('result', capsule=capsule, run=second['run_id']) == second
            rows = surface('list', group='地区', value='金额')['matches']
            assert {r['run_id']: r['status'] for r in rows} == {
                second['run_id']: 'succeeded', audited['run_id']: 'succeeded', failure['run_id']: 'failed'}
        assert snapshot(path.parents[1]) == before
    record_property('run_ids', _json([first['run_id'], second['run_id'], audited['run_id'], failure['run_id']]))
    record_property('revision_ids', _json([revision, newer['revision']]))
    record_property('capsule_id', capsule)
    record_property('steps', _json([{k: v for k, v in step.items() if k != 'outputs'} for step in first['steps']]))
    record_property('exports', _json({name: f['sha256'] for name, f in {**bundle['files'], **named['files']}.items()}))


ARCHIVED_IRIS = {
    'windows-ui': '1ee34ad12eaf5b589c647d99aaa77437712e2af05d8e1105ae6287f3492631a0',
    'linux-ui-zh': '488233c8632dc9244069d93b13a21b9404289289a442b093da902d5ed9acf205',
}


def _archived_iris(folder, expected, raw):
    index = (folder / 'canvas.json').read_bytes()
    assert hashlib.sha256(index).hexdigest() == expected
    log = json.loads(index)
    assert log['package']['mode'] == 'portable'
    assert log['package']['platform'] == ('win32' if folder.name == 'windows-ui' else 'linux')
    plans = {}
    for name, checksum in log['plans'].items():
        archive = (folder / name).read_bytes()
        assert hashlib.sha256(archive).hexdigest() == checksum
        plan = exchange.unpack(archive)
        document = json.loads(plan)
        graph, inputs, operators = frozen.inspect_history(
            document, check_operators=lambda ops: interpreter.check_trusted(ops, history=True))
        assert frozen.historical(document, graph, operators)
        assert {key[:2] for key in operators} == {('tables', '1.1.0')}
        assert graph['outputs'] == {'groups': 'n1.groups', 'plot': 'n2.svg', 'report': 'n3.report'}
        # The two pinned 1.1.0 exports predate the .opcapsule extension.
        assert name == document['capsule_id'] + '.operon'
        if inputs == {'csv1': raw}:
            plans[document['capsule_id']] = plan
    (cap, plan), = plans.items()
    records = {}
    for name, checksum in log['records'].items():
        envelope = (folder / name).read_bytes()
        assert hashlib.sha256(envelope).hexdigest() == checksum
        row = json.loads(envelope)['record']
        if row['capsule_id'] == cap:
            assert name == row['run_id'] + '.json'
            assert 'file_sha256' not in row and all('port_sha256' not in step for step in row['steps'])
            assert row['result_sha256'] == _digest(_json(row['result']))
            records[row['run_id']] = envelope
    return cap, plan, records


@pytest.mark.skipif(not os.getenv('OPERONSI_TEST_TABLES_110_IRIS'), reason='Requires both 1.1.0 Iris Studio exports')
@pytest.mark.parametrize('stride', [1, 2], ids=['150-rows', '75-rows'])
def test_tables_110_cross_platform_history_stays_read_only(tmp_path, stride, record_property, monkeypatch):
    from test_table_observations import _input

    folder = Path(os.environ['OPERONSI_TEST_TABLES_110_IRIS'])
    header, *lines = _input('iris').splitlines(keepends=True)
    raw = header + ''.join(lines[::stride])
    (cap, plan, left), (same, other, right) = [
        _archived_iris(folder / key, digest, raw) for key, digest in ARCHIVED_IRIS.items()]
    assert cap == same and plan == other and left.keys().isdisjoint(right)
    assert len(left) == len(right) == (2 if stride == 1 else 1)
    ws = analysis.Workspace(tmp_path / 'data', {'username': 'alice', 'created_at': 'test'})
    directory = ws.capsules / cap
    (directory / 'runs').mkdir(parents=True)
    (directory / 'plan.json').write_bytes(plan)
    records = {**left, **right}
    for run, body in records.items():
        (directory / 'runs' / (run + '.json')).write_bytes(body)
    before = {p: p.read_bytes() for p in directory.rglob('*') if p.is_file()}
    checks = []
    with monkeypatch.context() as check:
        check.setattr(interpreter, '_prepare', lambda *args: pytest.fail('historical operator executed'))
        assert ws.preview(cap, expanded=True)['run_supported'] is False
        for operation, args in [(ws.run, (cap,)), (ws.import_capsule, (plan.decode(), cap))]:
            with pytest.raises(analysis.AnalysisError) as error:
                operation(*args)
            assert error.value.code == 'invalid_plan'
        for run, body in records.items():
            row = ws.result(cap, run)
            assert row == json.loads(body)['record']
            assert ws.export_capsule(cap, run)['files']['record.json']['content'].encode() == body
            assert ws.export(cap, run, format='json')['files']['outputs.json']['content'] == _json(row['result'])
            ref = next(iter((right if run in left else left).values()))
            report = ws.compare(cap, run, ref.decode())
            assert report['match'] and report['result_match'] and not report['port_differences']
            assert len(report['steps']) == len(report['outputs']) == 3
            assert all(part['match'] for part in report['steps'] + report['outputs'])
            checks.append(report)
    saved = ws.save(_json(analysis._group_graph('species', 'petal_length')))
    current = ws.build(saved['revision'], _json({'csv': raw}))['capsule_id']
    assert cap != current
    fresh = ws.run(current, retain_forms=True)
    row = json.loads(next(iter(left.values())))['record']
    ref = next(iter(right.values()))
    assert fresh['steps'][0]['outputs']['groups'] == row['result']['groups']
    assert fresh['result'] == {'chart': row['result']['plot'], 'report': row['result']['report']}
    assert fresh['file_sha256'] == {k: _digest(v) for k, v in fresh['result'].items()}
    with pytest.raises(analysis.AnalysisError) as error:
        ws.compare(current, fresh['run_id'], ref.decode())
    assert error.value.code == 'invalid_reference'
    assert {p: p.read_bytes() for p in directory.rglob('*') if p.is_file()} == before
    assert not list((ws.base / 'cache').glob('*'))
    record_property('tables_110', _json(dict(acceptance=False, original=cap, fresh=current,
                    input_sha256=_digest(raw), plan_sha256=hashlib.sha256(plan).hexdigest(),
                    comparisons=checks, file_sha256=fresh['file_sha256'])))


REVALIDATE = QUEUE_DRIVER + r"""
  const win = doc.defaultView, send = win.fetch.bind(win), changes = [];
  let fault = '';
  win.fetch = async (url, init) => {
    const reply = await send(url, init);
    if (url !== '/api/execute' || !fault || JSON.parse(init.body).command !== 'analysis.export') return reply;
    const body = await reply.json();
    const {files} = body.result;
    if (fault === 'revision') body.result.revision = newer;
    if (fault === 'extra') files['other.txt'] = files['report.txt'];
    if (fault === 'source') body.result.groups_source = 'absent.groups';
    if (fault === 'result') body.result.result_sha256 = '1'.repeat(64);
    if (fault === 'mixed') {
      const file = files['report.txt'];
      file.content += 'X';
      const bytes = new TextEncoder().encode(file.content);
      file.bytes = bytes.length;
      const hash = new Uint8Array(await win.crypto.subtle.digest('SHA-256', bytes));
      file.sha256 = Array.from(hash, b => b.toString(16).padStart(2, '0')).join('');
    }
    return win.Response.json(body);
  };
  const original = field('revision').textContent;
  await click('run');
  const first = await result();
  input('value', '预算');
  const newer = await save();
  check(newer !== original, 'independent graph revisions');
  await logout();
  await observe({lease:'remove', original, newer, first:first.run});
  async function signInWithoutLibrary(user) {
    doc.querySelector('#login-account').value = user.toLowerCase();
    doc.querySelector('#login-password').value = user + '-Test-12345';
    doc.querySelector('#login-form').requestSubmit();
    await wait('signed in without library', () => !doc.querySelector('#app-view').hidden &&
      !doc.querySelector('#page-analysis').hidden && !field('install').hidden && field('save').disabled);
  }
  await signInWithoutLibrary('Bob');
  check(!options('capsules').length && !options('saved').length, 'no previous history');
  input('capsule', capsule); input('run-id', first.run);
  await click('lookup');
  check(field('result').hidden && !field('report').textContent, 'separate account');
  await logout();
  await signInWithoutLibrary('Alice');
  check(options('saved').includes(original) && options('saved').includes(newer) &&
    options('capsules').includes(capsule), 'both revisions retained');
  input('group', '部门'); input('value', '金额');
  await click('find');
  const matches = field('matches');
  matches.value = first.run;
  matches.dispatchEvent(new Event('change', {bubbles:true}));
  await click('open-match');
  check(field('revision').textContent === original && field('build').disabled &&
    field('capsule').value === capsule && field('run-id').value === first.run, 'old revision without rebuilding');
  await click('lookup');
  check(JSON.stringify(await result()) === JSON.stringify(first), 'history after removal');
  check(field('download-groups').hidden && !field('download-groups').hasAttribute('href') &&
    field('groups-log').textContent.includes('grouped.groups'), 'grouping comes from the run log');
  for (fault of ['revision', 'result', 'mixed', 'extra', 'source']) {
    await click('lookup');
    changes.push({fault, hidden:field('result').hidden && field('named').hidden,
      downloads:['groups','chart','report','outputs'].some(name => field('download-' + name).hasAttribute('href')),
      status:matches.selectedOptions[0].dataset.status});
  }
  fault = '';
  await click('lookup');
  check((await result()).run === first.run && matches.selectedOptions[0].dataset.status === 'succeeded',
    'restored export is available');
  await click('run');
  const next = await result();
  check(next.run !== first.run && JSON.stringify({...next,run:first.run}) === JSON.stringify(first), 'frozen rerun');
  for (const name of ['chart','report']) field('download-' + name).click();
  await observe({changes, rerun:next.run, capsule, rows:next.rows});
"""


@pytest.mark.parametrize('live_studio', [REVALIDATE], indirect=True, ids=['uninstalled'])
def test_reopen_old_revision_after_signout_without_library(live_studio, tmp_path, monkeypatch, record_property):
    from test_studio_analysis_live import wait_for_downloads

    seen, resume, accounts, _ = live_studio
    ready = seen.get(timeout=35)
    assert ready.get('lease') == 'ready', ready
    capsule = ready['capsule']
    workspace = _alice(accounts).workspace
    plan = workspace.capsules / capsule / 'plan.json'
    frozen = plan.read_bytes()
    resume.set()
    old = seen.get(timeout=30)
    assert old.get('lease') == 'remove', old
    assert old['original'] == json.loads(frozen)['manifest']['graph.json']
    assert old['newer'] != old['original']
    monkeypatch.setattr(analysis, 'TABLES', tmp_path / 'uninstalled/library/tables')
    resume.set()
    data = seen.get(timeout=40)
    assert data.get('capsule') == capsule, data
    assert data['rows'] == [['市场,华南', '1', '-2', '-2'], ['研发', '2', '12', '6']]
    runs = [old['first'], data['rerun']]
    assert sorted(runs) == workspace.list()['capsules'][0]['runs']
    assert plan.read_bytes() == frozen and not list((plan.parents[2] / 'cache').iterdir())
    first, rerun = (workspace.result(capsule, run) for run in runs)
    assert first['revision'] == old['original'] and rerun == {**first, 'run_id': runs[1]}
    files = wait_for_downloads(tmp_path)
    exports = workspace.export(capsule, runs[1])['files']
    assert exports.keys() == {'chart.svg', 'report.txt'} and not (files / 'groups.json').exists()
    for name, item in exports.items():
        assert (files / name).read_bytes() == item['content'].encode()
    record_property('history_replay', _json({**old, **data, 'result_sha256': rerun['result_sha256'],
                                            'exports': {k: v['sha256'] for k, v in exports.items()}}))
    assert data['changes'] == [
        {'fault': key, 'hidden': True, 'downloads': False, 'status': 'unverified'}
        for key in ('revision', 'result', 'mixed', 'extra', 'source')]

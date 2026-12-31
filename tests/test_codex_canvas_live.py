"""Real Studio and Codex handoff under docs/protocol/{graph,capsule,capsule-run}.md."""

import hashlib
import json
from functools import partial
from pathlib import Path
from xml.etree import ElementTree

import pytest

import test_studio_analysis_live as studio
from operonsi.serve import create_gateway
from test_codex_mcp_live import _codex, _payload, native_client
from test_studio_analysis_live import live_studio, studio_chrome, wait_for_downloads


CSV = '地区代码,实收\n142,10\n002,3\n142,-2\n002,\n'
VERBS = 'list show assets run result export'.split()
SCOPE = ','.join('analysis.' + verb for verb in VERBS)


@pytest.fixture(autouse=True)
def studio_with_mcp(monkeypatch):
    # Run the existing browser harness against the full gateway on its random local port.
    monkeypatch.setattr(studio, 'create_app', partial(create_gateway, allow_configured_mcp=True))


DRIVER = r"""
  const q = selector => doc.querySelector(selector), el = id => doc.getElementById(id);
  const canvas = id => el('canvas-' + id);
  const fill = (element, value, event='input') => {
    check(element && !element.matches(':disabled'), 'enabled field ' + value);
    element.value = value;
    check(element.value === value, 'available value ' + value);
    element.dispatchEvent(new doc.defaultView.Event(event, {bubbles:true}));
  };
  const operator = name => q('#canvas-palette [data-operator="' + name + '"]');
  const inspector = selector => canvas('inspector').querySelector(selector);
  function add(name, port, source, params, outputs={}) {
    operator(name).click();
    if (port === 'csv') {
      inspector('[data-reader-text]').click();
      fill(inspector('[data-input-text]'), csv);
      q('.workflow-node[data-node="n1"]').click();
    }
    fill(inspector('[data-connection="' + port + '"]'), source, 'change');
    for (const [key, value] of Object.entries(params))
      fill(inspector('[data-param="' + key + '"]'), value);
    for (const [key, value] of Object.entries(outputs))
      fill(inspector('[data-final="' + key + '"]'), value);
  }
  fill(el('lang'), 'en', 'change');
  q('#nav a[href="#/canvas"]').click();
  await wait('canvas', () => !el('page-canvas').hidden && operator('table.m49_region'));
  fill(canvas('graph-id'), 'regional_totals');
  add('table.m49_region', 'csv', 'input.source1', {column:'地区代码', value:'实收'});
  add('chart.bar', 'groups', 'n1.form', {}, {svg:'chart'});
  add('report.summary', 'groups', 'n1.form', {}, {report:'report'});
  canvas('save').click();
  await wait('revision', () => !canvas('build').disabled && canvas('revision').textContent.trim());
  const revision = canvas('revision').textContent.trim();
  canvas('build').click();
  await wait('built', () => !canvas('use').disabled);
  canvas('use').click();
  await wait('analysis', () => !el('page-analysis').hidden && field('capsule').value);
  const capsule = field('capsule').value;
  check(!field('run-id').value && !options('runs').length, 'no implicit run');
  await observe({revision, capsule});

  await logout(); await login('Owner');
  check(!options('capsules').length && !options('saved').length, 'owner has separate history');
  el('profile-menu-toggle').click(); el('menu-profile').click();
  const service = el('mcp-service-state');
  await wait('MCP endpoint', () => el('mcp-service-url').textContent === location.origin + '/mcp');
  fill(el('token-preset'), 'custom', 'change');
  fill(el('token-account'), 'alice');
  fill(el('token-scope'), scope);
  el('token-issue').click();
  const activate = el('token-activate'), text = el('token-client-config-text');
  await wait('issue', () => !activate.hidden && text.textContent);
  const keyId = activate.dataset.keyId;
  activate.click();
  await wait('enable', () => activate.hidden && service.textContent.includes(keyId));
  await observe({config:JSON.parse(text.textContent).mcpServers.operonsi});

  q('#nav a[href="#/analysis"]').click();
  await wait('admin', () => !el('page-analysis').hidden);
  await click('library-files');
  check(!field('link-controls').hidden && field('file-list').textContent.includes('asset_not_found'),
        'missing shared asset');
  fill(field('sources').querySelector('input'), '基础数据/地区.csv');
  await click('link');
  const verified = field('file-list').textContent;
  check(verified.includes('Verified') && field('link-controls').hidden, 'linked');
  await logout(); await login('Alice');
  check(options('capsules').length === 1 && options('capsules')[0] === capsule, 'recover capsule');
  input('capsule', options('capsules')[0]);
  check(options('runs').length === 1 && field('link-controls').hidden, 'one prior run');
  const failed = options('runs')[0];
  async function failure() {
    input('run-id', failed);
    await click('lookup');
    const reason = field('status').textContent;
    check(reason.includes('asset_not_found') && field('result').hidden && field('named').hidden &&
      !field('report').textContent && !field('download-chart').hasAttribute('href'), 'failed record only');
    return reason;
  }
  const reason = await failure();
  await observe({lease:'linked', failed, verified, reason});
  await click('refresh');
  const runs = options('runs');
  check(runs.length === 2 && runs.includes(failed), 'appended run');
  input('run-id', runs.find(id => id !== failed));
  await click('lookup');
  const success = await result();
  for (const kind of ['chart','report']) field('download-' + kind).click();
  await observe({downloading:true, ...success});
  check(await failure() === reason, 'failure preserved after successful run');
  await logout(); await login('Owner');
  el('profile-menu-toggle').click(); el('menu-profile').click();
  const revoke = () => q('[data-revoke="' + keyId + '"]');
  await wait('key still active', () => revoke() && service.textContent.includes(keyId));
  doc.defaultView.confirm = message => message.includes(keyId);
  revoke().click();
  await wait('revoke', () => !revoke() && !service.textContent.includes(keyId));
  await observe({revoked:true});
"""


def _digest(value):
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode()).hexdigest()


def _failure(reply):
    assert reply['isError']
    error = json.loads(reply['content'][0]['text'])['error']
    assert error['code'] == 'environment_failed' and 'asset_not_found' in error['message']
    return error


SCENARIO = f'const scope={json.dumps(SCOPE)}, csv={json.dumps(CSV)};\n' + DRIVER


@native_client
@pytest.mark.parametrize('live_studio', [SCENARIO], indirect=True, ids=['canvas-m49'])
def test_studio_canvas_codex_failure_admin_link_and_recovery(live_studio, monkeypatch, tmp_path,
                                                            tmp_path_factory, record_property):
    observations, resume, _, url = live_studio
    monkeypatch.setenv('OPERONSI_MCP_URL', url + '/mcp')
    directory = tmp_path_factory.mktemp('canvas-client')
    source = tmp_path / 'data/workspaces/owner/基础数据/地区.csv'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes((Path(__file__).parents[1] / 'assets/tables/m49-regions.csv').read_bytes())
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    built = observations.get(timeout=45)
    assert built.get('revision') and built.get('capsule'), built
    path, = (tmp_path / 'data/analysis').glob('*/capsules/cap_*')
    plan = (path / 'plan.json').read_bytes()
    frozen = json.loads(plan)
    assert [text for name, text in frozen['files'].items() if name.startswith('inputs/')] == [CSV]
    assert frozen['manifest'] == {name: hashlib.sha256(text.encode()).hexdigest()
                                  for name, text in frozen['files'].items()}
    assert frozen['capsule_id'] == built['capsule'] == 'cap_' + _digest(frozen['manifest'])
    cache = path.parents[1] / 'cache'
    resume.set()
    issued = observations.get(timeout=45)
    assert 'error' not in issued, issued.get('error')
    config = issued['config']
    assert config['url'] == url + '/mcp'
    with _codex(config, directory / '接续画布') as (tools, call):
        assert set(tools) == {'analysis__' + verb for verb in VERBS}
        history = _payload(call('list'))
        graph, = history['graphs']
        item, = history['capsules']
        capsule, revision = item['capsule_id'], graph['revision']
        assert {'capsule': capsule, 'revision': revision} == built
        assert item == {'capsule_id': capsule, 'revision': revision, 'runs': []}
        assert graph['graph_id'] == 'regional_totals'
        saved = _payload(call('show', revision=revision))['graph']
        assert saved == json.loads(frozen['files']['graph.json']) and _digest(saved) == revision
        assert graph['node_count'] == len(saved['nodes']) == 3
        assert graph['output_count'] == len(saved['outputs']) == 2
        assert [node['operator']['operator_id'] for node in saved['nodes']] == [
            'table.m49_region', 'chart.bar', 'report.summary']
        assert saved['nodes'][1]['inputs'] == {'groups': 'n1.form'}
        assert saved['nodes'][2]['inputs'] == {'groups': 'n1.form'}
        assert saved['outputs'] == {'chart': 'n2.svg', 'report': 'n3.report'}
        missing, = _payload(call('assets', capsule=capsule))['files']
        assert missing['selector']['sha256'] == digest and not missing['verified']
        assert missing['error'] == 'asset_not_found'
        failure = _failure(call('run', capsule=capsule, request_id='original'))
        failed = failure['details']['run_id']
        assert failure['details'] == {'capsule_id': capsule, 'revision': revision, 'run_id': failed,
                                      'status': 'failed', 'failed_step': None, 'reason': 'asset_not_found'}
        failed_file = path / 'runs' / (failed + '.json')
        original = failed_file.read_bytes()
        stored = json.loads(original)['record']
        assert stored['steps'] == [] and 'result' not in stored and not list(cache.iterdir())
        assert stored['error'] == dict(code=failure['code'], message=failure['message'], reason='asset_not_found')
        assert (path / 'plan.json').read_bytes() == plan
    resume.set()
    linked = observations.get(timeout=45)
    assert linked.get('failed') == failed and failure['message'] in linked['reason'], linked
    assert digest in linked['verified'] and source.samefile(tmp_path / 'data/assets/blobs' / digest)
    with _codex(config, directory / '补链后重连') as (tools, call):
        assert set(tools) == {'analysis__' + verb for verb in VERBS}
        linked_file, = _payload(call('assets', capsule=capsule))['files']
        assert linked_file == {**missing, 'verified': True, 'error': None}
        assert _failure(call('run', capsule=capsule, request_id='original')) == failure
        assert _payload(call('list'))['capsules'] == [{**item, 'runs': [failed]}]
        record = _payload(call('run', capsule=capsule, request_id='after_link'))
        run = record['run_id']
        assert run != failed and record['capsule_id'] == capsule and record['revision'] == revision
        assert record['status'] == 'succeeded' and _digest(record['result']) == record['result_sha256']
        # docs/protocol/capsule-run.md retains the groups log and the digest of the released Form.
        expected_form = dict(dims=['sample', 'feature'], data=[[1, 3.0, 3.0], [2, 8.0, 4.0]],
                             labels=dict(sample={'Africa': 0, 'Asia': 1}, feature=dict(count=0, sum=1, mean=2)),
                             info={'missing_code': None}, axis_info={})
        for step in record['steps']:
            outputs = dict(step['outputs'])
            if step['id'] == 'n1':
                assert set(outputs) == {'groups'}
                outputs['form'] = expected_form
            assert step['status'] == 'succeeded' and _digest(outputs) == step['outputs_sha256']
            assert step['port_sha256'] == {name: _digest(value) for name, value in outputs.items()}
            assert step['source_sha256'] in frozen['manifest'].values()
            assert step['metadata_sha256'] in frozen['manifest'].values()
        assert [step['id'] for step in record['steps']] == ['n1', 'n2', 'n3']
        assert [step['operator'] for step in record['steps']] == [node['operator'] for node in saved['nodes']]
        assert record['steps'][0]['outputs']['groups'] == [
            {'group': 'Africa', 'count': 1, 'sum': 3, 'mean': 3},
            {'group': 'Asia', 'count': 2, 'sum': 8, 'mean': 4}]
        assert record['result'].keys() == {'chart', 'report'}
        assert _payload(call('run', capsule=capsule, request_id='after_link')) == record
        assert _payload(call('result', capsule=capsule, run=run)) == record
        for verb in ('result', 'export'):
            assert _failure(call(verb, capsule=capsule, run=failed)) == failure
        bundle = _payload(call('export', capsule=capsule, run=run))
        for key in ('capsule_id', 'run_id', 'revision', 'status', 'result_sha256'):
            assert bundle[key] == record[key]
        resume.set()
        observed = observations.get(timeout=45)
        assert observed.get('capsule') == capsule and observed['run'] == run, observed
        assert observed['rows'] == [['Africa', '1', '3', '3'], ['Asia', '2', '8', '4']]
        assert observed['chart'] == record['result']['chart'] and observed['report'] == record['result']['report']
        assert {'Africa: 3', 'Asia: 4'} <= set(ElementTree.fromstring(observed['chart']).itertext())
        assert '共 2 组，3 个有效值' in observed['report']
        files = wait_for_downloads(tmp_path)
        assert set(bundle['files']) == {'chart.svg', 'report.txt'}
        assert 'groups.json' not in bundle['files'] and not (files / 'groups.json').exists()
        for name, artifact in bundle['files'].items():
            data = (files / name).read_bytes()
            assert data == artifact['content'].encode() and len(data) == artifact['bytes']
            assert hashlib.sha256(data).hexdigest() == artifact['sha256']
        assert _payload(call('list')) == {'graphs': [graph], 'capsules': [{**item, 'runs': sorted([run, failed])}]}
        assert json.loads((path / 'runs' / (run + '.json')).read_bytes())['record'] == record
        resume.set()
        assert observations.get(timeout=45) == {'revoked': True}
        with pytest.raises(RuntimeError, match='401|Unauthorized'):
            call('list')
    assert (path / 'plan.json').read_bytes() == plan and failed_file.read_bytes() == original
    assert {p.stem for p in (path / 'runs').glob('*.json')} == {run, failed} and not list(cache.iterdir())
    record_property('codex_canvas', json.dumps({
        'revision': revision, 'capsule': capsule, 'failed': failed, 'failure_steps': len(stored['steps']),
        'run': run, 'steps': len(record['steps']), 'result_sha256': record['result_sha256'],
        'downloads': {name: artifact['sha256'] for name, artifact in bundle['files'].items()},
    }))

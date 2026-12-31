"""Named final outputs of frozen graphs under docs/protocol/{graph,capsule-run}.md."""

import hashlib
import json
from pathlib import Path
import time
from xml.etree import ElementTree

import httpx
import pytest

from operonsi import analysis, analysis_delegation, analysis_queue, mcp_server
from operonsi.accounts import Accounts
from test_analysis_http_mcp import gateway
from test_analysis_surfaces import analysts, provisioned
from runtime_assets import install
from test_codex_mcp_live import _codex, _payload, native_client


SALES = '\ufeff地区,收入\r\n002,3\r\n142,8\r\n002,5\r\n'
COSTS = '门店,支出\n南,2\n北,4\n南,6\n'
INPUTS = {'sales': SALES, 'costs': COSTS}
OUTPUTS = {'sales_figure': 'sales_chart.svg', 'sales_summary': 'sales_report.report',
           'cost_figure': 'cost_chart.svg', 'cost_summary': 'cost_report.report'}


def _check_hashes(step):
    for port, value in step['outputs'].items():
        assert step['port_sha256'][port] == analysis._digest(value)
    if step['outputs'].keys() == step['port_sha256'].keys():
        assert step['outputs_sha256'] == analysis._digest(step['outputs'])
    else:
        assert step['port_sha256'].keys() - step['outputs'].keys() == {'form'}
        assert len(bytes.fromhex(step['port_sha256']['form'])) == len(bytes.fromhex(step['outputs_sha256'])) == 32


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))


def _node(name, operator, inputs, **params):
    ref = {'library_id': 'tables', 'library_version': '1.4.2', 'operator_id': operator}
    return {'id': name, 'operator': ref, 'inputs': inputs, 'params': params}


def _graph():
    # Deliberate forward references, two branches, six steps and four implementations.
    return {'graph_id': 'regional_and_store', 'name': '按大区收入和按店支出',
            'inputs': {'sales': {'file': '收入.csv', 'type': 'text'},
                       'costs': {'file': '成本.csv', 'type': 'text'}},
            'nodes': [
                _node('sales_report', 'report.summary', {'groups': 'regions.form'}),
                _node('cost_chart', 'chart.bar', {'groups': 'cost_total.form'}),
                _node('sales_chart', 'chart.bar', {'groups': 'regions.form'}),
                _node('cost_total', 'table.group', {'csv': 'input.costs'}, group='门店', value='支出'),
                _node('regions', 'table.m49_region', {'csv': 'input.sales'}, column='地区', value='收入'),
                _node('cost_report', 'report.summary', {'groups': 'cost_total.form'}),
            ], 'outputs': dict(OUTPUTS)}


def _verify(record, bundle):
    assert record['status'] == 'succeeded'
    content = _json(record['result'])
    data = content.encode('utf-8')
    digest = hashlib.sha256(data).hexdigest()
    assert digest == record['result_sha256']
    header = {key: record[key] for key in ('revision', 'capsule_id', 'run_id', 'status', 'result_sha256')}
    assert bundle == {**header, 'files': {'outputs.json': {
        'content': content, 'bytes': len(data), 'sha256': digest, 'media_type': 'application/json'}}}


def _check_branches(record):
    steps = {item['id']: item for item in record['steps']}
    assert list(steps) == ['cost_total', 'regions', 'cost_chart', 'cost_report',
                           'sales_chart', 'sales_report']
    for step in steps.values():
        assert step['status'] == 'succeeded'
        _check_hashes(step)
    result = record['result']
    assert result.keys() == OUTPUTS.keys()
    for name, ref in OUTPUTS.items():
        owner, port = ref.split('.')
        assert result[name] == steps[owner]['outputs'][port]
    assert steps['regions']['outputs']['groups'] == [{'count': 2, 'group': 'Africa', 'mean': 4, 'sum': 8},
                                    {'count': 1, 'group': 'Asia', 'mean': 8, 'sum': 8}]
    assert steps['cost_total']['outputs']['groups'] == [{'count': 1, 'group': '北', 'mean': 4, 'sum': 4},
                                   {'count': 2, 'group': '南', 'mean': 4, 'sum': 8}]
    assert 'resolved' not in result
    for branch, label in [('sales', 'Africa'), ('cost', '南')]:
        assert label + ': 4' in set(ElementTree.fromstring(result[branch + '_figure']).itertext())
        assert label in result[branch + '_summary']


@pytest.mark.parametrize('outputs', [
    {'CON': 'chart.svg', 'con': 'summary.report'},
    {'custom_name': 'chart.svg'},
    {},
    {'report': 'summary.report', 'chart': 'chart.svg'},
])
def test_only_final_bindings_are_exported_without_replay_or_library(tmp_path, monkeypatch, outputs):
    ws = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})
    install(ws.data)
    graph = {**analysis.discover()['example']['graph'], 'outputs': outputs}
    revision = ws.save(_json(graph))['revision']
    capsule = ws.build(revision, _json({'csv': 'group,value\n北,3\n南,8\n'}))['capsule_id']
    record = ws.run(capsule)
    run = record['run_id']
    before = ws.list()
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('unexpected catalog access'))
    monkeypatch.setattr(analysis.interpreter, 'execute', lambda *a, **k: pytest.fail('unexpected replay'))
    # Record verification loads both job indexes. Restore each module's reference after the test.
    for module in (analysis, analysis_delegation, analysis_queue):
        monkeypatch.setattr(module, '_create', lambda *a, **k: pytest.fail('unexpected write'))
    expected = outputs.keys() | ({'chart.svg', 'summary.report'} - set(outputs.values()))
    assert record['result'].keys() == expected
    _verify(record, ws.export(capsule, run, format='json'))
    bundle = ws.export(capsule, run)
    assert bundle['files'].keys() == {'chart.svg', 'report.txt'}
    assert bundle['groups_source'] == 'grouped.groups'
    assert ws.list() == before


@pytest.mark.parametrize('labels,names,aliases', [
    ({'sales': 'chart.svg', 'copy': 'chart.svg'},
     {'chart': 'copy', 'report': 'summary.report'}, {'chart': ['sales']}),
    ({'report_2': 'summary.report', 'chart_2': 'chart.svg', 'chart': 'chart.svg', 'report': 'summary.report'},
     None, {'chart': ['chart_2'], 'report': ['report_2']}),
    ({'z': 'summary.report', 'a': 'summary.report', '0': 'summary.report'},
     {'chart': 'chart.svg', 'report': '0'}, {'report': ['a', 'z']}),
])
@pytest.mark.usefixtures("provisioned")
def test_grouped_aliases_preserve_every_name_and_deliver_each_file_once(
        analysts, tmp_path, record_property, labels, names, aliases):
    alice, _ = analysts
    graph = dict(analysis._group_graph('id', 'amount'), outputs=labels)
    revision = alice.cli('save', graph=_json(graph))['revision']
    assert alice.http('list')['graphs'][0]['output_count'] == 2
    cap = alice.mcp('build', revision=revision, inputs=_json({'csv': 'id,amount\n001,2\n1,7\n'}))['capsule_id']
    record = alice.http('run', capsule=cap)
    ids = dict(capsule=cap, run=record['run_id'])
    bindings = {**labels, **{ref: ref for ref in {'chart.svg', 'summary.report'} - set(labels.values())}}
    writers = {step['id'] + '.' + port: body for step in record['steps'] for port, body in step['outputs'].items()}
    expected = {label: writers[ref] for label, ref in bindings.items()}
    digest = hashlib.sha256(_json(expected).encode()).hexdigest()
    assert record['result'] == expected and digest == record['result_sha256']
    assert alice.http('preview', capsule=cap, expanded=True)['writer_outputs'] == bindings
    bundle = alice.cli('export', **ids)
    assert bundle['writer_aliases'] == aliases and bundle['result_sha256'] == digest
    assert bundle.get('writer_names') == names and ('writer_names' in bundle) == (names is not None)
    assert set(bundle['files']) == {'chart.svg', 'report.txt'} and bundle['groups_source'] == 'grouped.groups'
    for method in (alice.cli, alice.http, alice.mcp):
        assert method('export', **ids) == bundle
        _verify(record, method('export', **ids, format='json'))
    dest = tmp_path / '分组结果'
    delivery = alice.cli('export', **ids, output_dir=str(dest))
    assert {f.name for f in dest.iterdir()} == set(bundle['files'])
    for label, ref in bindings.items():
        name, single = ('chart.svg', 'result.svg') if ref == 'chart.svg' else ('report.txt', 'result.txt')
        assert (dest / name).read_bytes() == expected[label].encode()
        assert delivery['files'][name]['sha256'] == record['file_sha256'][label] == bundle['files'][name]['sha256']
        assert alice.mcp('export', **ids, output=label)['files'][single] == bundle['files'][name]
    assert alice.http('result', **ids) == record and alice.cli('list')['graphs'][0]['output_count'] == 2
    record_property('grouped_alias_delivery', _json(dict(
        acceptance=False, bindings=bindings, delivery=delivery['files'], result_sha256=digest,
        file_sha256=record['file_sha256'], aliases=aliases, interfaces=['cli', 'http', 'mcp'])))


@pytest.mark.parametrize('named', [False, True])
def test_grouped_aliases_cannot_hide_another_writer(tmp_path, named):
    from operonsi.libraries import install_library
    from operonsi.workspace_actions import perform
    from scripts.build_official_library import build
    from test_official_form_formats import _node as seed_node

    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    ws = analysis.Workspace(accounts.data_root, accounts.create('alice')['account'])
    install(ws.data)
    install_library(ws.data, build(tmp_path / 'wheels'))
    graph = analysis._group_graph('id', 'v')
    graph['nodes'].append(seed_node('to_csv', 'grouped.form'))
    graph['outputs']['another_chart'] = 'chart.svg'
    if named:
        graph['outputs']['other'] = 'to_csv.csv'
    revision = ws.save(_json(graph))['revision']
    cap = ws.build(revision, _json({'csv': 'id,v\n001,2\n1,7\n'}))['capsule_id']
    record = ws.run(cap)
    run = record['run_id']
    assert ws.list()['graphs'][0]['output_count'] == 3
    _verify(record, ws.export(cap, run, format='json'))
    csv = ws.export(cap, run, output='other' if named else 'to_csv.csv')['files']['result.csv']
    assert csv['content'] == 'count,sum,mean\r\n1,2.0,2.0\r\n1,7.0,7.0\r\n'
    with pytest.raises(analysis.AnalysisError) as error:
        ws.export(cap, run)
    assert error.value.code == 'unsupported_export'
    with pytest.raises(analysis.AnalysisError) as error:
        perform(accounts, 'alice', 'export', {'capsule': cap, 'run': run},
                expected_generation=accounts.peer_generation('alice'))
    assert error.value.code == 'unsupported_export'


def test_format_and_mixed_groups_do_not_change_default_export_or_skip_verification(tmp_path):
    ws = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})
    install(ws.data)
    example = analysis.discover()['example']
    graph = example['graph']
    graph['nodes'].append({**graph['nodes'][0], 'id': 'another'})
    graph['nodes'][1]['inputs']['groups'] = 'another.form'
    rev = ws.save(_json(graph))['revision']
    cap = ws.build(rev, _json(example['inputs']))['capsule_id']
    record = ws.run(cap)
    run = record['run_id']
    _verify(record, ws.export(cap, run, format='json'))
    with pytest.raises(analysis.AnalysisError) as error:
        ws.export(cap, run)
    assert error.value.code == 'unsupported_export'
    for value in ('', 'JSON', ' json', 'svg', 'grouped', '../result', 0, False, {}, []):
        with pytest.raises(analysis.AnalysisError) as error:
            ws.export(cap, run, format=value)
        assert error.value.code == 'invalid_argument'
    # A recomputed envelope and result hash cannot substitute for the actual step outputs.
    path = ws.capsules / cap / 'runs' / (run + '.json')
    record['result']['report'] = 'different result'
    record['result_sha256'] = analysis._digest(record['result'])
    path.write_bytes(analysis._encode({'record': record, 'sha256': analysis._digest(record)}))
    with pytest.raises(analysis.AnalysisError) as error:
        ws.export(cap, run, format='json')
    assert error.value.code == 'integrity_error'


def _supply(root, username, required):
    asset = root / 'data/workspaces' / username / '地区表.csv'
    asset.parent.mkdir(parents=True, exist_ok=True)
    asset.write_bytes((Path(__file__).resolve().parents[1] / 'assets/tables/m49-regions.csv').read_bytes())
    from runtime_assets import runtime_path
    from scripts.build_operator_runtime import FILENAME, SHA256

    assert required['id'] == 'm49_regions'
    with (asset.parent / FILENAME).open("xb") as stream:
        stream.write(runtime_path().read_bytes())
    return _json({required['selector']['sha256']: asset.name, SHA256: FILENAME})


def test_multiple_inputs_cross_client_failure_and_scoped_export(analysts, tmp_path):
    alice, bob = analysts
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    owner = accounts.list(only='owner')[0]
    saved = alice.mcp('save', graph=_json(_graph()))
    revision = saved['revision']
    assert alice.http('show', revision=revision) == saved == alice.cli('show', revision=revision)
    for bad in ({'sales': SALES}, {**INPUTS, 'other': ''}, {**INPUTS, 'costs': 42}):
        alice.mcp('build', revision=revision, inputs=_json(bad), error='build_failed')
    assert not alice.http('list')['capsules']
    capsule = alice.cli('build', revision=revision, inputs=_json(INPUTS))['capsule_id']
    runtime, required = alice.mcp('assets', capsule=capsule)['files']
    assert not runtime['verified'] and runtime['id'] == 'cpython_3_12_16_x86_64'
    failed = alice.mcp('run', capsule=capsule, error='environment_failed')['details']
    assert failed['failed_step'] is None
    alice.http('export', capsule=capsule, run=failed['run_id'], format='json', error='environment_failed')
    analysis.Workspace(accounts.data_root, owner).link(_supply(tmp_path, 'owner', required))
    record = alice.http('run', capsule=capsule)
    _check_branches(record)
    ids = dict(capsule=capsule, run=record['run_id'])
    before = alice.http('list')
    bundle = alice.mcp('export', **ids, format='json')
    _verify(record, bundle)
    for read, other in ((alice.cli, bob.cli), (alice.http, bob.http), (alice.mcp, bob.mcp)):
        assert read('export', **ids, format='json') == bundle
        read('export', **ids, error='unsupported_export')
        read('export', **ids, format='other', error='invalid_argument')
        other('export', **ids, format='json', error='not_found')
    key = accounts.issue_mcp_key('alice', scope='analysis.result')['key']
    denied = mcp_server.dispatch_tool(tmp_path, key, 'analysis.export', {**ids, 'format': 'json'})
    assert denied['error']['code'] == 'scope_denied'
    assert alice.cli('list') == before

    bad = alice.http('build', revision=revision, inputs=_json({**INPUTS, 'sales': SALES.replace('002,5', '002,x')}))
    failed = alice.cli('run', capsule=bad['capsule_id'], error='step_failed')['details']
    assert failed['failed_step'] == 'regions'
    path, = (accounts.data_root / 'analysis').glob(
        '*/capsules/' + bad['capsule_id'] + '/runs/' + failed['run_id'] + '.json')
    prefix = json.loads(path.read_bytes())['record']
    assert [step['id'] for step in prefix['steps']] == ['cost_total', 'regions']
    assert 'result' not in prefix and prefix['steps'][-1]['status'] == 'failed'
    failure = alice.mcp('export', capsule=bad['capsule_id'], run=failed['run_id'], format='json', error='step_failed')
    checkpoint = dict(completed=1, total=6, remote=False)
    assert failure['details'] == {**failed, 'checkpoint': checkpoint} and 'files' not in failure
    retry = alice.http('run', capsule=bad['capsule_id'], resume_from=failed['run_id'], error='step_failed')['detail']
    assert retry['failed_step'] == 'regions' and retry['run_id'] != failed['run_id']
    resumed = json.loads(path.with_name(retry['run_id'] + '.json').read_bytes())['record']
    assert resumed['steps'] == prefix['steps'] and resumed['reused_steps'] == 1 and 'result' not in resumed
    assert resumed['resume_from'] == failed['run_id'] and json.loads(path.read_bytes())['record'] == prefix


@native_client
@pytest.mark.parametrize('gateway', [('analysis.*,analysis.submit,analysis.status', False)], indirect=True)
def test_codex_named_outputs_from_two_inputs_and_read_only_reconnect(gateway, tmp_path, record_property):
    config, owner, cli, initial = gateway
    with _codex(config, tmp_path / '编图') as (tools, call):
        schema = tools['analysis__export']['inputSchema']
        assert set(schema['required']) == {'capsule', 'run'} and 'format' in schema['properties']
        assert 'analysis__link' not in tools and 'analysis__review' not in tools
        assert len(_payload(call('discover'))['operators']) == 4
        saved = _payload(call('save', graph=_json(_graph())))
        rev = saved['revision']
        assert _payload(call('show', revision=rev)) == saved
        capsule = _payload(call('build', revision=rev, inputs=_json(INPUTS)))['capsule_id']
        preview = _payload(call('preview', capsule=capsule))
        assert preview['inputs'] == [{'id': key, 'bytes': len(value.encode())} for key, value in sorted(INPUTS.items())]
        assert len(preview['operators']) == 4 and preview['sent'] is False
        path, = (tmp_path / 'data/analysis').glob('*/capsules/' + capsule + '/plan.json')
        original = path.read_bytes()
        files = json.loads(original)['files']
        assert len(files) == 20 and sum(p.endswith("/validation.json") for p in files) == 4 and all(text in files.values() for text in INPUTS.values())
        assert sum(path.endswith('/operator.md') for path in files) == 4
        assert [a['id'] for a in json.loads(files['asset-plan.json'])['entries']] == [
            'cpython_3_12_16_x86_64', 'm49_regions']
        missing = call('run', capsule=capsule)
        assert missing['isError'] and 'environment_failed' in missing['content'][0]['text']
        failed, = (path.parent / 'runs').glob('*.json')
        assert json.loads(failed.read_bytes())['record']['steps'] == []
        runtime, required = _payload(call('assets', capsule=capsule))['files']
        assert not runtime['verified'] and runtime['id'] == 'cpython_3_12_16_x86_64'
        cli('analysis', 'link', '--sources', _supply(tmp_path, 'owner', required))
        record = _payload(call('run', capsule=capsule, request_id='two-inputs'))
        assert _payload(call('run', capsule=capsule, request_id='two-inputs')) == record
        _check_branches(record)
        ids = dict(capsule=capsule, run=record['run_id'])
        assert _payload(call('result', **ids)) == record
        denied = call('export', **ids)
        assert denied['isError'] and 'unsupported_export' in denied['content'][0]['text']
        assert call('export', **ids, format='zip')['isError']
        bundle = _payload(call('export', **ids, format='json'))
        _verify(record, bundle)
        queued = _payload(call('submit', capsule=capsule, request_id='background'))
        deadline = time.monotonic() + 30
        while (status := _payload(call('status', run=queued['run_id'])))['state'] in ('queued', 'started'):
            assert time.monotonic() < deadline
            time.sleep(.1)
        assert status['state'] == 'succeeded'
        again = _payload(call('export', capsule=capsule, run=queued['run_id'], format='json'))
        assert again == {**bundle, 'run_id': queued['run_id']}
        history = _payload(call('list'))
        entry, = history['capsules']
        assert set(entry['runs']) == {record['run_id'], queued['run_id'], failed.stem}
        assert path.read_bytes() == original

    args = {'command': 'analysis.export', 'args': {**ids, 'format': 'json'}}
    assert owner.post('/api/execute', json=args).json()['error']['code'] == 'not_found'
    with httpx.Client(base_url=config['url'].removesuffix('/mcp'), trust_env=False) as web:
        login = web.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        web.headers['Authorization'] = 'Bearer ' + login.raise_for_status().json()['token']
        assert web.post('/api/execute', json=args).raise_for_status().json()['result'] == bundle
    issued = cli('mcp-token', 'issue', '--account', 'alice', '--scope', '@results')
    owner.post('/api/mcp-service', json={'key_id': issued['key_id']}).raise_for_status()
    cli('mcp-token', 'revoke', initial)
    assert owner.post('/mcp', headers=config['headers'], json={}).status_code == 401
    readonly = issued['mcp_config']['mcpServers']['operonsi']
    with _codex(readonly, tmp_path / '只读接续') as (tools, call):
        assert set(tools) == {'analysis__list', 'analysis__result', 'analysis__export'}
        assert _payload(call('list')) == history
        branch_matches = {}
        for group, value, node in [('门店', '支出', 'cost_total'), ('地区', '收入', 'regions')]:
            found = _payload(call('list', group=group, value=value))
            branch_matches[node] = found
            assert found == dict(group=group, value=value, matches=[
                dict(capsule_id=capsule, run_id=rid, revision=rev, status=status, matched_steps=[node])
                for rid, status in sorted([(record['run_id'], 'succeeded'), (queued['run_id'], 'succeeded'),
                                           (failed.stem, 'failed')])])
        assert _payload(call('list', group='门店', value='收入'))['matches'] == []
        assert _payload(call('list', group='地区', value='支出'))['matches'] == []
        record_property('native_column_history', _json(branch_matches))
        assert _payload(call('result', **ids)) == record
        assert _payload(call('export', **ids, format='json')) == bundle
    cli('mcp-token', 'revoke', issued['key_id'])
    assert owner.post('/mcp', headers=readonly['headers'], json={}).status_code == 401
    cli('logout')
    cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')
    from test_cli_output_files import verify_saved

    flags = ('analysis', 'export', '--capsule', capsule, '--run', ids['run'], '--format', 'json')
    assert cli(*flags) == bundle
    dest = tmp_path / '七步交付'
    saved = cli(*flags, '--output-dir', str(dest))
    verify_saved(saved, dest, bundle)
    assert list(dest.iterdir()) == [dest / 'outputs.json']
    assert json.loads((dest / 'outputs.json').read_bytes()) == record['result']
    assert cli('analysis', 'list') == history


@native_client
@pytest.mark.parametrize('gateway', [('analysis.*', False)], indirect=True)
@pytest.mark.usefixtures("provisioned")
def test_codex_large_named_outputs_are_complete_json_and_not_individual_paths(gateway, tmp_path):
    config, _, cli, key = gateway
    names = ['east', 'west']
    graph = {'graph_id': 'both', 'inputs': {k: {'type': 'text', 'file': k + '.csv'} for k in names},
             'nodes': [_node(k, 'table.group', {'csv': 'input.' + k}, group='g', value='v') for k in names],
             'outputs': {'CON': 'east_write.report', 'con': 'west_write.report'}}
    graph['nodes'].extend(_node(k + '_write', 'report.summary', {'groups': k + '.form'}) for k in names)
    csv = 'g,v\n' + ''.join(f'A{i},1\n' for i in range(3000))
    raw = _json({'east': csv + 'A1,2\n' * 11000, 'west': csv + 'A2,3\n' * 11000})
    assert len(raw.encode()) > 128 * 1024
    with _codex(config, tmp_path / '大表') as (_, call):
        rev = _payload(call('save', graph=_json(graph)))['revision']
        cap = _payload(call('build', revision=rev, inputs=raw))['capsule_id']
        record = _payload(call('run', capsule=cap))
        bundle = _payload(call('export', capsule=cap, run=record['run_id'], format='json'))
        _verify(record, bundle)
        assert bundle['files']['outputs.json']['bytes'] > 256 * 1024
        for label, target, total in [('CON', 'A1', 22001), ('con', 'A2', 33001)]:
            name = 'east' if label == 'CON' else 'west'
            rows = next(step for step in record['steps'] if step['id'] == name)['outputs']['groups']
            assert len(record['result'][label].splitlines()) == 3002
            assert len(rows) == 3000 and next(row for row in rows if row['group'] == target)['sum'] == total
    cli('mcp-token', 'revoke', key)


def test_column_history_counts_each_run_once_and_only_follows_final_outputs(tmp_path):
    ws = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})
    install(ws.data)
    graph = {
        'graph_id': 'two_metrics',
        'inputs': {'csv': {'type': 'text', 'file': 'input.csv'}},
        'nodes': [
            _node('draw', 'chart.bar', {'groups': 'first.form'}),
            _node('write', 'report.summary', {'groups': 'second.form'}),
            _node('second', 'table.group', {'csv': 'input.csv'}, group='部门', value='实收'),
            _node('unused', 'table.group', {'csv': 'input.csv'}, group='部门', value='预算'),
            _node('first', 'table.group', {'csv': 'input.csv'}, group=' 部门 ', value=' 实收 '),
        ],
        'outputs': {'figure': 'draw.svg', 'alias': 'draw.svg', 'text': 'write.report'},
    }
    rev = ws.save(_json(graph))['revision']
    cap = ws.build(rev, _json({'csv': '部门,实收,预算\nA,5,8\n'}))['capsule_id']
    run = ws.run(cap)
    assert any(step['id'] == 'unused' for step in run['steps'])
    assert ws.list(group='部门', value='预算')['matches'] == []
    hit, = ws.list(group='部门', value='实收')['matches']
    assert hit == dict(capsule_id=cap, run_id=run['run_id'], revision=rev, status='succeeded',
                       matched_steps=['first', 'second'])


@native_client
@pytest.mark.parametrize('gateway', [
    ('analysis.save,analysis.build,analysis.run,analysis.list,analysis.export', False)], indirect=True)
@pytest.mark.usefixtures("provisioned")
def test_codex_traces_a_selected_figure_to_its_frozen_input_with_identical_columns(gateway, tmp_path, record_property):
    from test_codex_queue_live import _select

    config, owner, cli, key = gateway
    columns = dict(group='部门', value='实收')
    raw = {'x': '部门,实收\nA,4\nA,\n', 'y': '部门,实收\nA,3\nA,5\n'}
    graph = {
        'graph_id': 'department_means',
        'inputs': {k: {'type': 'text', 'file': k + '.csv'} for k in raw},
        'nodes': [
            _node('a', 'table.group', {'csv': 'input.x'}, **columns),
            _node('z', 'table.group', {'csv': 'input.y'}, **columns),
            _node('c1', 'chart.bar', {'groups': 'z.form'}),
            _node('c2', 'chart.bar', {'groups': 'a.form'}),
        ],
    }
    runs, base = [], {}
    with _codex(config, tmp_path / '改接图表') as (_, call):
        for ref in ('c1.svg', 'c2.svg'):
            saved = _payload(call('save', graph=_json(dict(graph, outputs={'figure': ref})), **base))
            base = {'base_revision': saved['revision']}
            cap = _payload(call('build', revision=saved['revision'], inputs=_json(raw)))['capsule_id']
            run = _payload(call('run', capsule=cap))
            assert (run['revision'], run['capsule_id'], run['status']) == (saved['revision'], cap, 'succeeded')
            runs.append(run)
        old, current = runs
        assert all(old[k] != current[k] for k in ('revision', 'capsule_id', 'run_id'))
        history = _payload(call('list'))
        assert [g['revision'] for g in history['graphs'] if g['current']] == [current['revision']]
        control = _payload(call('export', capsule=current['capsule_id'], run=current['run_id'], format='json'))
        _verify(current, control)
    cli('mcp-token', 'revoke', key)

    readonly, key = _select(cli, owner, 'analysis.list,analysis.result,analysis.show,analysis.export')
    with _codex(readonly, tmp_path / '按旧运行号查收') as (tools, call):
        assert set(tools) == {'analysis__list', 'analysis__result', 'analysis__show', 'analysis__export'}
        found = _payload(call('list', **columns))
        expected = [dict(capsule_id=r['capsule_id'], run_id=r['run_id'], revision=r['revision'],
                         status='succeeded', matched_steps=['a', 'z']) for r in (old, current)]
        assert found == dict(columns, matches=sorted(expected, key=lambda row: row['capsule_id']))
        selected, = [row for row in found['matches'] if row['run_id'] == old['run_id']]
        ids = dict(capsule=selected['capsule_id'], run=selected['run_id'])
        record = _payload(call('result', **ids))
        assert record == old and record['steps'] == current['steps']
        shown = _payload(call('show', revision=record['revision']))
        assert shown['revision'] == selected['revision']
        frozen = shown['graph']
        assert frozen == dict(graph, outputs={'figure': 'c1.svg'})
        nodes = {node['id']: node for node in frozen['nodes']}
        chart, port = frozen['outputs']['figure'].split('.')
        group, output = nodes[chart]['inputs']['groups'].split('.')
        source = nodes[group]['inputs']['csv'].removeprefix('input.')
        assert selected['matched_steps'] == ['a', 'z'] and group == 'z' and output == 'form' and source == 'y'
        path, = (tmp_path / 'data/analysis').glob('*/capsules/' + ids['capsule'] + '/plan.json')
        files = json.loads(path.read_bytes())['files']
        assert json.loads(files['graph.json']) == frozen
        assert files['inputs/' + hashlib.sha256(source.encode()).hexdigest() + '.txt'] == raw['y']
        steps = {step['id']: step for step in record['steps']}
        for name in (group, chart):
            step = steps[name]
            assert step['status'] == 'succeeded' and step['operator'] == nodes[name]['operator']
            _check_hashes(step)
        assert steps[group]['outputs']['groups'] == [dict(group='A', count=2, sum=8, mean=4)]
        assert steps['a']['outputs']['groups'] == [dict(group='A', count=1, sum=4, mean=4)]
        svg = steps[chart]['outputs'][port]
        assert 'A: 4' in ElementTree.fromstring(svg).itertext()
        assert svg == steps['c2']['outputs']['svg']
        assert record['result'] == {'figure': svg, 'c2.svg': svg}
        assert current['result'] == {'figure': svg, 'c1.svg': svg}
        bundle = _payload(call('export', **ids, format='json'))
        _verify(record, bundle)
        assert bundle['files'] != control['files'] and record['result']['figure'] == current['result']['figure']
        assert _payload(call('list')) == history
    cli('mcp-token', 'revoke', key)
    record_property('native_branch_history', _json(dict(
        search=found, selected=selected, graph=frozen, source=source, steps=steps, current=current['revision'],
        export_sha256=record['result_sha256'], final_files_equal=True, history_unchanged=True,
        synthetic=True, model_judgement=False, acceptance=False)))


def _grouped_focus_case():
    inputs = {'x': '部门,实收,预算\nA,4,8\nA,,8\n', 'y': '部门,实收,预算\nA,3,8\nA,5,8\n'}
    graph = {'graph_id': 'grouped_focus', 'inputs': {k: {'file': k + '.csv', 'type': 'text'} for k in inputs},
             'nodes': [_node('a', 'table.group', {'csv': 'input.x'}, group='部门', value='实收'),
                       _node('z', 'table.group', {'csv': 'input.y'}, group='部门', value='实收'),
                       _node('c1', 'chart.bar', {'groups': 'z.form'}),
                       _node('r', 'report.summary', {'groups': 'z.form'})],
             'outputs': {'chart': 'c1.svg', 'report': 'r.report'}}
    return graph, inputs


@pytest.mark.usefixtures("provisioned")
def test_standard_export_points_to_the_group_feeding_both_files(analysts, record_property):
    alice, bob = analysts
    graph, inputs = _grouped_focus_case()
    revision = alice.http('save', graph=_json(graph))['revision']
    capsule = alice.cli('build', revision=revision, inputs=_json(inputs))['capsule_id']
    record = alice.http('run', capsule=capsule)
    history = alice.cli('list')
    ids = dict(capsule=capsule, run=record['run_id'])
    columns = dict(group='部门', value='实收')
    match = dict(capsule_id=capsule, revision=revision, run_id=ids['run'], status='succeeded', matched_steps=['z'])
    searches = {}
    bundle = alice.cli('export', **ids)
    for read in (alice.cli, alice.http, alice.mcp):
        searches[read.__name__] = read('list', **columns)
        assert read('result', **ids) == record
        assert read('export', **ids) == bundle
    assert bob.mcp('list', **columns) == dict(columns, matches=[])
    assert alice.mcp('show', revision=revision)['graph'] == dict(
        graph, inputs={key: {'type': 'text'} for key in inputs})
    assert alice.cli('list') == history
    steps = {step['id']: step['outputs'] for step in record['steps']}
    assert steps['a']['groups'] == [dict(group='A', count=1, sum=4, mean=4)]
    assert 'groups' not in record['result'] and steps['z']['groups'] == [dict(group='A', count=2, sum=8, mean=4)]
    files = bundle['files']
    assert set(files) == {'chart.svg', 'report.txt'}
    assert bundle['groups_source'] == 'z.groups'
    assert files['chart.svg']['content'] == steps['c1']['svg']
    assert files['report.txt']['content'] == steps['r']['report']
    record_property('standard_group_history', _json(dict(
        graph=graph, inputs=inputs, searches=searches, record=record, export=bundle, history_unchanged=True)))
    assert searches == {key: dict(columns, matches=[match]) for key in ('cli', 'http', 'mcp')}


@native_client
@pytest.mark.parametrize('gateway', [('@results', False)], indirect=True)
@pytest.mark.usefixtures("provisioned")
def test_codex_traces_crossed_named_figures_in_one_run(gateway, tmp_path, record_property):
    from test_analysis_metric_review import CSV, _expected, _sha
    from test_codex_queue_live import _denied, _select

    config, owner, cli, key = gateway
    intended = {'actual': '实收', 'budget': '预算'}

    def graph(first, second):
        return {
            'graph_id': 'two_figures', 'inputs': {'csv': {'type': 'text', 'file': '部门.csv'}},
            'nodes': [_node('g1', 'table.group', {'csv': 'input.csv'}, group='部门', value='实收'),
                      _node('g2', 'table.group', {'csv': 'input.csv'}, group='部门', value='预算'),
                      _node('c1', 'chart.bar', {'groups': first + '.form'}),
                      _node('c2', 'chart.bar', {'groups': second + '.form'})],
            'outputs': {'actual': 'c1.svg', 'budget': 'c2.svg'}}

    with httpx.Client(base_url=owner.base_url, trust_env=False, timeout=15) as web:
        login = web.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        web.headers['Authorization'] = 'Bearer ' + login.raise_for_status().json()['token']

        def api(verb, **args):
            command = {'command': 'analysis.' + verb, 'args': args}
            return web.post('/api/execute', json=command).raise_for_status().json()['result']

        saved = api('save', graph=_json(graph('g2', 'g1')))
        rev = saved['revision']
        cap = api('build', revision=rev, inputs=_json({'csv': CSV}))['capsule_id']
        original = api('run', capsule=cap)
        current = api('save', graph=_json(graph('g1', 'g2')), base_revision=rev)
        history = api('list')
        assert current['revision'] != rev and current['graph'] == graph('g1', 'g2')
        assert [g['revision'] for g in history['graphs'] if g['current']] == [current['revision']]
        assert history['capsules'] == [dict(capsule_id=cap, revision=rev, runs=[original['run_id']])]

    reviews = {}
    for access in ('results', 'with_show'):
        expected = {'analysis__list', 'analysis__result', 'analysis__export'}
        if access == 'with_show':
            config, key = _select(cli, owner, 'analysis.list,analysis.result,analysis.export,analysis.show')
            expected.add('analysis__show')
        with _codex(config, tmp_path / access) as (tools, call):
            assert set(tools) == expected
            searches = {}
            match = dict(capsule_id=cap, revision=rev, run_id=original['run_id'], status='succeeded')
            for column, group in [('实收', 'g1'), ('预算', 'g2')]:
                found = _payload(call('list', group='部门', value=column))
                assert found == dict(group='部门', value=column, matches=[dict(match, matched_steps=[group])])
                searches[column], = found['matches']
            selected = searches[intended['actual']]
            ids = dict(capsule=selected['capsule_id'], run=selected['run_id'])
            record = _payload(call('result', **ids))
            assert record == original and {k: record[k] for k in match} == match
            bundle = _payload(call('export', **ids, format='json'))
            _verify(record, bundle)
            if access == 'results':
                assert 'graph' not in record and all(not {'inputs', 'params'} & s.keys() for s in record['steps'])
                _denied(call, 'show', revision=record['revision'])
            else:
                shown = _payload(call('show', revision=record['revision']))
                assert shown == saved and shown['graph'] == graph('g2', 'g1')
            assert _payload(call('list')) == history
            reviews[access] = dict(tools=sorted(tools), matches=searches, show_available=access == 'with_show',
                                   export_sha256=bundle['files']['outputs.json']['sha256'])
        cli('mcp-token', 'revoke', key)
        assert owner.post('/mcp', headers=config['headers'], json={}).status_code == 401

    frozen = shown['graph']
    nodes = {n['id']: n for n in frozen['nodes']}
    steps = {s['id']: s for s in record['steps']}
    assert list(steps) == list(nodes) and len(record['steps']) == len(nodes)
    for name, step in steps.items():
        assert step['status'] == 'succeeded' and step['operator'] == nodes[name]['operator']
        _check_hashes(step)
    assert record['result'].keys() == intended.keys()
    traced = {}
    for alias, ref in frozen['outputs'].items():
        chart, port = ref.split('.')
        group, output = nodes[chart]['inputs']['groups'].split('.')
        column = nodes[group]['params']['value']
        assert output == 'form' and searches[column]['matched_steps'] == [group]
        assert nodes[group]['inputs']['csv'] == 'input.csv'
        assert steps[group]['outputs']['groups'] == _expected(column)
        assert steps[chart]['outputs'][port] == record['result'][alias]
        traced[alias] = column
    assert traced == {'actual': '预算', 'budget': '实收'}
    assert steps['g1']['outputs_sha256'] != steps['g2']['outputs_sha256']
    svg = record['result']['actual']
    assert svg == record['result']['budget'] and {'A: 4', 'B: 4'} <= set(ElementTree.fromstring(svg).itertext())

    # Check the fixture independently of what the read-only sessions could retrieve.
    path, = (tmp_path / 'data/analysis').glob('*/capsules/' + cap + '/plan.json')
    plan = json.loads(path.read_bytes())
    assert plan['files']['graph.json'] == _json(frozen)
    assert plan['manifest']['graph.json'] == rev == _sha(_json(frozen))
    source = 'inputs/' + _sha('csv') + '.txt'
    assert plan['files'][source] == CSV and plan['manifest'][source] == _sha(CSV)
    cli('logout')
    cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')
    assert cli('analysis', 'result', '--capsule', cap, '--run', ids['run']) == record
    assert cli('analysis', 'show', '--revision', rev) == shown
    assert cli('analysis', 'list') == history
    record_property('native_crossed_figures', _json(dict(
        intended=intended, traced=traced, reviews=reviews, old=shown, current=current, record=record,
        fixture_csv=CSV, manifest=plan['manifest'], svg_sha256=_sha(svg), history_unchanged=True,
        synthetic=True, model_judgement=False, acceptance=False)))


@pytest.mark.parametrize('gateway', [('@results', False)], indirect=True)
def test_results_client_gets_named_output_guidance(gateway, record_property):
    import asyncio
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    config, _, _, _ = gateway

    async def inspect():
        async with httpx.AsyncClient(headers=config['headers'], trust_env=False) as client:
            async with streamable_http_client(config['url'], http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    hello = await session.initialize()
                    tools = {t.name: t.description for t in (await session.list_tools()).tools}
                    return hello.instructions, tools

    instructions, tools = asyncio.run(asyncio.wait_for(inspect(), timeout=20))
    assert set(tools) == {'analysis__list', 'analysis__result', 'analysis__export'}
    listing = tools['analysis__list']
    record_property('named_output_guidance', _json(dict(instructions=instructions, listing=listing,
                                                       tools=sorted(tools), acceptance=False)))
    assert 'graph.outputs' in instructions and 'analysis__show' in instructions
    assert 'source is unverified' in instructions
    assert 'matched_steps' in listing and '来源未核实' in listing


@native_client
@pytest.mark.parametrize('gateway', [('@analysis', False)], indirect=True)
@pytest.mark.usefixtures("provisioned")
def test_codex_group_precision_guidance_and_read_only_results(gateway, tmp_path, record_property):
    import csv
    import re
    from decimal import Decimal, localcontext

    from test_analysis_metric_review import _sha
    from test_codex_queue_live import _select

    from test_codex_mcp_live import _failed
    from test_table_group_precision import HEADER, MIXED

    mixed = HEADER + MIXED
    mean_case = mixed.replace('D,1e-400\n', '')
    raw = mean_case.replace('E,4e-324\nE,0\n', '')
    failures = []
    config, owner, cli, key = gateway
    readers = {'analysis__list', 'analysis__result', 'analysis__export'}
    sessions = {}
    for scope in ('@analysis', '@results'):
        if scope == '@results':
            config, key = _select(cli, owner, scope)
        try:
            with _codex(config, tmp_path / scope) as (tools, call):
                sessions[scope] = {k: spec.get('description', '') for k, spec in tools.items()}
                if scope == '@analysis':
                    assert set(tools) == readers | {'analysis__discover', 'analysis__group'}
                    for text, reason in ((mixed, 'line 7'), (mean_case, 'mean')):
                        reply = call('group', csv=text, group='group', value='value')
                        details = _failed(reply)
                        message = json.loads(reply['content'][0]['text'])['error']['message']
                        assert reason in message
                        failures.append(dict(csv=text, details=details, message=message))
                    original = _payload(call('group', csv=raw, group='group', value='value'))
                    ids = dict(capsule=original['capsule_id'], run=original['run_id'])
                    history = _payload(call('list'))
                else:
                    assert set(tools) == readers
                    for failure in failures:
                        d = failure['details']
                        for verb in ('result', 'export'):
                            assert _failed(call(verb, capsule=d['capsule_id'], run=d['run_id'])) == d
                    record = _payload(call('result', **ids))
                    bundle = _payload(call('export', **ids))
        finally:
            cli('mcp-token', 'revoke', key)
            assert owner.post('/mcp', headers=config['headers'], json={}).status_code == 401

    flags = ('--capsule', ids['capsule'], '--run', ids['run'])
    cli('logout')
    cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')
    try:
        assert _json(cli('analysis', 'result', *flags)) == _json(record) == _json(original)
        assert cli('analysis', 'export', *flags) == bundle
        assert cli('analysis', 'list') == history
    finally:
        cli('logout')
    all_runs = [original, *(item['details'] for item in failures)]
    assert len({r['run_id'] for r in all_runs}) == len({r['capsule_id'] for r in all_runs}) == 3
    assert sorted(history['capsules'], key=lambda item: item['capsule_id']) == [
        dict(capsule_id=r['capsule_id'], runs=[r['run_id']], revision=record['revision'])
        for r in sorted(all_runs, key=lambda item: item['capsule_id'])]
    assert record['status'] == 'succeeded' and _sha(_json(record['result'])) == record['result_sha256']
    grouped, chart, summary = record['steps']
    assert [s['operator']['operator_id'] for s in record['steps']] == ['table.group', 'chart.bar', 'report.summary']
    for step in record['steps']:
        assert step['status'] == 'succeeded'
        _check_hashes(step)
    result = dict(chart=chart['outputs']['svg'],
                  report=summary['outputs']['report'])
    assert _json(result) == _json(record['result'])
    files = bundle['files']
    assert bundle['groups_source'] == 'grouped.groups'
    assert {k: v for k, v in bundle.items() if k not in ('files', 'groups_source')} == {
        k: record[k] for k in ('revision', 'capsule_id', 'run_id', 'status', 'result_sha256')}
    assert set(files) == {'chart.svg', 'report.txt'}
    for name, value in [('chart.svg', result['chart']),
                        ('report.txt', result['report'])]:
        item = files[name]
        assert item['content'] == value and item['bytes'] == len(value.encode()) and item['sha256'] == _sha(value)

    # Use the synthetic @analysis argument here. The @results session reads only the record and export.
    values = {}
    for row in csv.DictReader(raw.splitlines()):
        if row['value'].strip():
            values.setdefault(row['group'], []).append(Decimal(row['value']))
    table = json.loads(_json(grouped['outputs']['groups']), parse_float=str)
    ns = '{http://www.w3.org/2000/svg}'
    bars = ElementTree.fromstring(result['chart']).findall(ns + 'g')
    assert [row['group'] for row in table] == sorted(values)
    observations = {}
    for row, bar, line in zip(table, bars, result['report'].splitlines()[2:], strict=True):
        label = row['group']
        with localcontext() as ctx:
            ctx.prec = 64
            count, total = len(values[label]), sum(values[label], Decimal(0))
            mean = total / count
        width = bar.find(ns + 'rect').get('width')
        printed = bar.findall(ns + 'text')[1].text
        report = re.fullmatch(r'"([A-G])"：有效值 (\d+) 个，合计 (\S+)，均值 (\S+)。', line)
        assert report and label == report[1] == bar.findtext(ns + 'title').split(': ')[0]
        observations[label] = dict(
            exact=dict(count=count, sum=str(total), mean=str(mean)), recorded=row,
            differs=dict(count=count != row['count'], sum=total != Decimal(row['sum']),
                         mean=mean != Decimal(row['mean'])),
            width=width, zero_width_nonzero_mean=Decimal(width) == 0 and Decimal(row['mean']) != 0,
            svg_mean_differs=Decimal(printed) != Decimal(row['mean']),
            report_count_differs=int(report[2]) != row['count'],
            report_sum_differs=Decimal(report[3]) != Decimal(row['sum']),
            report_mean_differs=Decimal(report[4]) != Decimal(row['mean']))
    record_property('native_group_precision', _json(dict(
        synthetic=True, model_judgement=False, acceptance=False, sessions=sessions, analysis_input_csv=raw,
        failures=failures, grouped=grouped, export=bundle, observations=observations, history_unchanged=True)))
    assert grouped['operator'] == {'library_id': 'tables', 'library_version': '1.4.2', 'operator_id': 'table.group'}
    assert set(observations) == set('ABCFG')
    assert not any(any(row['differs'].values()) for row in observations.values())
    assert observations['F']['width'] == '230.000' and observations['F']['recorded']['mean'] == '0.5'
    assert observations['B']['zero_width_nonzero_mean'] and not observations['C']['zero_width_nonzero_mean']
    assert observations['G']['svg_mean_differs'] and observations['G']['report_mean_differs']
    description = sessions['@results']['analysis__result']
    assert '精确' in description and '输入原文' in description and '零宽' in description
    hint = sessions['@analysis']['analysis__group']
    assert all(term in hint for term in ('tables', '1.4.2', '浮点', '十进制', '下溢'))

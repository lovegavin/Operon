"""Exercise local bindings and ZIP packaging from docs/protocol/capsule.md."""

import base64
import hashlib
import io
import json
import zipfile

import pytest

from operonsi import analysis, analysis_files, analysis_queue
from operonsi.accounts import Accounts
from operonsi.capsules import exchange, frozen
from runtime_assets import install
from test_analysis_files import COST, MARK, SALES, put, save, ws
from test_analysis_queue import local
from test_analysis_surfaces import analysts


def build(workspace, revision, files=None):
    return analysis_files.build(workspace, revision, files or {}, local_inputs=True)['capsule_id']


def bind(workspace, revision):
    graph = workspace.show(revision)['graph']
    files = {key: analysis_files.inspect_file(workspace, key + '.csv', graph_inputs=True) for key in graph['inputs']}
    return workspace.save(json.dumps(graph), base_revision=revision, files=files)['revision']


def test_direct_graph_read_recompute_and_no_raw_bytes(ws, tmp_path, monkeypatch):
    revision = save(ws, 'sales', 'cost')
    one = put(ws, 'sales.csv')
    two = put(ws, 'cost.csv', COST)
    revision = bind(ws, revision)
    capsule = build(ws, revision)
    plan_file = ws.capsules / capsule / 'plan.json'
    original = plan_file.read_bytes()
    plan = json.loads(original)
    assert not any(path.startswith('inputs/') for path in plan['files'])
    assert MARK.encode() not in original and str(tmp_path).encode() not in original
    assert frozen.verify(plan)[1] == {}
    assert ws.preview(capsule)['local_only'] and 'raw_inputs' in ws.preview(capsule)['excludes']
    assert ws.preview(capsule, expanded=True)['input_bytes'] == len(SALES) + len(COST)
    assert build(ws, revision) == capsule
    embedded = ws.build(revision, json.dumps({'sales': SALES.decode(), 'cost': COST.decode()}))['capsule_id']
    assert embedded != capsule
    save(ws, 'latest', base=revision)
    install(ws.data)
    monkeypatch.setattr(analysis, 'TABLES', ws.data / 'uninstalled')
    picks = []
    monkeypatch.setattr(analysis.interpreter.nodes, 'select_for_run', lambda *a: picks.append('scheduler'))
    first = ws.run(capsule)
    second = ws.run(capsule, 'second')
    assert first['status'] == second['status'] == 'succeeded'
    assert first['steps'][0]['outputs']['groups'][0]['sum'] in (6, 11)
    assert first['run_id'] != second['run_id']
    one.write_bytes(SALES.replace(b',8,', b',9,'))
    with pytest.raises(analysis.AnalysisError) as changed:
        ws.run(capsule)
    assert changed.value.code == 'input_changed'
    one.write_bytes(SALES)
    two.unlink()
    assert 'run_supported' not in ws.preview(capsule)
    with pytest.raises(analysis.AnalysisError) as missing:
        ws.run(capsule, 'retry')
    assert missing.value.code == 'not_found'
    assert ws.run(capsule, 'second') == second
    assert ws.result(capsule, first['run_id']) == first
    assert not picks
    assert ws.run(embedded)['status'] == 'succeeded'
    assert picks == ['scheduler']
    assert ws.trace(capsule, first['run_id'], capsule, second['run_id'])['raw_input_changes'] == []
    assert plan_file.read_bytes() == original


def test_inspection_import_and_binding_are_distinct(ws, tmp_path, monkeypatch):
    revision = save(ws, 'sales')
    put(ws, 'local/private.csv')
    files = {'sales': analysis_files.inspect_file(ws, 'local/private.csv')}
    capsule = build(ws, revision, files)
    archive = ws.export_capsule(capsule, compression_level=9)['files'][exchange.NAME]
    content = exchange.decode(archive['content'])
    assert b'local/private.csv' not in exchange.unpack(content)
    receiver = analysis.Workspace(tmp_path / 'another', {'username': 'alice', 'created_at': 'now'})
    assert save(receiver, 'sales') == revision
    put(receiver, 'local/private.csv')
    other = build(receiver, revision, files)
    assert other != capsule
    monkeypatch.setattr(analysis_files, '_read', lambda *a, **kw: pytest.fail('unexpected file read'))
    assert receiver.inspect_capsule(content)['local_only'] is True
    assert receiver.inspect_capsule(content)['run_supported'] is False
    receiver.import_capsule(content, capsule)
    assert receiver.preview(capsule)['run_supported'] is False
    rows = {item['capsule_id']: item for item in receiver.list()['capsules']}
    assert rows[capsule]['run_supported'] is False and 'run_supported' not in rows[other]
    with pytest.raises(analysis.AnalysisError) as exc:
        receiver.run(capsule)
    assert exc.value.code == 'local_only'
    # Copying the local addresses by hand cannot change root ownership.
    address = ws.graphs / 'bindings' / capsule
    (receiver.graphs / 'bindings' / capsule).write_bytes(address.read_bytes())
    with pytest.raises(analysis.AnalysisError, match='original'):
        receiver.run(capsule)
    address.write_text('{"sales":"other.csv"}')
    with pytest.raises(analysis.AnalysisError, match='original'):
        ws.run(capsule)


def test_queue_rechecks_files_and_preserves_prior_run(local, monkeypatch):
    accounts, _, queue, workspace, existing = local
    base = workspace.preview(existing)['revision']
    path = put(workspace, 'sales.csv')
    capsule = build(workspace, bind(workspace, save(workspace, 'sales', base=base)))
    ok = queue.submit(capsule, 'ok')
    assert analysis_queue.work_once(accounts)
    assert queue.status(ok['run_id'])['state'] == 'succeeded'
    job = queue.submit(capsule, 'pending')
    path.write_bytes(COST)
    monkeypatch.setattr(analysis.interpreter, 'execute', lambda *a, **kw: pytest.fail('ran changed input'))
    assert analysis_queue.work_once(accounts)
    assert queue.status(job['run_id'])['state'] == 'failed'
    assert queue.status(ok['run_id'])['state'] == 'succeeded'
    with pytest.raises(analysis.AnalysisError) as exc:
        queue.submit(capsule, 'bad')
    assert exc.value.code == 'input_changed'


def upload(client, directory, name, data):
    response = client.client.post('/api/workspace/upload',
                                  headers={'Authorization': 'Bearer ' + client.api_key},
                                  params={'name': name, 'directory': directory}, content=data)
    assert response.status_code == 201, response.text
    return response.json()['path']


def test_both_ends_reject_delegation_before_transfer(analysts):
    alice, bob = analysts
    example = alice.http('discover')['example']
    path = upload(alice, '~/data/', 'source.csv', example['inputs']['csv'].encode())
    files = {'csv': alice.http('inspect', path=path, graph_inputs=True)}
    revision = alice.http('save', graph=json.dumps(example['graph']), files=files)['revision']
    capsule = alice.http('build-files', revision=revision, files={}, local_inputs=True)['capsule_id']
    for client in (alice, bob):
        headers = {'Authorization': 'Bearer ' + client.api_key}
        for action in ('review', 'delegate', 'collect', 'cancel-remote'):
            reject = client.client.post('/api/execute', headers=headers,
                                        json={'command': 'analysis.' + action, 'args': {'capsule': capsule}})
            assert reject.status_code == 404 and reject.json()['error']['code'] == 'unknown_command'
        assert client.client.post('/api/compute/run', headers=headers, json={}).status_code in (404, 405)
    assert bob.http('list')['capsules'] == []
    # An explicitly transferred archive cannot carry the origin's local binding.
    archive = alice.http('export-capsule', capsule=capsule)['files'][exchange.NAME]
    source = upload(bob, '~/capsules/', exchange.NAME, exchange.decode(archive['content']))
    inspected = bob.http('inspect-capsule', source_path=source)
    assert inspected['local_only'] and not inspected['run_supported']
    bob.http('import-capsule', source_path=source, capsule=capsule)
    bob.http('submit', capsule=capsule, request_id='local', error='local_only')
    assert bob.http('jobs')['jobs'] == []


@pytest.mark.parametrize('mutation', ['both', 'missing', 'negative', 'boolean', 'extra', 'digest'])
def test_rehashed_invalid_local_plan_is_refused(ws, mutation):
    put(ws, 'sales.csv')
    plan = ws._plan(build(ws, bind(ws, save(ws, 'sales'))))[0]
    files = plan['files']
    refs = json.loads(files[frozen.LOCAL_INPUTS])
    item = refs['inputs']['sales']
    if mutation == 'both':
        files[frozen._input_path('sales')] = SALES.decode()
    elif mutation == 'missing':
        refs['inputs'].clear()
    elif mutation == 'negative':
        item['bytes'] = -1
    elif mutation == 'boolean':
        item['bytes'] = True
    elif mutation == 'extra':
        item['path'] = '../other.csv'
    else:
        item['sha256'] = 'x' * 64
    files[frozen.LOCAL_INPUTS] = frozen._json(refs)
    plan['manifest'] = frozen._manifest(files)
    plan['capsule_id'] = frozen._identity(plan['manifest'])
    with pytest.raises(ValueError):
        frozen.verify(plan)


def test_all_zip_levels_preserve_identity_and_default_bytes(ws, record_property):
    put(ws, 'sales.csv')
    revision = save(ws, 'sales')
    revision = bind(ws, revision)
    caps = (build(ws, revision), ws.build(revision, json.dumps({'sales': SALES.decode()}))['capsule_id'])
    for i, capsule in enumerate(caps):
        plan = (ws.capsules / capsule / 'plan.json').read_bytes()
        sizes = {}
        for level in range(10):
            file = ws.export_capsule(capsule, compression_level=level)['files'][exchange.NAME]
            data = base64.b64decode(file['content'], validate=True)
            assert file['sha256'] == hashlib.sha256(data).hexdigest()
            assert exchange.unpack(data) == plan
            assert ws.inspect_capsule(data)['capsule_id'] == capsule
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                info, = archive.infolist()
                assert info.compress_type == (zipfile.ZIP_DEFLATED if level else zipfile.ZIP_STORED)
            if level == 6:
                assert exchange.pack(plan) == data
            sizes[level] = len(data)
        record_property('embedded' if i else 'local', json.dumps(sizes))
    for bad in (-1, 10, 1.0, '6', True, False, None):
        with pytest.raises(ValueError):
            exchange.pack(plan, bad)


def test_cli_http_and_mcp(analysts):
    alice, _ = analysts
    example = alice.http('discover')['example']
    path = upload(alice, '~/data/', 'measurements.csv', example['inputs']['csv'].encode())
    source = alice.http('inspect', path=path, graph_inputs=True)
    revision = alice.cli('save', graph=json.dumps(example['graph']), files=json.dumps({'csv': source}))['revision']
    args = dict(revision=revision, local_inputs=True)
    result = alice.http('build-files', files={}, **args)
    assert alice.cli('build-files', files='{}', **args) == alice.mcp('build_files', files={}, **args) == result
    capsule = result['capsule_id']
    accounts = Accounts(alice.root / 'data', alice.root / 'secrets')
    alice.mcp_key = accounts.issue_mcp_key('alice', scope='analysis.export-capsule')['key']
    for level in [0, 9]:
        result = alice.http('export-capsule', capsule=capsule, compression_level=level)
        assert result == alice.cli('export-capsule', capsule=capsule, compression_level=level)
        assert alice.mcp('export-capsule', capsule=capsule, compression_level=level) == result
        assert alice.http('preview', capsule=capsule)['local_only']
        assert 'raw_inputs' in alice.http('preview', capsule=capsule)['excludes']
        assert b'inputs/' not in exchange.unpack(exchange.decode(result['files'][exchange.NAME]['content']))


def test_large_workspace_input_is_never_an_upload(local, monkeypatch, record_property):
    accounts, _, queue, workspace, existing = local
    base = workspace.preview(existing)['revision']
    value = ('group,value,comment\r\n' + ('Q,3,' + '数' * 180 + '\r\n') * 4200).encode()
    assert len(value) > 2 * analysis._MAX_INPUT
    source = put(workspace, 'sales.csv', value)
    revision = save(workspace, 'sales', base=base)
    with pytest.raises(analysis.AnalysisError, match='exceeds'):
        workspace.build(revision, json.dumps({'sales': value.decode()}, ensure_ascii=False))
    revision = bind(workspace, revision)
    stages = []
    scan = analysis_files._scan_local

    def observe(stream, *, metadata_only, **options):
        stages.append(metadata_only)
        return scan(stream, metadata_only=metadata_only, **options)

    monkeypatch.setattr(analysis_files, '_scan_local', observe)
    capsule = build(workspace, revision)
    preview = workspace.preview(capsule)
    assert preview['input_bytes'] == len(value) and preview['plan_bytes'] < len(value)
    assert len(stages) == 1
    job = queue.submit(capsule, 'large')
    assert stages == [True, True]
    assert analysis_queue.work_once(accounts)
    assert stages == [True, True, False]
    assert queue.status(job['run_id'])['state'] == 'succeeded'
    groups = workspace.result(capsule, job['run_id'])['steps'][0]['outputs']['groups']
    assert groups == [{'group': 'Q', 'count': 4200, 'sum': 12600, 'mean': 3}]
    record_property('workspace_file', json.dumps(dict(input_bytes=len(value), plan_bytes=preview['plan_bytes'],
                    sha256=hashlib.sha256(value).hexdigest(), groups=groups, capsule=capsule)))
    source.write_bytes(value[:-3] + b'x\r\n')
    with pytest.raises(analysis.AnalysisError) as bad:
        queue.submit(capsule, 'changed')
    assert bad.value.code in ('input_changed', 'invalid_inputs')


@pytest.mark.parametrize('data', [b'', b'\xef\xbb\xbf\n', b' ' * 262145, b'A' * 262144 + b'\0',
                                  b'a' * 262143 + b'\xe4\xb8', b'\xff'], ids=['empty', 'bom', 'blank', 'nul', 'short', 'binary'])
def test_local_file_must_be_valid_text(ws, data):
    put(ws, 'sales.csv', data)
    with pytest.raises(analysis.AnalysisError) as exc:
        build(ws, bind(ws, save(ws, 'sales')))
    assert exc.value.code == 'invalid_inputs'
    assert not ws.capsules.exists()

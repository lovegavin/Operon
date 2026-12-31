"""Installed table changes and frozen runs under docs/protocol/{operator-library,capsule-run}.md."""

import asyncio
from contextlib import contextmanager
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time

import httpx
import pytest

from scripts import install_server
from test_analysis_http_mcp import connect
from test_install_wheels import ROOT, wheels
from test_installer import archives
from test_release_tables import _cli, _tables, installed


REGION = 'table.m49_region'
BASE = {'chart.bar', 'report.summary', 'table.group'}


def _three_operators(tmp_path):
    stage = tmp_path / 'basic'
    shutil.copytree(ROOT / 'library/tables', stage,
                    ignore=shutil.ignore_patterns(REGION, '__pycache__', '*.egg-info', 'build'))
    subprocess.run([sys.executable, '-B', '-m', 'build', '--wheel', '--no-isolation'], cwd=stage,
                   env={**os.environ, 'PIP_NO_INDEX': '1', 'OPERONSI_TABLE_BUILD_ROOT': str(ROOT)},
                   stdout=subprocess.DEVNULL, timeout=90, check=True)
    wheel, = (stage / 'dist').glob('operonsi_table_library-*.whl')
    return wheel


@contextmanager
def _installed_gateway(root, password):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('OPERONSI_', 'PYTHONPATH', 'PYTHONHOME'))}
    env.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    origin = f'http://127.0.0.1:{port}'
    cmd = [sys.executable, '-B', root / 'bin/host_entry.py', 'host', 'serve',
           '--host', '127.0.0.1', '--port', str(port)]
    with subprocess.Popen(cmd, cwd=root.parent, env=env) as server, \
            httpx.Client(base_url=origin, trust_env=False, timeout=15) as web:
        try:
            deadline = time.monotonic() + 30
            while True:
                assert server.poll() is None and time.monotonic() < deadline
                try:
                    auth = web.post('/api/auth/login', json={'account': 'alice', 'password': password})
                    break
                except httpx.ConnectError:
                    time.sleep(.05)
            web.headers['Authorization'] = 'Bearer ' + auth.raise_for_status().json()['token']

            def api(verb, *, error=None, **kwargs):
                reply = web.post('/api/execute', json={'command': 'analysis.' + verb, 'args': kwargs})
                payload = reply.raise_for_status().json()
                assert payload['ok'] is (error is None), payload.get('error')
                if error:
                    assert payload['error']['code'] == error and payload['result'] is None
                    return payload['error']
                return payload['result']

            issued = _cli(root, 'mcp-token', 'issue', '--account', 'alice',
                          '--scope', 'analysis.result,analysis.export,analysis.run,analysis.submit,analysis.status')
            config = issued['mcp_config']['mcpServers']['operonsi']
            assert config['url'] == origin + '/mcp'
            web.post('/api/mcp-service', json={'key_id': issued['key_id']}).raise_for_status()
            try:
                yield api, config
            finally:
                _cli(root, 'mcp-token', 'revoke', issued['key_id'])
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
                pytest.fail('installed gateway failed to stop')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _verify_snapshot(plan, graph, csv, files, record):
    contents = plan['files']
    assert len(contents) == 15
    assert not any(path.endswith('/asset-plan.json') for path in contents)
    assert json.loads(contents['asset-plan.json'])['entries'][0]['id'] == 'm49_regions'
    assert plan['manifest'] == {path: _sha(text.encode()) for path, text in contents.items()}
    assert json.loads(contents['graph.json']) == graph
    assert plan['manifest']['graph.json'] == record['revision']
    assert [contents[k] for k in contents if k.startswith('inputs/')] == [csv]
    declarations = {}
    for path, text in contents.items():
        if path.endswith('/operator.json'):
            metadata = json.loads(text)
            name = metadata['operator_id']
            assert metadata == json.loads((files / name / 'operator.json').read_bytes())
            source = contents[path.removesuffix('json') + 'py'].encode()
            assert source == (files / name / 'operator.py').read_bytes()
            folder = path.removesuffix('operator.json')
            assert contents[folder + 'operator.md'].encode() == (files / name / 'operator.md').read_bytes()
            raw = contents[folder + 'validation.json'].encode()
            assert raw == (files / name / 'validation.json').read_bytes()
            evidence = json.loads(raw)
            assert evidence['source_sha256'] == _sha(source)
            assert evidence['metadata_sha256'] == _sha(text.encode())
            declarations[name] = (_sha(text.encode()), _sha(source))
    assert set(declarations) == (BASE - {'table.group'}) | {REGION}
    assert [step['operator'] for step in record['steps']] == [node['operator'] for node in graph['nodes']]
    for step in record['steps']:
        assert step['operator']['library_id'] == 'tables' and step['operator']['library_version'] == '1.3.0'
        assert (step['metadata_sha256'], step['source_sha256']) == declarations[step['operator']['operator_id']]


def test_selected_revision_survives_installed_library_changes_and_waiting_job(
        installed, wheels, tmp_path, record_property):
    root, data = installed
    _, full, _ = wheels
    basic = _three_operators(tmp_path)
    tables = root / 'releases/1/library/tables'
    password = 'Replay-Test-4198'
    install_server.create_admin(root, 'alice', password)
    assert _cli(root, 'login', '--user', 'alice', '--password-stdin', stdin=password + '\n')['logged_in']

    def cli(*args, stdin=''):
        return _cli(root, 'analysis', *args, stdin=stdin)

    _tables(root, 'install', full)
    assert len(cli('discover')['operators']) == 4
    graph = cli('discover', '--operator-id', REGION)['example']['graph']
    first = cli('save', '--graph-stdin', stdin=json.dumps(graph))
    next(node for node in graph['nodes'] if node['id'] == 'regions')['params']['value'] = 'other'
    last = cli('save', '--graph-stdin', '--base-revision', first['revision'], stdin=json.dumps(graph))
    assert first['revision'] != last['revision']
    csv = '\ufeffregion,value,other\r\n002,3,-8\r\n142,7,10\r\n002,1,2\r\n'
    inputs = json.dumps({'csv': csv})

    def build(saved):
        return cli('build', '--revision', saved['revision'], '--inputs-stdin', stdin=inputs)['capsule_id']

    old, new = build(first), build(last)
    assert old != new
    reference = ROOT / 'assets/tables/m49-regions.csv'
    asset, = cli('assets', '--capsule', old)['files']
    digest = _sha(reference.read_bytes())
    assert asset['selector']['sha256'] == digest and not asset['verified']
    source = data / 'workspaces/alice/m49.csv'
    source.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(reference, source)
    cli('link', '--capsule', old, '--sources', json.dumps({digest: source.name}))
    source.unlink()
    earlier = cli('run', '--capsule', old, '--request-id', 'earlier')
    current = cli('run', '--capsule', new, '--request-id', 'current')
    assert [row['sum'] for row in earlier['steps'][0]['outputs']['groups']] == [4, 7]
    assert [row['sum'] for row in current['steps'][0]['outputs']['groups']] == [-6, 10]
    original = cli('export', '--capsule', old, '--run', earlier['run_id'])
    waiting = cli('submit', '--capsule', old, '--request-id', 'waiting')
    assert waiting['state'] == 'queued'

    workspace, = (data / 'analysis').iterdir()
    for saved, record in ((first, earlier), (last, current)):
        path = workspace / 'capsules' / record['capsule_id'] / 'plan.json'
        assert reference.read_bytes() not in path.read_bytes()
        _verify_snapshot(json.loads(path.read_bytes()), saved['graph'], csv, tables, record)
    blob = data / 'assets/blobs' / digest
    evidence = {
        'files': {}, 'checks': [], 'catalogs': [],
        'revisions': {first['revision']: old, last['revision']: new},
        'wheels': {'full': _sha(full.read_bytes()), 'base': _sha(basic.read_bytes())},
    }

    def check_files(label, count):
        paths = [*workspace.glob('graphs/*.json'), *workspace.glob('graphs/current/*'),
                 *workspace.glob('capsules/*/plan.json'), *workspace.glob('capsules/*/runs/*.json'),
                 data / 'assets/store.json', blob]
        assert len(paths) == 7 + count
        state = {path.relative_to(data).as_posix(): {'sha256': _sha(path.read_bytes()),
                                                    'mtime_ns': path.stat().st_mtime_ns} for path in paths}
        assert all(state[key] == before for key, before in evidence['files'].items())
        evidence['files'].update(state)
        evidence['checks'].append({'stage': label, 'files': len(state), 'records': count})

    check_files('installed', 2)
    _tables(root, 'remove')
    _tables(root, 'install', basic)
    assert cli('status', '--run', waiting['run_id']) == waiting
    check_files('replaced', 2)
    with _installed_gateway(root, password) as (api, config):
        def catalog(expected, state='ready'):
            inventory = api('discover')
            assert {item['operator_id'] for item in inventory['operators']} == expected
            assert inventory['table_library']['state'] == state
            evidence['catalogs'].append(inventory['table_library'])
            assert api('show', revision=first['revision']) == first
            assert api('show', revision=last['revision']) == last
            assert api('run', capsule=old, request_id='earlier') == earlier
            assert api('result', capsule=new, run=current['run_id']) == current
            assert api('export', capsule=old, run=earlier['run_id']) == original
            assert api('assets', capsule=old)['files'][0]['verified']
            rows = api('list')['graphs']
            assert {g['revision']: g['current'] for g in rows} == {first['revision']: False, last['revision']: True}

        catalog(BASE)
        deadline = time.monotonic() + 30
        while (done := api('status', run=waiting['run_id']))['state'] in ('queued', 'started'):
            assert time.monotonic() < deadline
            time.sleep(.05)
        assert done == {**waiting, 'state': 'succeeded'}
        assert api('submit', capsule=old, request_id='waiting') == done
        api('build', revision=first['revision'], inputs=inputs, error='build_failed')
        assert api('result', capsule=old, run=done['run_id']) == {**earlier, 'run_id': done['run_id']}
        check_files('queued_replay_with_three', 3)
        _tables(root, 'repair', full)
        catalog(BASE | {REGION})
        assert api('build', revision=first['revision'], inputs=inputs)['capsule_id'] == old
        check_files('restored_four', 3)
        metadata = tables / REGION / 'operator.json'
        invalid = {**json.loads(metadata.read_bytes()), 'library_version': '2.0.0'}
        metadata.write_text(json.dumps(invalid), encoding='utf-8')
        catalog(BASE, 'invalid')
        api('build', revision=last['revision'], inputs=inputs, error='library_invalid')
        api('save', graph=json.dumps(first['graph']), error='library_invalid')
        api('run', capsule=new, request_id='earlier', error='request_conflict')
        replay = api('run', capsule=new, request_id='after_change')
        assert replay['run_id'] != current['run_id'] and replay == {**current, 'run_id': replay['run_id']}
        check_files('damaged_library_version', 4)
        _tables(root, 'repair', full)
        catalog(BASE | {REGION})
        _tables(root, 'remove')
        catalog(set(), 'absent')
        api('build', revision=first['revision'], inputs=inputs, error='build_failed')
        check_files('uninstalled', 4)

        # Reading a previous result never requires a fresh copy of the file.
        held = blob.rename(tmp_path / 'withheld.csv')
        try:
            assert api('assets', capsule=old)['files'][0]['error'] == 'asset_store_corrupt'
            assert api('export', capsule=old, run=earlier['run_id']) == original
            failure = api('run', capsule=old, request_id='without_file', error='environment_failed')
            failed = failure['detail']
            assert failed['revision'] == first['revision'] and failed['failed_step'] is None
            path = workspace / 'capsules' / old / 'runs' / (failed['run_id'] + '.json')
            record = json.loads(path.read_bytes())['record']
            assert record['steps'] == [] and 'result' not in record
            assert not list((workspace / 'cache').iterdir())
        finally:
            held.rename(blob)
        assert api('assets', capsule=old)['files'][0]['verified']
        assert api('run', capsule=old, request_id='without_file', error='environment_failed') == failure
        assert api('export', capsule=old, run=failed['run_id'], error='environment_failed') == failure
        check_files('restored_asset', 5)

        async def rerun():
            async with connect(config) as (_, call):
                assert await call('submit', capsule=old, request_id='waiting') == done
                assert await call('run', capsule=old, request_id='earlier') == earlier
                fresh = await call('run', capsule=old, request_id='after_remove')
                assert fresh == {**earlier, 'run_id': fresh['run_id']}
                bundle = await call('export', capsule=old, run=fresh['run_id'])
                assert bundle == {**original, 'run_id': fresh['run_id']}
                return fresh

        fresh = asyncio.run(asyncio.wait_for(rerun(), timeout=45))
        check_files('fresh_run_after_restore', 6)
    assert cli('run', '--capsule', old, '--request-id', 'after_remove') == fresh
    check_files('reopened', 6)
    runs = [item['run_id'] for item in (earlier, current, done, replay, failed, fresh)]
    assert len(set(runs)) == 6
    assert {p.stem for p in workspace.glob('capsules/*/runs/*.json')} == set(runs)
    assert not tables.exists() and not list((workspace / 'cache').iterdir())
    for item in original['files'].values():
        assert _sha(item['content'].encode()) == item['sha256']
    evidence.update(runs=runs, failed=failed['run_id'], failure_code=failure['code'],
                    result_digests={old: earlier['result_sha256'], new: current['result_sha256']},
                    exported={name: value['sha256'] for name, value in original['files'].items()})
    record_property('library_replay', json.dumps(evidence, sort_keys=True))

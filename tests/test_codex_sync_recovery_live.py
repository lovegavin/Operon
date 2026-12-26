"""Real Codex loss during synchronous execution, per docs/protocol/capsule-run.md."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

import pytest

from test_codex_lost_response_live import _DISCONNECTS
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import (
    BUNDLE, HOST, SHA, TABLE_RELEASE, TABLE_WHEEL, Initiator, Peer, _browser, _login, _verify_downloads,
)
from test_codex_queue_live import _select
from test_codex_restart_live import wait_for_endpoint
from test_studio_analysis_live import studio_chrome


def _tables(app, action):
    archive = Path(os.environ['OPERON_TEST_INITIATOR_ARCHIVE'])
    sums = (archive.parent / 'SHA256SUMS').read_text(encoding='ascii').splitlines()
    checksum, = [line.split()[0] for line in sums if line.endswith('  ' + TABLE_WHEEL)]
    source = archive.parent / TABLE_WHEEL
    assert hashlib.sha256(source.read_bytes()).hexdigest() == checksum
    launcher = app.root.parent / ('tables.cmd' if os.name == 'nt' else 'tables')
    args = [source] if action == 'install' else []
    subprocess.run([launcher, action, *args], cwd=app.cwd, env=app.env, check=True,
                   stdin=subprocess.DEVNULL, timeout=45, capture_output=True)


def _error(reply):
    assert reply['isError']
    error = json.loads(reply['content'][0]['text'])['error']
    assert error['code'] == 'worker_interrupted'
    return error['details']


def _interrupt(call, server, directory, args):
    # No hooks in the gateway, interpreter, client or HTTP transport.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(call, 'run', **args)
        deadline = time.monotonic() + 30
        while True:
            assert time.monotonic() < deadline and not pending.done() and server.poll() is None
            prepared = next((directory / 'cache').glob('run_*/*/run-*/2'), None)
            if prepared:
                server.kill()
                server.wait(timeout=10)
                break
            time.sleep(.002)
        with pytest.raises(RuntimeError) as caught:
            pending.result(timeout=45)
        assert any(reason in str(caught.value).lower() for reason in _DISCONNECTS)
    assert prepared.is_dir()
    return prepared.parents[2].name


def _freeze(cli):
    graph = cli('analysis', 'discover')['example']['graph']
    group, = [node for node in graph['nodes'] if node['operator']['operator_id'] == 'table.group']
    assert group['operator']['library_version'] == TABLE_RELEASE
    group['params'] = {'group': '地区', 'value': '净额'}
    graph['nodes'].extend({**group, 'id': 'crosscheck_' + str(i)} for i in range(10))
    saved = cli('analysis', 'save', '--graph-stdin', stdin=json.dumps(graph))
    csv = '\ufeff地区,净额\r\n"南,区",9\r\n北,-2\r\n北,\r\n北,6\r\n'
    capsule = cli('analysis', 'build', '--revision', saved['revision'], '--csv-stdin', stdin=csv)['capsule_id']
    return saved, capsule


def _check_interrupted(call, saved, capsule, runs, request):
    history = _payload(call('list'))
    assert history['capsules'] == [{'capsule_id': capsule, 'revision': saved['revision'],
                                   'runs': sorted(runs)}]
    for run in runs:
        ids = dict(capsule=capsule, run=run)
        detail = _error(call('result', **ids))
        assert detail == _error(call('export', **ids))
        assert detail['run_id'] == run and detail['failed_step'] is None
    if runs:
        assert _error(call('run', **request))['run_id'] == runs[0]


def _fresh_run(call, capsule, runs):
    fresh = _payload(call('run', capsule=capsule, request_id='settlement-2'))
    assert fresh['status'] == 'succeeded' and len(fresh['steps']) == 13
    assert fresh['run_id'] not in runs and fresh['capsule_id'] == capsule
    assert fresh['result'].keys() == {'chart', 'report'}
    readers = [step for step in fresh['steps'] if step['operator']['operator_id'] == 'table.group']
    assert len(readers) == 11
    assert readers[0]['outputs'] == {'groups': [
        {'group': '北', 'count': 2, 'sum': 4, 'mean': 2},
        {'group': '南,区', 'count': 1, 'sum': 9, 'mean': 9},
    ]}
    assert readers[0]['port_sha256'].keys() == {'form', 'groups'}
    assert all(step['outputs'] == readers[0]['outputs'] and step['port_sha256'] == readers[0]['port_sha256']
               for step in readers)
    assert fresh == _payload(call('run', capsule=capsule, request_id='settlement-2'))
    ids = dict(capsule=capsule, run=fresh['run_id'])
    exported = _payload(call('export', **ids))
    assert exported['groups_source'] == 'grouped.groups' and exported['files'].keys() == {'chart.svg', 'report.txt'}
    assert _payload(call('list'))['capsules'][0]['runs'] == sorted([*runs, ids['run']])
    return fresh, ids, exported


def _check_studio(cli, web, tmp_path, studio_chrome, password, capsule, runs, ids, exported):
    assert cli('analysis', 'list') == {'graphs': [], 'capsules': []}
    web.post('/api/auth/logout', json={}).raise_for_status()
    _login(web, 'alice', password)
    for run in runs:
        response = web.post('/api/execute', json={'command': 'analysis.result',
                                                  'args': {'capsule': capsule, 'run': run}})
        error = response.raise_for_status().json()['error']
        assert error['code'] == 'worker_interrupted' and error['detail']['run_id'] == run
    with _browser(web, tmp_path, studio_chrome) as studio:
        selected = studio('pickup', password=password, interrupted=runs, **ids)
        browser = _verify_downloads(studio, tmp_path, selected, capsule, ids['run'], exported)
    web.post('/api/auth/logout', json={}).raise_for_status()
    return browser


@native_client
def test_codex_lost_gateway_reconciles_named_and_unnamed_runs(tmp_path, record_property, studio_chrome):
    app = Initiator(tmp_path, record_property)
    cli = app.call
    portable = app.proof['mode'] == 'portable'
    if portable:
        _tables(app, 'install')
    app.login('alice', app.analyst)
    try:
        saved, capsule = _freeze(cli)
    finally:
        cli('logout')
    if portable:
        _tables(app, 'remove')
        app.login('alice', app.analyst)
        try:
            assert cli('analysis', 'discover')['operators'] == []
        finally:
            cli('logout')
    plan, = (app.root / 'data/analysis').glob('*/capsules/*/plan.json')
    original = plan.read_bytes()
    directory = plan.parents[2]
    scope = 'analysis.list,analysis.run,analysis.result,analysis.export'
    runs, pids, times, recovered = [], [], [], []
    request = dict(capsule=capsule, request_id='settlement')

    def inventory():
        return {item.name: item.lstat().st_size for item in sorted((directory / 'running').iterdir())}

    app.login('owner', app.owner)
    try:
        for index in range(3):
            # A new listener and new Codex client. Observe automatic recovery before any retry.
            started = time.monotonic()
            servers = []
            with app.serve(on_start=servers.append) as web:
                server, = servers
                wait_for_endpoint(server, app.root, str(web.base_url.join('/mcp')), started + 20,
                                  pids[-1] if pids else None)
                pids.append(server.pid)
                assert len(set(pids)) == len(pids)
                if runs:
                    last = plan.parent / 'runs' / (runs[-1] + '.json')
                    while not last.is_file():
                        assert time.monotonic() - started < 20
                        time.sleep(.025)
                    duration = time.monotonic() - started
                    stored = json.loads(last.read_bytes())['record']
                    assert stored['status'] == 'failed' and stored['error']['code'] == 'worker_interrupted'
                    assert not stored['steps'] and 'result' not in stored
                    recovered.append(round(duration, 3))
                    assert not any((directory / 'cache').iterdir())
                _login(web, 'owner', app.owner)
                config, key = _select(cli, web, scope)
                assert config['url'] == str(web.base_url.join('/mcp'))
                try:
                    with _codex(config, tmp_path / f'client-{index}') as (tools, call):
                        assert set(tools) == {'analysis__' + name for name in ('list', 'run', 'result', 'export')}
                        times.append(round(time.monotonic() - started, 3))
                        _check_interrupted(call, saved, capsule, runs, request)
                        if index < 2:
                            runs.append(_interrupt(call, server, directory, request if not index else {'capsule': capsule}))
                            assert len(set(runs)) == len(runs)
                            record_property('interrupted_files', json.dumps(dict(run=runs[-1], files=inventory())))
                            assert not (plan.parent / 'runs' / (runs[-1] + '.json')).exists()
                            continue
                        fresh, ids, exported = _fresh_run(call, capsule, runs)
                finally:
                    cli('mcp-token', 'revoke', key)
                browser = _check_studio(cli, web, tmp_path, studio_chrome, app.analyst, capsule, runs, ids, exported)
    finally:
        cli('logout')
    app.login('alice', app.analyst)
    try:
        assert cli('analysis', 'jobs') == {'jobs': []}
        assert cli('analysis', 'export', '--capsule', capsule, '--run', ids['run']) == exported
        assert cli('analysis', 'result', '--capsule', capsule, '--run', ids['run']) == fresh
        assert plan.read_bytes() == original
        remaining = inventory()
        record_property('recovered_files', json.dumps(dict(runs=runs, remaining=remaining, acceptance=False)))
        assert not remaining and not any((directory / 'cache').iterdir())
        assert len(list((plan.parent / 'runs').glob('*.json'))) == 3
    finally:
        cli('logout')
    record_property('sync_recovery', json.dumps({'processes': pids, 'first_tools_seconds': times,
                    'automatic_recovery_seconds': recovered, 'interrupted': runs,
                    'revision': saved['revision'], 'plan_sha256': hashlib.sha256(original).hexdigest(),
                    'steps': len(fresh['steps']), 'browser': browser, 'library_removed': portable}))


# Run only in Peer.install's new private directory. The supervisor owns both
# CLI children and takes no PID, command or storage path from other processes.
_REMOTE = """
import hashlib, json, os, signal, subprocess, sys, time
from pathlib import Path

phase = sys.argv[1]
root = Path('Operon/workspace/data/analysis')
plan, = root.glob('*/capsules/*/plan.json')
account = plan.parents[2]
cache = account / 'cache'
capsule = plan.parent.name
reported = dict(plan_sha256=hashlib.sha256(plan.read_bytes()).hexdigest(), capsule=capsule)
if phase == 'interrupt':
    assert not cache.exists()
    children, runs = [], []
    try:
        for flags in (['--request-id', 'settlement'], []):
            child = subprocess.Popen(['Operon/operon', '--json', 'analysis', 'run', '--capsule', capsule, *flags],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            children.append(child)
            deadline = time.monotonic() + 20
            while True:
                assert child.poll() is None and time.monotonic() < deadline
                active = [p.parents[2].name for p in cache.glob('run_*/*/run-*/2') if p.parents[2].name not in runs]
                if active:
                    run, = active
                    child.send_signal(signal.SIGSTOP)
                    runs.append(run)
                    break
                time.sleep(.002)
        assert len({x.pid for x in children}) == len(set(runs)) == 2
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=10)
    assert all(x.returncode == -signal.SIGKILL for x in children)
    assert not any((plan.parent / 'runs').glob('*.json'))
    assert all((cache / r).is_dir() for r in runs)
    reported.update(interrupted=runs, processes=[x.pid for x in children])
else:
    assert phase in ('reconciled', 'complete')
    deadline = time.monotonic() + 15
    while any(cache.iterdir()) or any((account / 'running').iterdir()):
        assert time.monotonic() < deadline
        time.sleep(.05)
    reports = [json.loads(p.read_bytes())['record'] for p in (plan.parent / 'runs').glob('*.json')]
    failed = [r for r in reports if r['status'] == 'failed']
    assert len(failed) == 2
    assert all(r['error']['code'] == 'worker_interrupted' and r['steps'] == [] and 'result' not in r for r in failed)
    assert len(reports) == (2 if phase == 'reconciled' else 3)
    assert not Path('Operon/workspace/data/root/session.json').exists()
    reported.update(interrupted=sorted(r['run_id'] for r in failed), clean=True)
print(json.dumps(reported))
"""


@native_client
@pytest.mark.skipif(not (HOST and BUNDLE and SHA and os.getenv('OPERON_TEST_SSH_BROWSER')),
                    reason='Dedicated Linux trial, portable build and browser required')
def test_remote_simultaneous_cli_loss_and_codex_recovery(tmp_path, record_property, request):
    peer = Peer()
    record_property('trial', peer.folder)
    record_property('bundle_sha256', SHA)
    record_property('install_seconds', peer.install())
    cli = peer.cli
    cli('account', 'bootstrap-token')
    owner = cli('account', 'bootstrap', '--user', 'owner', '--token-file')
    request.addfinalizer(lambda: peer.shell(
        'if test -f Operon/workspace/data/root/session.json; then Operon/operon --json logout; fi',
        label='logout',
    ))

    def login(user, password):
        assert cli('login', '--user', user, '--password-stdin', stdin=password + '\n')['logged_in']

    def inspect(phase):
        assert phase in ('interrupt', 'reconciled', 'complete')
        return json.loads(peer.shell('Operon/python/bin/python3 -I -B - ' + phase, stdin=_REMOTE, label=phase).stdout)

    login('owner', owner)
    grant = cli('elevated', 'issue', '--purpose', 'account.create', '--password-stdin', stdin=owner + '\n')
    password = cli('account', 'create', 'alice', '--role', 'agent', ticket=grant['token'])
    cli('logout')
    live = os.environ['OPERON_TEST_SSH_BROWSER']
    login('alice', password)
    assert cli('analysis', 'discover')['operators'] == []
    peer.shell('Operon/tables install ../' + TABLE_WHEEL, label='install')
    saved, capsule = _freeze(cli)
    peer.shell('Operon/tables remove', label='remove')
    assert cli('analysis', 'discover')['operators'] == []
    original = inspect('interrupt')
    runs = original['interrupted']
    assert original['capsule'] == capsule and len(set(runs)) == 2
    history = cli('analysis', 'list')
    assert history['capsules'] == [{'capsule_id': capsule, 'revision': saved['revision'], 'runs': []}]
    cli('logout')
    started = time.monotonic()
    with peer.gateway() as (web, _):
        recovered = inspect('reconciled')
        assert recovered == {'capsule': capsule, 'plan_sha256': original['plan_sha256'],
                             'interrupted': sorted(runs), 'clean': True}
        duration = round(time.monotonic() - started, 3)
        login('owner', owner)
        _login(web, 'owner', owner)
        config, key = _select(cli, web, 'analysis.list,analysis.run,analysis.result,analysis.export')
        try:
            assert config['url'] == str(web.base_url.join('/mcp'))
            started = time.monotonic()
            with _codex(config, tmp_path / '恢复') as (tools, call):
                assert set(tools) == {'analysis__' + name for name in ('list', 'run', 'result', 'export')}
                ready = round(time.monotonic() - started, 3)
                _check_interrupted(call, saved, capsule, runs, dict(capsule=capsule, request_id='settlement'))
                fresh, ids, exported = _fresh_run(call, capsule, runs)
        finally:
            cli('mcp-token', 'revoke', key)
        browser = _check_studio(cli, web, tmp_path, live, password, capsule, runs, ids, exported)
        cli('logout')
    login('alice', password)
    assert cli('analysis', 'jobs') == {'jobs': []}
    assert cli('analysis', 'export', '--capsule', capsule, '--run', ids['run']) == exported
    assert cli('analysis', 'result', '--capsule', capsule, '--run', ids['run']) == fresh
    cli('logout')
    assert inspect('complete') == recovered
    record_property('remote_recovery', json.dumps({**original, 'first_tools_seconds': ready,
                    'restart_and_ssh_check_seconds': duration, 'revision': saved['revision'],
                    'steps': len(fresh['steps']), 'browser': browser, 'library_removed': True,
                    'cache_empty': True, 'cli_logged_out': True}))

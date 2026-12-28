"""Recovery after a synchronous process dies, per docs/protocol/capsule-run.md."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from operon import analysis
from operon.accounts import Accounts
from operon.analysis_queue import LocalQueue, work_once
from operon.root_state import read_root_id
from runtime_assets import install
from test_analysis_queue import build, failure, snapshot, stored


# Stall at real assembly, execution or publication boundaries.
# The parent terminates this process without running finally blocks.
_PAUSE = """
from pathlib import Path
import sys, time
from operon import analysis, entry

signal, stage, *arguments = sys.argv[1:]
def pause():
    Path(signal).touch()
    time.sleep(120)

if stage == 'published':
    publish = analysis._publish
    def publish_then_pause(path, data):
        publish(path, data)
        if path.parent.name == 'runs':
            pause()
    analysis._publish = publish_then_pause
elif stage.startswith('progress'):
    import json
    replace = analysis.os.replace
    def pause_before_replace(src, dst, *args, **kwargs):
        if Path(dst).suffix == '.progress':
            draft = json.loads(Path(src).read_bytes())
            count = len(draft['outcome']['record']['steps'])
            if stage == 'progress-%d-%d' % (count, draft['running']):
                Path(signal + '.name').write_text(Path(src).name, encoding='utf-8')
                pause()
        return replace(src, dst, *args, **kwargs)
    analysis.os.replace = pause_before_replace
else:
    method = '_prepare' if stage == 'preparing' else '_run'
    original = getattr(analysis.interpreter, method)
    def perform(*args, **options):
        result = original(*args, **options)
        pause()
        return result
    setattr(analysis.interpreter, method, perform)
sys.exit(entry.main(arguments))
"""


@contextmanager
def paused_cli(root, marker, stage, *args):
    command = [sys.executable, '-B', '-c', _PAUSE, str(marker), stage,
               '--root', str(root), '--json', 'analysis', *args]
    env = {k: v for k, v in os.environ.items() if not k.startswith('OPERON_')}
    with subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1],
                          stdin=subprocess.DEVNULL, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        try:
            deadline = time.monotonic() + 30
            while not marker.is_file():
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(.025)
            yield process
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=15)


@pytest.fixture
def local(tmp_path):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    accounts.create('owner', 'owner')
    user = accounts.create('alice', password='Temporary-Test-701')['account']
    install(accounts.data_root)
    queue = LocalQueue(accounts, user)
    login = subprocess.run([sys.executable, '-B', '-m', 'operon.entry', '--root', str(tmp_path),
                            '--json', 'login', '--user', 'alice', '--password-stdin'],
                           input=b'Temporary-Test-701\n', cwd=Path(__file__).resolve().parents[1],
                           env={k: v for k, v in os.environ.items() if not k.startswith('OPERON_')},
                           capture_output=True, timeout=20)
    assert login.returncode == 0 and json.loads(login.stdout)['logged_in']
    return accounts, user, queue, queue.workspace, build(queue.workspace)


@pytest.mark.parametrize('request_id', [None, 'sale_1'], ids=['anonymous', 'named'])
@pytest.mark.parametrize('stage', ['preparing', 'first_step'])
def test_lost_cli_is_recovered_without_retry_or_step_replay(local, tmp_path, monkeypatch, request_id, stage):
    accounts, user, queue, ws, capsule = local
    plan = ws.capsules / capsule / 'plan.json'
    original = plan.read_bytes()
    stray = ws.base / 'cache' / 'run-orphan' / 'keep'
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b'unknown')
    options = ['--request-id', request_id] if request_id else []
    with paused_cli(tmp_path, tmp_path / 'stage', stage, 'run', '--capsule', capsule, *options):
        assert not work_once(accounts)
        assert queue.jobs() == {'jobs': []}
        assert ws.list()['capsules'][0]['runs'] == []
        if request_id:
            failure('request_in_progress', ws.run, capsule, request_id)
        active, = [p for p in stray.parent.parent.iterdir() if p != stray.parent]
        assert any(active.iterdir())
    fresh = Accounts(accounts.data_root, accounts.secrets_root)
    reopened = LocalQueue(fresh, user)
    before = snapshot(ws.base)
    assert reopened.jobs() == {'jobs': []}
    assert reopened.workspace.list()['capsules'][0]['runs'] == []
    assert snapshot(ws.base) == before
    with monkeypatch.context() as patch:
        patch.setattr(analysis.interpreter, 'execute', lambda *a, **k: pytest.fail('must not replay'))
        patch.setattr(analysis, '_catalog', lambda: pytest.fail('must not look up the library'))
        assert work_once(fresh)
        assert not work_once(accounts)
        run, = ws.list()['capsules'][0]['runs']
        assert run == active.name
        details = failure('worker_interrupted', ws.result, capsule, run).details
        assert details['failed_step'] is None
        assert failure('worker_interrupted', ws.export, capsule, run).details == details
        if request_id:
            assert failure('worker_interrupted', ws.run, capsule, request_id).details == details
            failure('request_conflict', queue.submit, capsule, request_id)
        assert queue.jobs() == {'jobs': []}
        record = stored(ws, capsule, run)
        assert record['status'] == 'failed' and record['steps'] == [] and 'result' not in record
        if stage == 'preparing':
            assert 'interrupted_step' not in record
        else:
            first = record['interrupted_step']
            assert first['id'] == 'grouped' and first['status'] == 'interrupted'
            assert first['operator']['operator_id'] == 'table.group' and 'outputs' not in first
            assert 'checkpoint_count' not in record
    assert not active.exists() and stray.read_bytes() == b'unknown'
    replay = ws.run(capsule, 'new')
    assert replay['status'] == 'succeeded' and replay['run_id'] != run
    assert plan.read_bytes() == original and not work_once(accounts)
    assert list(stray.parent.parent.iterdir()) == [stray.parent]


@pytest.mark.parametrize('key', [None, 'published'])
def test_completed_run_survives_exit_before_index_retirement(local, tmp_path, monkeypatch, key):
    accounts, _, queue, ws, capsule = local
    options = ['--request-id', key] if key else []
    with paused_cli(tmp_path, tmp_path / 'ready', 'published', 'run', '--capsule', capsule, *options):
        run, = ws.list()['capsules'][0]['runs']
        result = ws.result(capsule, run)
        assert result['status'] == 'succeeded'
        assert not work_once(accounts)
    monkeypatch.setattr(analysis.interpreter, 'execute', lambda *a, **k: pytest.fail('must not replay'))
    before = snapshot(ws.capsules)
    work_once(accounts)
    assert not work_once(accounts)
    assert snapshot(ws.capsules) == before
    assert ws.result(capsule, run) == result and queue.jobs() == {'jobs': []}
    if key:
        assert ws.run(capsule, key) == result
    assert not any((ws.base / 'cache').iterdir())


@pytest.mark.parametrize('key', [None, 'draft'])
@pytest.mark.parametrize('stage,prefix', [('progress-0-1', 0), ('progress-1-0', 0), ('progress-1-1', 1)])
def test_killed_before_checkpoint_publication(local, tmp_path, monkeypatch, record_property, key, stage, prefix):
    accounts, user, _, ws, capsule = local
    root_after_login = read_root_id(tmp_path)
    running = ws.base / 'running'
    directory = ws.capsules / capsule
    frozen = (directory / 'plan.json').read_bytes()
    signal = tmp_path / 'paused'
    options = ['--request-id', key] if key else []
    with paused_cli(tmp_path, signal, stage, 'run', '--capsule', capsule, *options):
        marker, = running.glob('*.json')
        owner = analysis._read(marker)
        run = owner['run_id']
        assert not work_once(accounts)
        draft = running / signal.with_suffix('.name').read_text(encoding='utf-8')
        data = draft.read_bytes()
        uncommitted = json.loads(data)
        assert uncommitted['outcome']['record']['run_id'] == run
        assert uncommitted['sha256'] == analysis._digest([owner['sha256'], uncommitted['running'],
                                                         uncommitted['outcome']])
        progress = ws._progress(run)
        previous = analysis._read(progress)['outcome']['record']['steps'] if progress.exists() else []
        assert len(previous) == prefix
        unrelated = [running / 'tmpunknown', running / ('.' + analysis._digest([run, '0' * 64]) + '.tmp')]
        for path in unrelated:
            path.write_bytes(b'untouched')
    with monkeypatch.context() as patch:
        patch.setattr(analysis.interpreter, 'execute', lambda *a, **k: pytest.fail('unexpected replay'))
        assert work_once(accounts) and not work_once(accounts)
        failure('worker_interrupted', ws.result, capsule, run)
        if key:
            failure('worker_interrupted', ws.run, capsule, key)
    record = stored(ws, capsule, run)
    assert record['steps'] == previous and record.get('checkpoint_count', 0) == prefix
    record_property('unpublished', json.dumps(dict(run=run, capsule=capsule, binding=owner['sha256'],
                    draft=draft.name, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                    prefix=prefix, record=analysis._digest(record), remaining=sorted(p.name for p in running.iterdir()))))
    assert set(running.iterdir()) == set(unrelated)
    assert all(path.read_bytes() == b'untouched' for path in unrelated)
    assert not any((ws.base / 'cache').iterdir())
    prior = directory / 'runs' / (run + '.json')
    before = prior.read_bytes()
    # The fixture opens ws before CLI login initializes the root identity.
    reopened = analysis.Workspace(accounts.data_root, user)
    assert root_after_login and read_root_id(tmp_path) == root_after_login
    assert reopened.base == ws.base and reopened._checkpoint_scope != ws._checkpoint_scope
    if prefix:
        assert record['checkpoint_scope'] == reopened._checkpoint_scope
        failure('resume_unavailable', ws.run, capsule, 'stale', run)
        resumed = reopened.run(capsule, 'resume', run)
        assert resumed['run_id'] != run and resumed['reused_steps'] == prefix
        step, = previous
        assert step['outputs'].keys() == {'groups', 'form'}
        assert step['port_sha256'] == {k: analysis._digest(v) for k, v in step['outputs'].items()}
        assert step['outputs_sha256'] == analysis._digest(step['outputs'])
        assert resumed['steps'][:prefix] == [dict(step, outputs={'groups': step['outputs']['groups']})]
        record_property('reopened_checkpoint', json.dumps(dict(parent=run, child=resumed['run_id'],
                        old_scope=ws._checkpoint_scope, scope=record['checkpoint_scope'],
                        reused=resumed['reused_steps'], checkpoint=record['checkpoint_sha256'],
                        result=resumed['result_sha256'])))
    else:
        failure('resume_unavailable', reopened.run, capsule, 'empty', run)
    assert prior.read_bytes() == before and (directory / 'plan.json').read_bytes() == frozen


def abandon(ws, capsule, monkeypatch, key=None):
    """Leave an admitted invocation at the point of a lost executor return."""
    def lost(capsule, run, graph, raw, operators, cache, **opts):
        cache.mkdir(parents=True, mode=0o700)
        (cache / 'temporary').write_bytes(b'private')
        raise OSError('lost process')

    directory = ws.base / 'running'
    before = set(directory.glob('*.json'))
    with monkeypatch.context() as patch:
        patch.setattr(ws, '_execute', lost)
        with pytest.raises(OSError, match='lost process'):
            ws.run(capsule, key)
    marker, = set(directory.glob('*.json')) - before
    binding = analysis._read(marker)
    run = binding['run_id']
    cache = ws.base / 'cache' / run
    assert (cache / binding['sha256'] / 'temporary').is_file()
    return marker, run, cache


@pytest.mark.parametrize('kind', ['directory', 'hardlink', 'empty'])
def test_only_discard_a_private_checkpoint_draft(local, monkeypatch, tmp_path, kind):
    accounts, _, _, ws, capsule = local
    marker, run, cache = abandon(ws, capsule, monkeypatch, 'lost')
    binding = analysis._read(marker)['sha256']
    draft = marker.parent / ('.' + analysis._digest([run, binding]) + '.tmp')
    external = tmp_path / 'keep'
    external.write_bytes(b'keep')
    if kind == 'empty':
        draft.touch()
    else:
        if kind == 'hardlink':
            draft.hardlink_to(external)
        else:
            draft.mkdir()
        assert not work_once(accounts)
        assert marker.exists() and draft.exists() and external.read_bytes() == b'keep'
        assert not (ws.capsules / capsule / 'runs' / (run + '.json')).exists()
        if kind == 'hardlink':
            draft.unlink()
        else:
            draft.rmdir()
    assert work_once(accounts) and not work_once(accounts)
    failure('worker_interrupted', ws.result, capsule, run)
    assert not marker.exists() and not draft.exists() and not cache.exists()
    assert external.read_bytes() == b'keep'


def test_missing_claim_cannot_authorize_replacement_or_cleanup(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    marker, run, cache = abandon(ws, capsule, monkeypatch, 'original')
    claim, = (ws.base / 'requests').glob('*/claim.json')
    original = claim.read_bytes()
    claim.unlink()
    before = snapshot(cache)
    monkeypatch.setattr(analysis.interpreter, 'execute', lambda *a, **k: pytest.fail('must not replay'))
    assert not work_once(accounts)
    failure('integrity_error', ws.run, capsule, 'original')
    failure('integrity_error', queue.submit, capsule, 'original')
    assert marker.exists() and snapshot(cache) == before and not any(ws.capsules.glob('*/runs/*.json'))
    claim.write_bytes(original)
    assert work_once(accounts)
    assert not marker.exists() and not cache.exists()
    failure('worker_interrupted', ws.result, capsule, run)


@pytest.mark.parametrize('key', [None, 'alice_request'])
def test_damaged_marker_cannot_hide_healthy_sync_or_queued_work(local, monkeypatch, key):
    accounts, _, queue, ws, capsule = local
    first, first_run, private = abandon(ws, capsule, monkeypatch, key)
    second, second_run, other = abandon(ws, capsule, monkeypatch)
    before = snapshot(private)
    original = first.read_bytes()
    assert not any(value in original for value in (b'alice', b'group,value', b'operator.py', b'private'))
    first.write_bytes(second.read_bytes())
    last = queue.submit(capsule, 'queued')['run_id']
    assert work_once(accounts) and work_once(accounts) and not work_once(accounts)
    assert queue.status(last)['state'] == 'succeeded'
    assert first.is_file() and not second.exists() and not other.exists()
    assert snapshot(private) == before and first_run not in ws.list()['capsules'][0]['runs']
    failure('worker_interrupted', ws.result, capsule, second_run)
    first.write_bytes(b'{}')
    assert not work_once(accounts) and snapshot(private) == before
    first.write_bytes(original)
    assert work_once(accounts) and not work_once(accounts)
    failure('worker_interrupted', ws.result, capsule, first_run)
    assert not private.exists() and not first.exists()


@pytest.mark.parametrize('key', [None, 'retry'])
def test_unowned_files_and_replaced_plan_are_not_repaired_or_deleted(local, monkeypatch, key):
    accounts, _, _, ws, capsule = local
    marker, run, cache = abandon(ws, capsule, monkeypatch, key)
    plan = ws.capsules / capsule / 'plan.json'
    original = plan.read_bytes()
    plan.write_bytes(b'{}')
    unknown = cache / 'foreign'
    unknown.write_bytes(b'keep')
    monkeypatch.setattr(analysis.interpreter, 'execute', lambda *a, **k: pytest.fail('must not replay'))
    assert work_once(accounts)
    assert not marker.exists() and list(cache.iterdir()) == [unknown] and unknown.read_bytes() == b'keep'
    assert plan.read_bytes() == b'{}' and not work_once(accounts)
    failure('invalid_plan', ws.result, capsule, run)
    plan.write_bytes(original)
    failure('worker_interrupted', ws.result, capsule, run)


def directory_link(source, target):
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(target), str(source))
    else:
        source.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize('replaced', ['running', 'cache', 'run', 'environment', 'requests', 'runs'])
def test_recovery_rejects_linked_directories_and_keeps_private_state(local, monkeypatch, tmp_path, replaced):
    accounts, _, _, ws, capsule = local
    marker, run, cache = abandon(ws, capsule, monkeypatch, 'retry')
    runs = ws.capsules / capsule / 'runs'
    runs.mkdir()
    selected = {'cache': cache.parent, 'run': cache, 'environment': cache / analysis._read(marker)['sha256'],
                'running': marker.parent, 'requests': ws.base / 'requests', 'runs': runs}[replaced]
    outside = tmp_path / 'foreign'
    selected.rename(outside)
    before = snapshot(outside)
    directory_link(selected, outside)
    try:
        assert not work_once(accounts)
        failure('integrity_error', ws.run, capsule, 'retry')
        assert snapshot(outside) == before and marker.is_file()
    finally:
        if os.name == 'nt':
            selected.rmdir()
        else:
            selected.unlink()
        outside.rename(selected)
    assert work_once(accounts) and not work_once(accounts)
    assert not cache.exists() and not marker.exists()
    failure('worker_interrupted', ws.result, capsule, run)


def test_retry_and_worker_race_report_one_interruption(local, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    accounts, _, _, ws, capsule = local
    marker, run, cache = abandon(ws, capsule, monkeypatch, 'sale')
    monkeypatch.setattr(analysis.interpreter, 'execute', lambda *a, **k: pytest.fail('must not replay'))
    signal = Barrier(6, timeout=10)

    def compete(number):
        signal.wait()
        if number % 2:
            return work_once(accounts)
        with pytest.raises(analysis.AnalysisError) as caught:
            ws.run(capsule, 'sale')
        error = caught.value
        assert error.code in ('worker_interrupted', 'request_in_progress')
        if error.code == 'worker_interrupted':
            assert error.details['run_id'] == run

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(compete, range(6)))
    assert outcomes.count(True) <= 1
    assert not marker.exists() and not cache.exists() and not work_once(accounts)
    assert ws.list()['capsules'][0]['runs'] == [run]
    assert failure('worker_interrupted', ws.run, capsule, 'sale').details['run_id'] == run


def test_account_recreation_and_disabled_accounts_do_not_cross_workspaces(local, monkeypatch):
    accounts, _, _, ws, capsule = local
    marker, run, cache = abandon(ws, capsule, monkeypatch)
    accounts.delete('alice')
    other = LocalQueue(accounts, accounts.create('alice')['account'])
    assert build(other.workspace) == capsule
    current, new_run, current_cache = abandon(other.workspace, capsule, monkeypatch)
    accounts.disable('alice')
    assert work_once(accounts) and not work_once(accounts)
    assert not current.exists() and not current_cache.exists()
    assert marker.exists() and cache.exists()
    assert other.workspace.list()['capsules'][0]['runs'] == [new_run]
    failure('not_found', other.workspace.result, capsule, run)
    failure('worker_interrupted', other.workspace.result, capsule, new_run)

"""Recovery after a synchronous process dies, per docs/protocol/capsule-run.md."""

from contextlib import contextmanager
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
from test_analysis_queue import build, failure, snapshot, stored


# Stall only *after* real assembly, a successful operator, or result publication.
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

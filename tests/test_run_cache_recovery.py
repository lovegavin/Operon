"""Run-owned scratch space and terminal outcomes under docs/protocol/capsule-run.md."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.analysis_queue import work_once
from operonsi.assets import blob_store
from test_analysis_delegation import pair
from test_analysis_queue import build, failure, local, snapshot, stored
from test_analysis_sync_recovery import directory_link
from test_table_regions import _REGIONS


def test_unavailable_cache_parent_records_preparation_failure_and_allows_next_job(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    plan = ws.capsules / capsule / 'plan.json'
    before = plan.read_bytes()
    cache = ws.base / 'cache'
    cache.write_bytes(b'keep')
    job = queue.submit(capsule, 'first')
    run = job['run_id']
    with monkeypatch.context() as patch:
        patch.setattr(analysis.interpreter, '_run', lambda *args: pytest.fail('operator must not start'))
        assert work_once(accounts)
        assert not work_once(accounts)
        assert queue.status(run) == queue.submit(capsule, 'first') == {**job, 'state': 'failed'}
        assert stored(ws, capsule, run)['steps'] == []
        for read in (ws.result, ws.export):
            error = failure('environment_failed', read, capsule, run)
            assert error.details['run_id'] == run and str(cache) not in str(error)
    assert cache.read_bytes() == b'keep'
    cache.unlink()
    next_run = queue.submit(capsule, 'second')['run_id']
    assert next_run != run and work_once(accounts)
    assert queue.status(next_run)['state'] == 'succeeded'
    assert plan.read_bytes() == before and not any(cache.iterdir())


@pytest.mark.parametrize('stopped', [False, True])
def test_queued_cleanup_leaves_unrelated_files_intact(local, monkeypatch, stopped):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, 'original')['run_id']
    cache = ws.base / 'cache' / run
    sibling = cache / 'unrelated'
    original = analysis.interpreter._run

    def interrupt(*args):
        result = original(*args)
        if not sibling.exists():
            sibling.write_bytes(b'keep')
            if stopped:
                raise SystemExit('worker exit')
        return result

    with monkeypatch.context() as patch:
        patch.setattr(analysis.interpreter, '_run', interrupt)
        if stopped:
            with pytest.raises(SystemExit):
                work_once(accounts)
            patch.setattr(analysis.interpreter, '_run', lambda *args: pytest.fail('must not replay'))
        assert work_once(accounts)
    assert not work_once(accounts)
    assert list(cache.iterdir()) == [sibling] and sibling.read_bytes() == b'keep'
    assert queue.status(run)['state'] == ('failed' if stopped else 'succeeded')
    assert queue.submit(capsule, 'original') == queue.status(run)
    if stopped:
        failure('worker_interrupted', ws.export, capsule, run)


@pytest.mark.parametrize('stopped', [False, True])
def test_local_handoff_only_removes_verified_run_environment(pair, monkeypatch, stopped):
    outbox, inbox, (request, plan) = pair
    capsule, run = request['capsule_id'], request['run_id']
    cache = inbox.directory / 'cache' / run
    sibling = cache / 'unrelated'
    original = analysis.interpreter._run

    def interrupt(*args):
        result = original(*args)
        if not sibling.exists():
            sibling.write_bytes(b'keep')
            if stopped:
                raise SystemExit('worker exit')
        return result

    inbox.submit(request, plan)
    monkeypatch.setattr(analysis.interpreter, '_run', interrupt)
    if stopped:
        with pytest.raises(SystemExit):
            inbox.execute(request)
        monkeypatch.setattr(analysis.interpreter, '_run', lambda *args: pytest.fail('must not replay'))
    status = inbox.execute(request)
    assert status == inbox.submit(request, plan)
    assert status['state'] == ('failed' if stopped else 'succeeded')
    assert list(cache.iterdir()) == [sibling] and sibling.read_bytes() == b'keep'
    reply = inbox.fetch(request)
    if stopped:
        failure('worker_interrupted', outbox.collect, run, inbox.target, reply)
        failure('worker_interrupted', outbox.workspace.export, capsule, run)
    else:
        assert outbox.collect(run, inbox.target, reply)['run_id'] == run


def test_handoff_preparation_error_survives_cleanup(pair, monkeypatch):
    outbox, inbox, (request, plan) = pair
    capsule, run = request['capsule_id'], request['run_id']
    inbox.submit(request, plan)
    cache = inbox.directory / 'cache'
    cache.write_bytes(b'keep')
    monkeypatch.setattr(analysis.interpreter, '_run', lambda *args: pytest.fail('must not run'))
    assert inbox.execute(request)['state'] == 'failed'
    assert cache.read_bytes() == b'keep'
    reply = inbox.fetch(request)
    assert reply['envelope']['record']['steps'] == []
    assert str(cache) not in reply['envelope']['record']['error']['message']
    failure('environment_failed', outbox.collect, run, inbox.target, reply)
    failure('environment_failed', outbox.workspace.export, capsule, run)


def _hard_exit(accounts, capsule, *, mode='queued', stage='_run'):
    script = """
import os, sys
from operonsi.accounts import Accounts
from operonsi.analysis_queue import LocalQueue, work_once
from operonsi.capsules import interpreter

accounts = Accounts(*sys.argv[1:3])
stage = sys.argv[5]
original = getattr(interpreter, stage)
def crash(*args):
    result = original(*args)
    if stage == '_run' or args[1]['environment']:
        os._exit(42)
    return result
setattr(interpreter, stage, crash)
if sys.argv[3] == 'queued':
    work_once(accounts)
else:
    user = accounts._load_accounts()['accounts']['alice']
    LocalQueue(accounts, user).workspace.run(sys.argv[4], 'original')
"""
    proc = subprocess.run([sys.executable, '-B', '-c', script, str(accounts.data_root), str(accounts.secrets_root),
                           mode, capsule, stage], cwd=Path(__file__).resolve().parents[1],
                          env={k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")},
                          capture_output=True, timeout=30)
    assert proc.returncode == 42, proc.stderr


@pytest.mark.parametrize('mode', ['named', 'queued'])
def test_abrupt_exit_after_mounting_read_only_file(local, mode, monkeypatch, record_property):
    accounts, _, queue, ws, _ = local
    capsule = build(ws, name='table.m49_region')
    blob_store.add_asset(ws.data, str(_REGIONS))
    installed = snapshot(ws.data / 'assets')
    frozen = snapshot(ws.capsules / capsule)
    if mode == 'queued':
        run = queue.submit(capsule, 'original')['run_id']
    _hard_exit(accounts, capsule, mode=mode, stage='_prepare')
    cache, = (ws.base / 'cache').iterdir()
    if mode == 'named':
        run = cache.name
    mounted, = cache.rglob('m49-regions.csv')
    assert mounted.read_bytes() == _REGIONS.read_bytes() and not mounted.stat().st_mode & stat.S_IWRITE
    assert not mounted.samefile(_REGIONS) and cache.name == run
    sibling = cache / 'unrelated'
    sibling.write_bytes(b'keep')
    reopened = Accounts(accounts.data_root, accounts.secrets_root)
    with monkeypatch.context() as patch:
        patch.setattr(analysis.interpreter, 'execute', lambda *a, **kw: pytest.fail('no replay'))
        patch.setattr(analysis, '_catalog', lambda: pytest.fail('must use frozen copy'))
        assert work_once(reopened) and not work_once(reopened)
        assert list(cache.iterdir()) == [sibling] and sibling.read_bytes() == b'keep'
        if mode == 'named':
            assert failure('worker_interrupted', ws.run, capsule, 'original').details['run_id'] == run
        else:
            assert queue.submit(capsule, 'original') == {'capsule_id': capsule, 'run_id': run, 'state': 'failed'}
        for read in (ws.result, ws.export):
            assert failure('worker_interrupted', read, capsule, run).details['run_id'] == run
        assert stored(ws, capsule, run)['steps'] == []
    new_id = queue.submit(capsule, 'new')['run_id']
    assert new_id != run and work_once(accounts) and not work_once(accounts)
    assert [r['group'] for r in ws.result(capsule, new_id)['steps'][0]['outputs']['groups']] == ['Africa', 'Asia']
    assert snapshot(ws.data / 'assets') == installed
    assert all(snapshot(ws.capsules / capsule)[k] == item for k, item in frozen.items())
    record_property('cache_recovery', json.dumps(dict(mode=mode, old=run, new=new_id,
                                                     mount_bytes=len(_REGIONS.read_bytes()))))


def test_lost_execution_marker_cannot_requeue_or_cancel_a_started_run(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, 'started')['run_id']
    _hard_exit(accounts, capsule)
    action, = (ws.base / 'requests').glob('*/action.json')
    content = action.read_bytes()
    action.unlink()
    cache = ws.base / 'cache' / run
    assert any(cache.iterdir())
    before = snapshot(ws.base)
    monkeypatch.setattr(analysis.interpreter, '_run', lambda *args: pytest.fail('no replay'))
    failure('integrity_error', queue.status, run)
    failure('integrity_error', queue.submit, capsule, 'started')
    failure('integrity_error', queue.cancel, run)
    assert queue.jobs() == {'jobs': [], 'unavailable_count': 1}
    assert not work_once(accounts)
    assert snapshot(ws.base) == before
    action.write_bytes(content)
    assert work_once(accounts)
    assert queue.status(run)['state'] == 'failed'
    failure('worker_interrupted', ws.export, capsule, run)
    assert not cache.exists()


@pytest.mark.parametrize('location', ['cache', 'run', 'environment'])
def test_replaced_directory_disables_queue_cleanup_until_restored(local, tmp_path, monkeypatch, location):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, 'stopped')['run_id']
    _hard_exit(accounts, capsule)
    cache = ws.base / 'cache' / run
    private, = cache.iterdir()
    item = {'cache': cache.parent, 'run': cache, 'environment': private}[location]
    elsewhere = tmp_path / 'moved'
    (private / 'scratch').write_bytes(b'keep')
    item.rename(elsewhere)
    before = snapshot(elsewhere)
    directory_link(item, elsewhere)
    monkeypatch.setattr(analysis.interpreter, '_run', lambda *args: pytest.fail('no replay'))
    try:
        assert not work_once(accounts) and snapshot(elsewhere) == before
        assert not (ws.capsules / capsule / 'runs').exists()
    finally:
        if item.exists():
            if os.name == 'nt':
                item.rmdir()
            else:
                item.unlink()
            elsewhere.rename(item)
    assert work_once(accounts) and not cache.exists()
    assert failure('worker_interrupted', ws.result, capsule, run).details['run_id'] == run


@pytest.mark.parametrize('completed', [False, True])
def test_handoff_lost_claim_cannot_reset_existing_work(pair, monkeypatch, completed):
    outbox, inbox, (request, plan) = pair
    run = request['run_id']
    original = analysis.interpreter._run

    def stop(*args):
        original(*args)
        raise SystemExit('worker exit')

    inbox.submit(request, plan)
    if completed:
        assert inbox.execute(request)['state'] == 'succeeded'
    else:
        monkeypatch.setattr(analysis.interpreter, '_run', stop)
        with pytest.raises(SystemExit):
            inbox.execute(request)
    claim = inbox.directory / 'jobs' / run / 'claim.json'
    content = claim.read_bytes()
    claim.unlink()
    before = snapshot(inbox.directory)
    monkeypatch.setattr(analysis.interpreter, '_run', lambda *args: pytest.fail('no replay'))
    for action in (inbox.status, inbox.execute, inbox.cancel, inbox.fetch):
        failure('integrity_error', action, request)
    failure('integrity_error', inbox.submit, request, plan)
    failure('integrity_error', inbox.usage)
    assert snapshot(inbox.directory) == before
    claim.write_bytes(content)
    assert inbox.status(request)['state'] == ('succeeded' if completed else 'failed')
    reply = inbox.fetch(request)
    if completed:
        assert outbox.collect(run, inbox.target, reply)['run_id'] == run
    else:
        failure('worker_interrupted', outbox.collect, run, inbox.target, reply)
    assert not any((inbox.directory / 'cache').iterdir())


def test_interrupted_cleanup_never_rewrites_a_shared_readonly_file(local, tmp_path, monkeypatch):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, 'shared')['run_id']
    _hard_exit(accounts, capsule)
    cache = ws.base / 'cache' / run
    private, = cache.iterdir()
    source = tmp_path / 'other-file'
    source.write_bytes(b'preserve')
    os.link(source, private / 'copy')
    source.chmod(0o400)
    before = source.stat().st_mode
    monkeypatch.setattr(analysis.interpreter, '_run', lambda *args: pytest.fail('no replay'))
    try:
        recovered = work_once(accounts)
        assert source.stat().st_mode == before and source.read_bytes() == b'preserve'
        if not recovered:
            # Windows can refuse to unlink this shared read-only file.
            assert os.name == 'nt' and (private / 'copy').samefile(source)
            assert queue.submit(capsule, 'shared')['state'] == 'started'
            assert not (ws.capsules / capsule / 'runs').exists()
    finally:
        source.chmod(0o600)
    if not recovered:
        assert work_once(accounts)
    assert not work_once(accounts) and not cache.exists()
    assert queue.submit(capsule, 'shared') == {'capsule_id': capsule, 'run_id': run, 'state': 'failed'}
    assert failure('worker_interrupted', ws.export, capsule, run).details['run_id'] == run
    assert source.read_bytes() == b'preserve'

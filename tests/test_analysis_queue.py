"""Exercise local queue durability and docs/protocol/capsule-run.md on real plans."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from threading import Barrier, Event
import time

import pytest

from operonsi import analysis, analysis_queue
from operonsi.accounts import Accounts
from operonsi.analysis import AnalysisError, Workspace
from operonsi.analysis_queue import LocalQueue, work_once
from operonsi.capsules import interpreter
from runtime_assets import install as install_runtime


def build(ws, *, csv=None, name=None):
    example = analysis.discover(operator_id=name)['example']
    revision = ws.save(json.dumps(example['graph']))['revision']
    inputs = example['inputs'] if csv is None else {'csv': csv}
    return ws.build(revision, json.dumps(inputs))['capsule_id']


@pytest.fixture
def local(tmp_path):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    user = accounts.create('alice')['account']
    install_runtime(accounts.data_root)
    queue = LocalQueue(accounts, user)
    return accounts, user, queue, queue.workspace, build(queue.workspace)


def failure(code, method, *args):
    with pytest.raises(AnalysisError) as exc:
        method(*args)
    assert exc.value.code == code
    return exc.value


def stored(ws, capsule, run):
    return analysis._read(ws.capsules / capsule / 'runs' / (run + '.json'))['record']


def snapshot(path):
    return {p.relative_to(path): (p.stat().st_mtime_ns, p.read_bytes()) for p in path.rglob('*') if p.is_file()}


def test_retry_reopen_remove_library_and_export_without_any_remote_grant(local, monkeypatch):
    accounts, user, queue, ws, capsule = local
    path = ws.capsules / capsule / 'plan.json'
    before = path.read_bytes()
    assert queue.jobs() == {'jobs': []}
    expected = ws.run(capsule, 'synchronous')
    failure('request_conflict', queue.submit, capsule, 'synchronous')
    for key in (None, '', 'a/b', 'a' * 65, '_bad', True, 7, 'a\n'):
        failure('invalid_argument', queue.submit, capsule, key)
    failure('not_found', queue.submit, 'cap_' + '0' * 64, 'new_request')
    current = queue.submit(capsule, 'new_request')
    run = current['run_id']
    assert current == {'capsule_id': capsule, 'run_id': run, 'state': 'queued'}
    assert current == queue.submit(capsule, 'new_request') == queue.status(run)
    assert queue.jobs() == {'jobs': [current]}
    failure('request_conflict', queue.submit, 'cap_' + '0' * 64, 'new_request')
    failure('request_conflict', ws.run, capsule, 'new_request')
    failure('request_conflict', ws.run, 'cap_' + '0' * 64, 'new_request')
    failure('not_found', ws.result, capsule, run)
    for method in (queue.status, queue.cancel):
        failure('invalid_argument', method, '../not-a-run')
        failure('not_found', method, expected['run_id'])
    ticket, = (ws.base / 'requests').glob('*/queue.json')
    for private in ('new_request', 'alice', accounts.peer_generation('alice'), 'csv'):
        assert private not in ticket.read_text(encoding='utf-8')
    monkeypatch.setattr(analysis, 'TABLES', accounts.data_root / 'uninstalled')
    assert not analysis.discover()['operators']
    reopened = Accounts(accounts.data_root, accounts.secrets_root)
    queue = LocalQueue(reopened, user)
    assert work_once(reopened) is True
    finished = {**current, 'state': 'succeeded'}
    assert queue.status(run) == queue.submit(capsule, 'new_request') == queue.cancel(run) == finished
    before_read = snapshot(accounts.data_root)
    assert queue.jobs() == {'jobs': [finished]}
    assert queue.status(run) == finished
    assert snapshot(accounts.data_root) == before_read
    assert work_once(accounts) is False
    assert ws.result(capsule, run) == {**expected, 'run_id': run}
    assert ws.export(capsule, run)['files'] == ws.export(capsule, expected['run_id'])['files']
    assert path.read_bytes() == before
    assert not list((ws.base / 'cache').iterdir())


def test_missing_assets_and_step_failures_do_not_block_the_next_run(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    missing = build(ws, name='table.m49_region')
    invalid = build(ws, csv='group,value\nA,not-a-number\n')
    cases = [(missing, 'environment_failed', 0), (invalid, 'step_failed', 1), (capsule, None, 3)]
    runs = [queue.submit(cap, f'id{number}')['run_id'] for number, (cap, _, _) in enumerate(cases)]
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('must not read the library'))
    for index, ((cap, code, count), run) in enumerate(zip(cases, runs)):
        assert queue.status(run)['state'] == 'queued'
        assert work_once(accounts) is True
        assert len(stored(ws, cap, run)['steps']) == count
        if code:
            assert queue.status(run)['state'] == 'failed'
            assert failure(code, ws.result, cap, run).details['run_id'] == run
            assert 'result' not in stored(ws, cap, run)
        else:
            assert queue.status(run)['state'] == 'succeeded'
        assert queue.submit(cap, f'id{index}') == queue.status(run)
        assert not list((ws.base / 'cache').iterdir())
    assert not work_once(accounts)


def test_root_lease_account_rotation_and_same_request_ids_are_independent(local, monkeypatch):
    accounts, _, alice, ws, capsule = local
    bob = LocalQueue(accounts, accounts.create('bob')['account'])
    assert build(bob.workspace) == capsule
    runs = {queue: [queue.submit(capsule, f'r{i}')['run_id'] for i in range(2)] for queue in (alice, bob)}
    for method in (bob.status, bob.cancel):
        failure('not_found', method, runs[alice][0])
    assert len(set(runs[alice] + runs[bob])) == 4
    original = interpreter.execute
    started, release = Event(), Event()

    def block(*args, **kwargs):
        started.set()
        assert release.wait(15)
        return original(*args, **kwargs)

    monkeypatch.setattr(interpreter, 'execute', block)
    with ThreadPoolExecutor(max_workers=2) as pool:
        working = pool.submit(work_once, accounts)
        try:
            assert started.wait(15)
            assert pool.submit(work_once, accounts).result(timeout=5) is False
            first, second = sorted((alice, bob), key=lambda q: q.status(runs[q][0])['state'], reverse=True)
            assert first.status(runs[first][0])['state'] == 'started'
            assert second.status(runs[second][0])['state'] == 'queued'
            assert first.submit(capsule, 'r0')['state'] == 'started'
            failure('request_conflict', first.workspace.run, capsule, 'r0')
        finally:
            release.set()
        assert working.result(timeout=15) is True
    for queue, index in ((second, 0), (first, 1), (second, 1)):
        assert queue.status(runs[queue][index])['state'] == 'queued'
        assert work_once(Accounts(accounts.data_root, accounts.secrets_root))
        assert queue.status(runs[queue][index])['state'] == 'succeeded'
    assert not work_once(accounts)
    assert [row['run_id'] for row in alice.jobs()['jobs']] == runs[alice]
    assert [row['run_id'] for row in bob.jobs()['jobs']] == runs[bob]


def test_competing_worker_processes_reopen_two_accounts_without_repeating_a_request(local, tmp_path):
    accounts, user, alice, _, capsule = local
    bob_user = accounts.create('bob')['account']
    bob = LocalQueue(accounts, bob_user)
    assert build(bob.workspace) == capsule
    jobs = {owner: [queue.submit(capsule, key)['run_id'] for key in ('first', 'second', 'third')]
            for owner, queue in (('alice', alice), ('bob', bob))}
    assert len(set(jobs['alice'] + jobs['bob'])) == 6
    failure('not_found', bob.cancel, jobs['alice'][1])
    assert alice.cancel(jobs['alice'][1])['state'] == 'cancelled'
    plans = [(q.workspace.capsules / capsule / 'plan.json') for q in (alice, bob)]
    before = [p.read_bytes() for p in plans]
    script = """
import sys, time
from pathlib import Path
from operonsi.accounts import Accounts
from operonsi.analysis_queue import work_once
accounts = Accounts(*sys.argv[1:3])
start = Path(sys.argv[3])
start.with_suffix(sys.argv[4]).touch()
deadline = time.monotonic() + 20
while not start.exists():
    if time.monotonic() >= deadline:
        raise TimeoutError('No start signal')
    time.sleep(.02)
deadline = time.monotonic() + 60
pending = [Path(p) for p in sys.argv[5:]]
count = 0
while any(any(path.iterdir()) for path in pending):
    if time.monotonic() >= deadline:
        raise TimeoutError('Queue did not drain')
    if work_once(accounts):
        count += 1
    else:
        time.sleep(.01)
print(count)
"""
    signal = tmp_path / 'dispatch'
    workers = []
    try:
        for i in range(3):
            workers.append(subprocess.Popen(
                [sys.executable, '-B', '-c', script, str(accounts.data_root), str(accounts.secrets_root),
                 str(signal), f'.{i}', str(alice.base / 'pending'), str(bob.base / 'pending')],
                cwd=Path(__file__).resolve().parents[1],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        deadline = time.monotonic() + 20
        while not all(signal.with_suffix(f'.{i}').exists() for i in range(3)):
            assert time.monotonic() < deadline and all(p.poll() is None for p in workers)
            time.sleep(.02)
        signal.touch()
        counts = []
        for worker in workers:
            output, errors = worker.communicate(timeout=75)
            assert worker.returncode == 0, errors
            counts.append(int(output))
    finally:
        for worker in workers:
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=10)
    fresh = Accounts(accounts.data_root, accounts.secrets_root)
    assert sum(counts) == 5 and not work_once(fresh)
    expected = None
    for owner, account in (('alice', user), ('bob', bob_user)):
        reopened = LocalQueue(fresh, account)
        workspace = reopened.workspace
        assert {job['run_id'] for job in reopened.jobs()['jobs']} == set(jobs[owner])
        assert set(workspace.list()['capsules'][0]['runs']) == set(jobs[owner])
        for run, key in zip(jobs[owner], ('first', 'second', 'third')):
            row = reopened.submit(capsule, key)
            assert row['run_id'] == run
            if run == jobs['alice'][1]:
                assert row['state'] == 'cancelled'
                failure('cancelled', workspace.result, capsule, run)
                continue
            assert row['state'] == 'succeeded'
            assert workspace.result(capsule, run) == stored(workspace, capsule, run)
            bundle = workspace.export(capsule, run)
            files = bundle['files']
            assert bundle['groups_source'] == 'grouped.groups'
            assert set(files) == {'chart.svg', 'report.txt'}
            if expected is None:
                expected = files
            assert files == expected
        assert not list((workspace.base / 'cache').iterdir())
    assert not work_once(accounts) and [p.read_bytes() for p in plans] == before


def test_concurrent_submit_and_shared_namespace(local):
    accounts, _, queue, ws, capsule = local
    barrier = Barrier(8, timeout=10)

    def submit(i):
        barrier.wait()
        try:
            result = (queue.submit if i % 2 else ws.run)(capsule, 'shared')
        except AnalysisError as exc:
            assert exc.code in ('request_in_progress', 'request_conflict')
            return None
        return result['run_id']

    with ThreadPoolExecutor(max_workers=8) as pool:
        accepted = set(pool.map(submit, range(8))) - {None}
    assert len(accepted) == 1
    if queue.jobs()['jobs']:
        assert work_once(accounts)
        failure('request_conflict', ws.run, capsule, 'shared')
    else:
        failure('request_conflict', queue.submit, capsule, 'shared')
    assert not work_once(accounts)
    assert set(ws.list()['capsules'][0]['runs']) == accepted


def test_cancel_before_pickup_and_while_running_preserves_actual_prefix(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, 'cancel_before')['run_id']
    assert queue.cancel(run)['state'] == 'cancelled'
    assert queue.cancel(run) == queue.submit(capsule, 'cancel_before')
    assert not work_once(accounts)
    failure('cancelled', ws.result, capsule, run)
    assert stored(ws, capsule, run)['steps'] == []
    second = queue.submit(capsule, 'during')['run_id']
    original = interpreter._run
    calls = []

    def cancel(*args):
        result = original(*args)
        calls.append(result)
        assert queue.status(second)['state'] == 'started'
        assert queue.cancel(second)['state'] == 'cancel_requested'
        assert queue.cancel(second) == queue.status(second)
        return result

    monkeypatch.setattr(interpreter, '_run', cancel)
    assert work_once(accounts)
    assert len(calls) == 1
    assert queue.status(second)['state'] == 'cancelled'
    failure('cancelled', ws.result, capsule, second)
    step, = stored(ws, capsule, second)['steps']
    assert step['status'] == 'succeeded' and step['outputs'] == calls[0]
    assert not list((ws.base / 'cache').iterdir())
    assert not work_once(accounts)


@pytest.mark.parametrize('change', ['disable', 'reset', 'recreate'])
def test_local_account_changes_before_dispatch(local, change, monkeypatch):
    accounts, user, queue, ws, capsule = local
    run = queue.submit(capsule, 'stop')['run_id']
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **k: pytest.fail('account changed'))
    if change == 'recreate':
        accounts.delete('alice')
        fresh = LocalQueue(accounts, accounts.create('alice')['account'])
        assert fresh.jobs() == {'jobs': []}
        failure('not_found', fresh.status, run)
        failure('not_found', fresh.cancel, run)
        failure('permission_denied', queue.jobs)
        failure('permission_denied', queue.submit, capsule, 'again')
        assert not work_once(accounts)
        assert not (ws.capsules / capsule / 'runs').exists()
        return
    getattr(accounts, change)('alice')
    if change == 'disable':
        failure('permission_denied', queue.cancel, run)
        accounts.enable('alice')
    assert work_once(accounts)
    assert queue.status(run)['state'] == 'cancelled'
    assert queue.submit(capsule, 'stop')['run_id'] == run
    failure('cancelled', ws.result, capsule, run)
    assert not work_once(accounts)


@pytest.mark.parametrize("storage_limit", [0, 64 * 1024 * 1024])
def test_recheck_account_between_real_steps(local, monkeypatch, storage_limit):
    accounts, _, queue, ws, capsule = local
    document = accounts._load_accounts()
    document['accounts']['alice']['storage_bytes'] = storage_limit
    accounts._save_accounts(document)
    directory = Accounts.workspace_directory(ws.data, 'alice', created_at=ws.created_at)
    run = queue.submit(capsule, 'before_reset')['run_id']
    original = interpreter._run

    def disable(*args):
        result = original(*args)
        accounts.disable('alice')
        return result

    monkeypatch.setattr(interpreter, '_run', disable)
    assert work_once(accounts)
    receipt = json.loads((directory / 'receipts' / (run + '.json')).read_bytes())
    assert receipt['state'] == 'cancelled' and receipt['completed'] == 1
    accounts.enable('alice')
    assert queue.status(run)['state'] == 'cancelled'
    assert len(stored(ws, capsule, run)['steps']) == 1
    assert not work_once(accounts)


def test_reverify_plan_before_assembly_and_never_retry_a_changed_plan(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    file = ws.capsules / capsule / 'plan.json'
    plan = file.read_bytes()
    file.write_bytes(b'{}')
    failure('invalid_plan', queue.submit, capsule, 'bad')
    assert queue.jobs() == {'jobs': []} and not work_once(accounts)
    file.write_bytes(plan)
    run = queue.submit(capsule, 'bad')['run_id']
    file.write_bytes(b'{}')
    monkeypatch.setattr(interpreter, '_prepare', lambda *a: pytest.fail('bad plan'))
    assert work_once(accounts)
    assert queue.status(run)['state'] == 'failed'
    file.write_bytes(plan)
    failure('invalid_plan', ws.result, capsule, run)
    assert stored(ws, capsule, run)['steps'] == []
    assert not work_once(accounts)


def test_bad_tickets_claims_results_and_other_accounts_are_isolated(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    bad, claimed, good = [queue.submit(capsule, key)['run_id'] for key in ('bad', 'claimed', 'good')]
    other = LocalQueue(accounts, accounts.create('other')['account'])
    other_run = other.submit(build(other.workspace), 'bad')['run_id']
    jobs = ws.base / 'requests'
    path = jobs / analysis._digest([ws.base.name, 'bad']) / 'queue.json'
    bad_action = jobs / analysis._digest([ws.base.name, 'claimed']) / 'action.json'
    path.write_bytes(b'{}')
    bad_action.write_bytes(b'{}')
    failure('integrity_error', queue.submit, capsule, 'bad')
    failure('integrity_error', queue.status, bad)
    failure('integrity_error', queue.cancel, claimed)
    assert queue.jobs() == {'jobs': [queue.status(good)], 'unavailable_count': 2}
    assert work_once(accounts) and work_once(accounts)
    assert other.status(other_run)['state'] == queue.status(good)['state'] == 'succeeded'
    assert not work_once(accounts)
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **k: pytest.fail('replay'))
    result = ws.capsules / capsule / 'runs' / (good + '.json')
    result.write_bytes(b'{}')
    failure('integrity_error', queue.submit, capsule, 'good')
    failure('integrity_error', queue.status, good)
    assert not work_once(accounts)
    assert result.read_bytes() == b'{}'
    assert queue.jobs() == {'jobs': [], 'unavailable_count': 3}


def test_killed_worker_is_recovered_once_without_replaying_or_mutating_reads(local, monkeypatch):
    accounts, user, queue, ws, capsule = local
    run = queue.submit(capsule, 'kill')['run_id']
    script = """
from pathlib import Path
import sys
import time
from operonsi.accounts import Accounts
from operonsi.analysis_queue import work_once
from operonsi.capsules import interpreter
accounts = Accounts(*sys.argv[1:])
original = interpreter._run
def pause(*args):
    result = original(*args)
    (accounts.data_root / 'step-done').touch()
    time.sleep(120)
    return result
interpreter._run = pause
work_once(accounts)
"""
    with subprocess.Popen([sys.executable, '-B', '-c', script, str(accounts.data_root), str(accounts.secrets_root)],
                          cwd=Path(__file__).resolve().parents[1]) as worker:
        try:
            deadline = time.monotonic() + 30
            while not (accounts.data_root / 'step-done').exists():
                assert worker.poll() is None and time.monotonic() < deadline
                time.sleep(.05)
            assert queue.status(run)['state'] == 'started'
            assert (ws.base / 'cache' / run).is_dir()
            assert not work_once(accounts)
        finally:
            if worker.poll() is None:
                worker.kill()
            worker.wait(timeout=15)
    reopened = Accounts(accounts.data_root, accounts.secrets_root)
    queue = LocalQueue(reopened, user)
    before = snapshot(accounts.data_root)
    row = {'capsule_id': capsule, 'run_id': run, 'state': 'started'}
    assert queue.jobs() == {'jobs': [row]}
    assert queue.status(run) == {**row, 'progress': dict(completed=0, total=3, current=1,
                                                         operator={'library_id': 'tables', 'library_version': '1.4.2', 'operator_id': 'table.group'}, reused=0)}
    assert snapshot(accounts.data_root) == before
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **k: pytest.fail('must not replay'))
    assert work_once(reopened)
    assert not work_once(accounts)
    assert queue.status(run)['state'] == 'failed'
    assert queue.submit(capsule, 'kill') == queue.status(run)
    failure('worker_interrupted', ws.result, capsule, run)
    assert not list((ws.base / 'cache').iterdir())
    assert stored(ws, capsule, run)['steps'] == []


def test_crash_before_queue_publication_and_during_pre_start_cancel(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    publish = analysis_queue._publish
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **k: pytest.fail('must not execute'))

    def unavailable(path, obj):
        if path.name == 'queue.json' or path.parent.name == 'runs':
            raise OSError(f'private path {path}')
        return publish(path, obj)

    with monkeypatch.context() as patch:
        patch.setattr(analysis_queue, '_publish', unavailable)
        error = failure('storage_error', queue.submit, capsule, 'retry')
        assert 'private' not in str(error)
        assert queue.jobs() == {'jobs': []}
        assert not work_once(accounts)
    run = queue.submit(capsule, 'retry')['run_id']
    assert queue.jobs() == {'jobs': [queue.status(run)]}
    with monkeypatch.context() as patch:
        patch.setattr(analysis_queue, '_publish', unavailable)
        failure('storage_error', queue.cancel, run)
        assert queue.status(run)['state'] == 'cancel_requested'
    assert work_once(accounts)
    assert queue.cancel(run)['state'] == 'cancelled'
    failure('cancelled', ws.result, capsule, run)
    assert not work_once(accounts)


def test_publication_failure_cannot_dispatch_second_execution_or_repeat_first(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    first, second = (queue.submit(capsule, key)['run_id'] for key in ('first', 'second'))
    publish = analysis_queue._publish

    def fail_result(path, obj):
        if path.name == first + '.json':
            raise OSError('storage unavailable')
        return publish(path, obj)

    with monkeypatch.context() as patch:
        patch.setattr(analysis_queue, '_publish', fail_result)
        failure('storage_error', work_once, accounts)
        assert queue.status(first)['state'] == 'started'
        assert queue.status(second)['state'] == 'queued'
    with monkeypatch.context() as patch:
        patch.setattr(interpreter, 'execute', lambda *a, **k: pytest.fail('must not replay'))
        assert work_once(accounts)
        record = ws.result(capsule, first)
        assert record['status'] == 'succeeded' and len(record['steps']) == 3
        assert queue.status(second)['state'] == 'queued'
    assert work_once(accounts)
    assert queue.status(second)['state'] == 'succeeded'
    assert not work_once(accounts)


def test_cancel_racing_dispatch_never_claims_success_after_zero_steps(local):
    accounts, _, queue, ws, capsule = local
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i in range(6):
            run = queue.submit(capsule, f'number_{i}')['run_id']
            barrier = Barrier(3, timeout=10)

            def compete(method, arg):
                barrier.wait()
                return method(arg)

            futures = [pool.submit(compete, method, arg) for method, arg in (
                (queue.cancel, run), (queue.cancel, run), (work_once, accounts))]
            for future in futures:
                future.result(timeout=15)
            final = queue.status(run)
            record = stored(ws, capsule, run)
            if final['state'] == 'succeeded':
                assert len(record['steps']) == 3 and record['status'] == 'succeeded'
            else:
                assert final['state'] == 'cancelled' and record['status'] == 'failed'
                assert len(record['steps']) < 3 and 'result' not in record
                failure('cancelled', ws.result, capsule, run)
            assert queue.cancel(run) == final
            assert not work_once(accounts)


def test_misplaced_claim_and_lost_result_do_not_authorize_another_execution(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    cancelled = queue.submit(capsule, 'cancelled')['run_id']
    queue.cancel(cancelled)
    copied = queue.submit(capsule, 'copied')['run_id']
    finished = queue.submit(capsule, 'finished')['run_id']
    jobs = ws.base / 'requests'

    def action(key):
        return jobs / analysis._digest([ws.base.name, key]) / 'action.json'

    action('copied').write_bytes(action('cancelled').read_bytes())
    failure('integrity_error', queue.status, copied)
    failure('integrity_error', queue.submit, capsule, 'copied')
    assert work_once(accounts)
    assert queue.status(finished)['state'] == 'succeeded'
    result = ws.capsules / capsule / 'runs' / (finished + '.json')
    result.unlink()
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **k: pytest.fail('must not replay'))
    failure('integrity_error', queue.status, finished)
    failure('integrity_error', queue.submit, capsule, 'finished')
    failure('integrity_error', queue.cancel, finished)
    assert not work_once(accounts)
    assert queue.jobs() == {'jobs': [queue.status(cancelled)], 'unavailable_count': 2}


def test_legacy_account_reads_do_not_write_generation_and_bad_row_is_isolated(local):
    accounts, _, queue, ws, capsule = local
    document = accounts._load_accounts()
    document['accounts']['alice'].pop('peer_generation')
    document['accounts'][''] = {'username': '', 'created_at': 'damaged'}
    accounts._save_accounts(document)
    before = snapshot(accounts.data_root)
    assert queue.jobs() == {'jobs': []}
    assert snapshot(accounts.data_root) == before
    run = queue.submit(capsule, 'legacy')['run_id']
    assert accounts.peer_generation('alice')
    assert work_once(accounts)
    assert ws.result(capsule, run)['status'] == 'succeeded'


@pytest.mark.parametrize('csv', ['group,value\nA,1\n', 'group,value\nA,invalid\n'])
def test_published_outcome_without_claim_never_replays_with_leftover_pending_index(local, monkeypatch, csv):
    accounts, _, queue, ws, _ = local
    capsule = build(ws, csv=csv)
    run = queue.submit(capsule, 'published')['run_id']
    key = analysis._digest([ws.base.name, 'published'])
    pending = ws.base / 'pending' / key
    pending_bytes = pending.read_bytes()
    assert work_once(accounts)
    assert queue.status(run)['state'] == ('failed' if 'invalid' in csv else 'succeeded')
    before = stored(ws, capsule, run)
    pending.write_bytes(pending_bytes)
    (ws.base / 'requests' / key / 'action.json').unlink()
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **k: pytest.fail('published result replay'))
    failure('integrity_error', queue.status, run)
    failure('integrity_error', queue.cancel, run)
    assert queue.jobs() == {'jobs': [], 'unavailable_count': 1}
    assert not work_once(accounts)
    assert not work_once(accounts)
    assert stored(ws, capsule, run) == before
    assert queue.jobs() == {'jobs': [], 'unavailable_count': 1}


def test_missing_run_index_does_not_hide_published_job_or_replace_it(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, 'lost_index')['run_id']
    (ws.base / 'queue' / (run + '.json')).unlink()
    assert queue.jobs() == {'jobs': [], 'unavailable_count': 1}
    failure('integrity_error', queue.submit, capsule, 'lost_index')
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **k: pytest.fail('missing index'))
    assert not work_once(accounts)
    assert not (ws.capsules / capsule / 'runs').exists()


def test_result_storage_checked_before_claim_and_again_before_dispatch(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    queued = queue.submit(capsule, 'before')
    runs = ws.capsules / capsule / 'runs'
    runs.write_bytes(b'occupied')
    with monkeypatch.context() as patch:
        patch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('must not prepare or execute'))
        with pytest.raises(OSError):
            ws.run(capsule, 'sync')
        failure('storage_error', queue.submit, capsule, 'after')
        assert not work_once(accounts)
        assert queue.jobs() == {'jobs': [queued]}
        assert not list((ws.base / 'requests').glob('*/claim.json'))
        assert not list((ws.base / 'requests').glob('*/action.json'))
        assert runs.read_bytes() == b'occupied'
    runs.unlink()
    assert work_once(accounts)
    assert queue.status(queued['run_id'])['state'] == 'succeeded'
    assert ws.run(capsule, 'sync')['status'] == 'succeeded'
    assert queue.submit(capsule, 'after')['state'] == 'queued'


@pytest.mark.parametrize('mode, outcome', [
    ('anonymous', 'succeeded'), ('named', 'step_failed'),
    ('queue', 'succeeded'), ('queue', 'step_failed'), ('queue', 'cancelled'),
])
def test_restore_completed_outcome_after_destination_lost_during_execution(local, monkeypatch, mode, outcome):
    accounts, user, queue, ws, capsule = local
    if outcome == 'step_failed':
        capsule = build(ws, csv='group,value\nA,invalid\n')
    runs = ws.capsules / capsule / 'runs'
    before = (runs.parent / 'plan.json').read_bytes()
    if mode == 'queue':
        job = queue.submit(capsule, 'request')
    invoke = interpreter._run

    def lose_destination(*args):
        try:
            return invoke(*args)
        finally:
            if not runs.exists():
                if outcome == 'cancelled':
                    assert queue.cancel(job['run_id'])['state'] == 'cancel_requested'
                runs.write_bytes(b'occupied')

    monkeypatch.setattr(interpreter, '_run', lose_destination)
    if mode == 'queue':
        failure('storage_error', work_once, accounts)
    else:
        with pytest.raises(OSError):
            ws.run(capsule, 'request' if mode == 'named' else None)
    pending, = (ws.base / 'running').glob('*.pending')
    saved = analysis._read(pending)['outcome']
    run = saved['record']['run_id']
    assert pending.stem == run and runs.read_bytes() == b'occupied'
    assert not (ws.base / 'cache' / run).exists()
    assert not work_once(accounts) and pending.exists()
    runs.unlink()
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('must not replay'))
    fresh = Accounts(accounts.data_root, accounts.secrets_root)
    reopened = LocalQueue(fresh, user)
    if mode == 'named':
        assert failure('step_failed', reopened.workspace.run, capsule, 'request').details['run_id'] == run
    else:
        if mode == 'queue' and outcome == 'succeeded':
            # A late cancellation cannot rewrite a completed result waiting for publication.
            assert reopened.cancel(run)['state'] == 'started'
        assert work_once(fresh)
    assert not pending.exists() and not work_once(fresh)
    assert analysis._read(runs / (run + '.json')) == saved
    assert (runs.parent / 'plan.json').read_bytes() == before
    if mode == 'queue':
        state = {'step_failed': 'failed'}.get(outcome, outcome)
        assert reopened.submit(capsule, 'request') == {**job, 'state': state}
    if outcome == 'succeeded':
        assert reopened.workspace.result(capsule, run) == saved['record']
    else:
        failure(outcome, reopened.workspace.result, capsule, run)
        step, = saved['record']['steps']
        assert step['status'] == ('succeeded' if outcome == 'cancelled' else 'failed')


@pytest.mark.parametrize('queued', [False, True])
def test_pending_outcome_requires_intact_binding_plan_and_record(local, monkeypatch, queued):
    accounts, _, queue, ws, capsule = local
    publish = analysis._publish

    def unavailable(path, obj):
        if path.parent.name == 'runs':
            raise OSError('publication unavailable')
        return publish(path, obj)

    with monkeypatch.context() as patch:
        patch.setattr(analysis, '_publish', unavailable)
        patch.setattr(analysis_queue, '_publish', unavailable)
        if queued:
            run = queue.submit(capsule, 'request')['run_id']
            failure('storage_error', work_once, accounts)
        else:
            with pytest.raises(OSError):
                ws.run(capsule, 'request')
            run, = [path.stem for path in (ws.base / 'running').glob('*.pending')]
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('must not replay'))
    key = analysis._digest([ws.base.name, 'request'])
    marker = (ws.base / 'requests' / key / 'action.json' if queued else ws.base / 'running' / (key + '.json'))
    metadata = marker.read_bytes()
    binding = analysis._read(marker)['sha256']
    pending = ws._staging(run)
    original = pending.read_bytes()
    record = analysis._read(pending)['outcome']['record']
    plan = ws.capsules / capsule / 'plan.json'
    before = plan.read_bytes()

    def blocked():
        assert not work_once(accounts)
        assert not (plan.parent / 'runs' / (run + '.json')).exists()
        if queued:
            assert queue.submit(capsule, 'request')['state'] == 'started'
        else:
            failure('integrity_error', ws.run, capsule, 'request')

    marker.unlink()
    assert not work_once(accounts)
    if queued:
        failure('integrity_error', queue.cancel, run)
    else:
        failure('integrity_error', ws.run, capsule, 'request')
    marker.write_bytes(metadata)
    plan.write_bytes(b'{}')
    assert not work_once(accounts) and pending.read_bytes() == original
    plan.write_bytes(before)
    pending.write_bytes(b'{}')
    blocked()
    for owner, altered in [('0' * 64, record), (binding, {**record, 'run_id': 'run_' + '0' * 32}),
                           (binding, {**record, 'steps': []})]:
        obj = {'record': altered, 'sha256': analysis._digest(altered)}
        pending.write_bytes(analysis._encode({'outcome': obj, 'sha256': analysis._digest([owner, obj])}))
        blocked()
    pending.write_bytes(original)
    assert work_once(accounts) and not work_once(accounts)
    assert ws.result(capsule, run) == record and not pending.exists()


@pytest.mark.parametrize('queued', [False, True])
def test_stage_write_error_still_publishes_to_available_result_directory(local, monkeypatch, queued):
    accounts, _, queue, ws, capsule = local
    link = analysis.os.link
    attempts = []

    def fault(source, destination, *args, **kwargs):
        if Path(destination).suffix == '.pending':
            attempts.append(analysis._read(Path(source))['outcome'])
            raise OSError('private temporary write failed')
        return link(source, destination, *args, **kwargs)

    monkeypatch.setattr(analysis.os, 'link', fault)
    if queued:
        run = queue.submit(capsule, 'once')['run_id']
        assert work_once(accounts)
        assert queue.submit(capsule, 'once')['state'] == 'succeeded'
    else:
        run = ws.run(capsule, 'once')['run_id']
        assert ws.run(capsule, 'once')['run_id'] == run
    actual, = attempts
    assert ws.result(capsule, run) == actual['record']
    assert not ws._staging(run).exists() and not work_once(accounts)


@pytest.mark.parametrize('queued', [False, True])
def test_disagreement_after_publication_never_exposes_an_alternate_success(local, monkeypatch, queued):
    accounts, _, queue, ws, _ = local
    capsule = build(ws, name='table.m49_region', csv='region,value\n002,6\n142,10\n')
    publish = analysis._publish

    def pause(path, obj):
        publish(path, obj)
        if path.parent.name == 'runs':
            raise OSError('exit before retirement')

    with monkeypatch.context() as patch:
        patch.setattr(analysis, '_publish', pause)
        patch.setattr(analysis_queue, '_publish', pause)
        if queued:
            queue.submit(capsule, 'once')
            failure('storage_error', work_once, accounts)
        else:
            with pytest.raises(OSError):
                ws.run(capsule, 'once')
    pending, = (ws.base / 'running').glob('*.pending')
    run = pending.stem
    result = ws.capsules / capsule / 'runs' / (run + '.json')
    original = result.read_bytes()
    failure('environment_failed', ws.result, capsule, run)
    analysis.blob_store.add_asset(accounts.data_root, str(Path(__file__).resolve().parents[1]
                                                          / 'assets/tables/m49-regions.csv'))
    other = ws.run(capsule, 'independent')
    alternative = {**other, 'run_id': run}
    result.write_bytes(analysis._encode({'record': alternative, 'sha256': analysis._digest(alternative)}))
    before = (pending.read_bytes(), result.read_bytes())
    for read in (ws.result, ws.export):
        failure('integrity_error', read, capsule, run)
    history = ws.list('region', 'value')
    assert history['unavailable_count'] == 1
    assert [item['run_id'] for item in history['matches']] == [other['run_id']]
    if queued:
        failure('integrity_error', queue.status, run)
        failure('integrity_error', queue.cancel, run)
        assert queue.jobs() == {'jobs': [], 'unavailable_count': 1}
    assert not work_once(accounts) and (pending.read_bytes(), result.read_bytes()) == before
    result.write_bytes(original)
    assert work_once(accounts) and not pending.exists()
    failure('environment_failed', ws.result, capsule, run)

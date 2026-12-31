"""Legacy host accounting and live admission under docs/protocol/capsule-run.md."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
from threading import Barrier, Event

import pytest

from operonsi import analysis
from operonsi.analysis_queue import LocalQueue, work_once
from operonsi.accounts import Accounts
from operonsi.capsules import interpreter
from operonsi.documents import CommandError
from src.web.admission import HostAdmission, MIB
from src.web.models import Graph
from src.web.operator_catalog import catalog_from_descriptors
from src.web.service import JobService, Settings, write_json
from test_analysis_queue import build, stored


def test_pool_is_shared_and_capacity_is_scanned_once(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr('src.task.memory.system.available_memory', lambda: calls.append(True) or 1000 * MIB)
    first = HostAdmission(tmp_path, cpu_threads=4)
    second = HostAdmission(tmp_path, cpu_threads=99)
    try:
        assert calls == [True]
        assert first.capacity == second.capacity == 900 * MIB
        allocation = first.request({'runtime': {'memory': {'budget_mb': 250}}})
        assert allocation['budget_bytes'] == 250 * MIB
        assert first.reserve('one', allocation)
        assert not second.reserve('two', allocation)
        assert second.resources()['reserved_bytes'] <= first.capacity
        assert first.release('one') is True
        assert first.release('one') is False
        assert second.reserve('two', allocation)
        second.release('two')
        assert calls == [True]  # Resource reads and releases never rescan.
    finally:
        first.close(); second.close()


def test_cpu_and_memory_limits_are_independent(tmp_path):
    pool = HostAdmission(tmp_path, available_bytes=4096 * MIB, cpu_threads=2)
    try:
        allocation = pool.request({'runtime': {'memory': {'budget_mb': 16}}, 'steps': [{'params': {'threads': 2}}]})
        assert pool.reserve('one', allocation)
        assert not pool.reserve('two', allocation)  # Plenty of RAM, no CPU slots.
        pool.release('one')
        with pytest.raises(ValueError, match='capacity'):
            pool.request({'runtime': {'memory': {'budget_mb': 4096}}})
        disabled = pool.request({'runtime': {'memory': {'enabled': False}}})
        assert disabled['reserved_bytes'] == 0
        assert disabled['process_limit_bytes'] == 0
        assert disabled['cpu_threads'] == pool.cpus
    finally:
        pool.close()


def test_dead_owner_reservations_are_reconciled(tmp_path):
    pool = HostAdmission(tmp_path, available_bytes=4096 * MIB, cpu_threads=2)
    allocation = pool.request({'runtime': {'memory': {'budget_mb': 16}}})
    pool.reserve('dead', allocation)
    state = json.loads(pool.path.read_text())
    state['reservations']['dead']['owner'] = {'pid': 99999999, 'created': 0}
    write_json(pool.path, state)
    assert pool.resources()['reserved_bytes'] == 0
    pool.close()


@pytest.fixture
def service(tmp_path, monkeypatch):
    import src.web.service as module

    monkeypatch.setattr(module, 'HostAdmission', lambda path: HostAdmission(
        path, available_bytes=2048 * MIB, cpu_threads=2))
    code = tmp_path / 'code'
    code.mkdir()
    service = JobService(Settings(tmp_path, tmp_path / 's', tmp_path / 'ui', testing=True,
                                  code_root=code), catalog_from_descriptors())
    try:
        yield service
    finally:
        service.shutdown()


@pytest.fixture
def request_queue(tmp_path):
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    queue = LocalQueue(accounts, accounts.create('reader')['account'])
    return accounts, queue, queue.workspace, build(queue.workspace)


def test_two_runs_of_one_capsule_have_exclusive_caches_and_independent_records(request_queue, monkeypatch):
    _, _, ws, capsule = request_queue
    graph = ws.preview(capsule, expanded=True)['graph']
    expected = [node['operator'] for node in graph['nodes']]
    assert expected[0]['operator_id'] == 'table.group'
    ready = Barrier(2, timeout=15)
    directories = []
    execute = interpreter._run

    def inspect(env, pair, inputs, params):
        folder = Path(env['HOME'])
        assert env['TMPDIR'] == str(folder)
        if all(pair[0][key] == value for key, value in expected[0].items()):
            directories.append(folder.parent)
            ready.wait()
            assert all(len(list(directory.iterdir())) == 3 for directory in directories)
        return execute(env, pair, inputs, params)

    monkeypatch.setattr(interpreter, '_run', inspect)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda key: ws.run(capsule, key), ['first', 'second']))
    first, second = results
    assert len(set(directories)) == 2
    assert first['run_id'] != second['run_id']
    assert first['result'] == second['result'] and first['steps'] == second['steps']
    for run in results:
        assert [step['operator'] for step in run['steps']] == expected
        assert stored(ws, capsule, run['run_id']) == run
    assert not list((ws.base / 'cache').iterdir())


def test_queued_and_started_cancellations_do_not_release_another_run(request_queue, monkeypatch):
    accounts, queue, ws, capsule = request_queue
    active, pending, third = [queue.submit(capsule, k)['run_id'] for k in ('one', 'two', 'three')]
    reached, finish = Event(), Event()
    execute = interpreter._run

    def pause(*args):
        output = execute(*args)
        reached.set()
        assert finish.wait(15)
        return output

    with ThreadPoolExecutor(max_workers=1) as pool, monkeypatch.context() as patch:
        patch.setattr(interpreter, '_run', pause)
        future = pool.submit(work_once, accounts)
        try:
            assert reached.wait(15)
            assert queue.cancel(pending)['state'] == 'cancelled'
            assert queue.cancel(active)['state'] == 'cancel_requested'
            assert queue.status(third)['state'] == 'queued'
            assert not work_once(accounts)
            assert (ws.base / 'cache' / active).is_dir()
        finally:
            finish.set()
        assert future.result()
    for run, count in ((active, 1), (pending, 0)):
        assert queue.cancel(run)['state'] == 'cancelled'
        record = stored(ws, capsule, run)
        assert record['error']['code'] == 'cancelled' and len(record['steps']) == count
        assert 'result' not in record
    assert work_once(accounts) and queue.status(third)['state'] == 'succeeded'
    assert not work_once(accounts) and not list((ws.base / 'cache').iterdir())


@pytest.mark.parametrize('failure,expected', [('spawn', 'step_failed'), ('timeout', 'step_timeout')])
def test_failed_worker_retains_actual_prefix_and_releases_only_its_cache(
        request_queue, monkeypatch, failure, expected):
    accounts, queue, ws, capsule = request_queue
    first, next_run = [queue.submit(capsule, k)['run_id'] for k in ('first', 'second')]
    graph = ws.preview(capsule, expanded=True)['graph']
    expected_prefix = [node['operator'] for node in graph['nodes'][:2]]
    attempted = []
    execute = interpreter._run

    def stop_second(env, pair, inputs, params):
        attempted.append({key: pair[0][key] for key in ('library_id', 'library_version', 'operator_id')})
        if len(attempted) == 2:
            if failure == 'spawn':
                raise FileNotFoundError('operator process unavailable')
            raise subprocess.TimeoutExpired('operator', 10)
        return execute(env, pair, inputs, params)

    sibling = ws.base / 'cache' / 'still-owned' / 'marker'
    sibling.parent.mkdir(parents=True)
    sibling.write_bytes(b'keep')
    with monkeypatch.context() as patch:
        patch.setattr(interpreter, '_run', stop_second)
        assert work_once(accounts)
    assert attempted == expected_prefix and queue.status(first)['state'] == 'failed'
    record = stored(ws, capsule, first)
    assert record['error']['code'] == expected and 'result' not in record
    assert [step['status'] for step in record['steps']] == ['succeeded', 'failed']
    assert [step['operator'] for step in record['steps']] == expected_prefix
    assert 'outputs' in record['steps'][0] and 'outputs' not in record['steps'][1]
    assert not (ws.base / 'cache' / first).exists()
    assert queue.submit(capsule, 'first')['state'] == 'failed'
    assert work_once(accounts) and queue.status(next_run)['state'] == 'succeeded'
    assert sibling.read_bytes() == b'keep'


def test_explicit_budget_is_preserved_and_oversized_request_rejected(service):
    allocation = service.admission.request({'runtime': {'memory': {'budget_mb': 1800}}})
    assert allocation['budget_bytes'] == 1800 * MIB
    assert service.admission.reserve('first', allocation)
    try:
        assert not service.admission.reserve('second', allocation)
        with pytest.raises(ValueError, match='capacity'):
            service.admission.request({'runtime': {'memory': {'budget_mb': 2048}}})
    finally:
        assert service.admission.release('first')
    assert service.resources()['reserved_bytes'] == 0


def test_only_capsule_queue_can_resume_alongside_records_from_a_dead_service(service, request_queue):
    accounts, queue, ws, capsule = request_queue
    saved = {}
    for state in ('queued', 'running'):
        path = service.jobs_dir / state / 'job.json'
        record = {'id': state, 'name': 'archive', 'status': state, 'created_at': '2026-01-01',
                  'owner': {'pid': 99999999, 'created': 1.0}, 'logs_complete': False}
        write_json(path, record)
        saved[path] = path.read_bytes()
    pending = queue.submit(capsule, 'resume')
    reader = JobService(service.settings, service.base_catalog)
    try:
        assert {row['status'] for row in reader.history()} == {'queued', 'running'}
        reopened = Accounts(accounts.data_root, accounts.secrets_root)
        assert work_once(reopened)
        assert not work_once(accounts)
        run = pending['run_id']
        assert queue.status(run)['state'] == 'succeeded'
        assert len(ws.result(capsule, run)['steps']) == 3
        assert not reader.processes and not reader.threads
    finally:
        reader.shutdown()
    assert all(p.read_bytes() == raw for p, raw in saved.items())


def test_worker_handoff_retains_startup_snapshot_without_scanning(monkeypatch):
    from src.task.memory.config import MemoryConfig
    monkeypatch.setenv('OPERONSI_AVAILABLE_AT_START_BYTES', str(4096 * MIB))
    def forbidden():
        raise AssertionError('Workers must not scan available memory again')
    monkeypatch.setattr('src.task.memory.system.available_memory', forbidden)
    config = MemoryConfig.parse({'runtime': {'memory': {'budget_mb': 128, 'process_limit_mb': 512}}})
    assert config.budget_bytes == 128 * MIB
    assert config.available_at_start_bytes == 4096 * MIB


@pytest.mark.parametrize('memory', [{'enabled': False}, {'budget_mb': 1, 'process_limit_mb': 16}])
def test_old_launch_is_refused_before_maintenance_or_reservation(service, monkeypatch, memory):
    def unexpected(*args, **kwargs):
        pytest.fail('legacy launch reached maintenance or admission')

    monkeypatch.setattr('operonsi.installation_maintenance.start_guard', unexpected)
    monkeypatch.setattr(service.admission, 'reserve', unexpected)
    graph = Graph.model_validate(service.demo)
    graph.memory.update(memory)
    with pytest.raises(CommandError) as error:
        service.launch(graph)
    assert error.value.code == 'capsule_required'
    assert not service.processes and not list(service.jobs_dir.iterdir())
    assert service.resources()['reserved_bytes'] == 0


def test_native_tool_thread_count_honors_admission(tmp_path, monkeypatch):
    from operonsi.tool_runner import ToolRunner
    from src.task.context import Context
    monkeypatch.setenv('OPERONSI_CPU_LIMIT', '2')
    ctx = Context(tmp_path, {})
    try:
        runner = ToolRunner(ctx, {'executor': 'native', 'threads': 16})
        assert runner.threads == 2
    finally:
        ctx.finalize()


def test_coordinator_ownership_blocks_foreign_reservations(tmp_path):
    from src.web.admission import HostAdmission
    from src.web.admission import process_identity
    first = HostAdmission(tmp_path / 'admission', available_bytes=256 * 1024 ** 2, cpu_threads=2)
    second = HostAdmission(tmp_path / 'admission', available_bytes=256 * 1024 ** 2, cpu_threads=2)
    # A launcher that is not the claiming coordinator process.
    second.identity = dict(process_identity(), client='legacy-launcher')
    second.identity['pid'] = os.getpid() + 1
    owner = {'pid': os.getpid(), 'created': process_identity()['created'], 'service_id': 'pool-test'}
    try:
        first.claim_coordinator(owner)
        allocation = {'reserved_bytes': 8 * 1024 ** 2, 'budget_bytes': 4 * 1024 ** 2,
                      'cpu_threads': 1, 'process_limit_bytes': 8 * 1024 ** 2,
                      'available_at_start_bytes': 256 * 1024 ** 2, 'memory_enabled': True}
        # The pool that owns the domain keeps its own entitlement.
        assert first.reserve('pool-key', dict(allocation)) is True
        # Legacy launchers are still rejected while a coordinator owns the domain.
        assert second.reserve('legacy-key', allocation) is False
        assert second.coordinator_owner()['owner']['service_id'] == 'pool-test'
    finally:
        assert first.release_coordinator(owner) is True
        assert second.reserve('legacy-key', allocation) is True
        second.close(); first.close()

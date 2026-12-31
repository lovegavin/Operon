"""Environment isolation fallback: exclusive maintenance vs running workers."""
import os

import pytest

from operonsi.documents import CommandError
from operonsi.engine.environment import EnvironmentBusy, EnvironmentGuard, EnvironmentGuardError
from operonsi.engine.facade import owner_identity
from operonsi.engine.supervisor import identity_for_pid
from src.web.models import Graph


def test_selected_interpreter_identity_is_independent_of_manager_prefix(tmp_path, monkeypatch):
    import subprocess
    import sys
    from operonsi.engine.environment import environment_identity
    original = environment_identity(sys.executable)
    monkeypatch.setattr(sys, 'prefix', str(tmp_path / 'another-manager'))
    assert environment_identity(sys.executable) == original
    subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(tmp_path / 'venv')], check=True)
    python = tmp_path / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    assert environment_identity(python) != original
    with pytest.raises(EnvironmentGuardError):
        environment_identity(tmp_path / 'missing-python')


def test_running_attempt_blocks_repair_and_repair_blocks_new_attempt(tmp_path):
    guard = EnvironmentGuard(tmp_path / 'gate.json')
    service = owner_identity()
    guard.acquire_job('job-1', service=service, workspace=str(tmp_path))
    status = guard.status()
    assert 'job-1' in status['leases']
    with pytest.raises(EnvironmentBusy):
        guard.begin(owner=service, kind='repair')
    worker = identity_for_pid(__import__('os').getpid()).to_json()
    guard.bind_worker('job-1', worker)
    assert guard.status()['leases'] == ['job-1']
    guard.release_job('job-1')
    token = guard.begin(owner=service, kind='repair')
    with pytest.raises(EnvironmentBusy):
        guard.acquire_job('job-2', service=service)
    assert guard.end(token)
    guard.acquire_job('job-2', service=service)
    guard.release_job('job-2')


def test_live_worker_keeps_exclusion_after_launcher_death(tmp_path):
    guard = EnvironmentGuard(tmp_path / 'gate.json')
    dead = {'pid': 99999999, 'created': 0}
    worker = identity_for_pid(__import__('os').getpid()).to_json()
    guard.acquire_job('orphan', service=dead, worker=worker)
    with pytest.raises(EnvironmentBusy):
        guard.begin(owner=owner_identity())
    # A dead launcher and dead worker are pruned; only identity proves death.
    guard.acquire_job('dead', service=dead, worker=dead)
    guard.release_job('orphan')
    token = guard.begin(owner=owner_identity())
    assert token
    guard.end(token)
    assert guard.status()['leases'] == []


def test_corrupt_gate_fails_closed(tmp_path):
    path = tmp_path / 'gate.json'
    path.write_text('{not json', encoding='utf-8')
    guard = EnvironmentGuard(path)
    with pytest.raises(EnvironmentGuardError):
        guard.acquire_job('job', service=owner_identity())
    with pytest.raises(EnvironmentGuardError):
        guard.begin(owner=owner_identity())


@pytest.fixture
def service(tmp_path, monkeypatch):
    from src.web.admission import HostAdmission, MIB
    from src.web.operator_catalog import catalog_from_descriptors
    import src.web.service as module
    from src.web.service import JobService, Settings

    monkeypatch.setattr(module, 'HostAdmission',
                        lambda path: HostAdmission(path, available_bytes=2048 * MIB, cpu_threads=2))
    gate = tmp_path / 'environment-gate.json'
    monkeypatch.setenv('OPERONSI_ENVIRONMENT_GATE', str(gate))
    code = tmp_path / 'code'
    code.mkdir()
    settings = Settings(tmp_path, tmp_path / 's', tmp_path / 'ui', testing=True, code_root=code)
    result = JobService(settings, catalog_from_descriptors())
    yield result, gate
    result.shutdown()


def test_archived_status_does_not_release_a_verified_live_lease(service):
    from src.web.service import write_json

    result, _ = service
    guard = result.environment_guard
    guard.acquire_job('active', service=owner_identity(), worker=identity_for_pid(os.getpid()).to_json())
    try:
        record = result.jobs_dir / 'active' / 'job.json'
        write_json(record, {'id': 'active', 'status': 'failed', 'logs_complete': True,
                            'created_at': '2026-01-01', 'tree_exited': True})
        before = record.read_bytes()
        assert result.history()[0]['status'] == 'failed'
        assert guard.status()['leases'] == ['active']
        with pytest.raises(EnvironmentBusy):
            guard.begin(owner=result.owner)
        assert record.read_bytes() == before
    finally:
        guard.release_job('active')
    assert guard.status()['leases'] == []


def test_readiness_repair_is_blocked_while_a_job_holds_the_gate(service):
    result, gate = service
    from types import SimpleNamespace
    from operonsi.readiness import ReadinessService
    token = result.environment_guard.begin(owner=result.owner, kind='test')
    try:
        with pytest.raises(CommandError) as error:
            ReadinessService(SimpleNamespace(service=result)).validate(
                Graph.model_validate(result.demo), {}, repair=True)
        assert error.value.code == 'environment_busy'
    finally:
        result.environment_guard.end(token)


def test_legacy_work_cannot_take_the_gate_even_after_maintenance(service):
    result, _ = service
    with result.environment_guard.maintenance(owner=result.owner, kind='test-repair'):
        with pytest.raises(CommandError) as error:
            result.launch(Graph.model_validate(result.demo))
        assert error.value.code == 'capsule_required'
        assert result.environment_guard.status()['maintenance']
    with pytest.raises(CommandError) as error:
        result.launch(Graph.model_validate(result.demo))
    assert error.value.code == 'capsule_required'
    assert not result.processes and not list(result.jobs_dir.iterdir())
    assert not result.environment_guard.status()['leases']


def test_different_environment_identities_do_not_block_each_other(tmp_path):
    from operonsi.engine.environment import EnvironmentGuard, EnvironmentBusy
    guard = EnvironmentGuard(tmp_path / 'gate.json')
    first = guard.begin(owner={'pid': os.getpid(), 'created': __import__('psutil').Process().create_time()},
                        kind='repair', environment='env-a')
    second = guard.begin(owner={'pid': os.getpid(), 'created': __import__('psutil').Process().create_time()},
                         kind='repair', environment='env-b')
    assert guard.status()['active_attempts'] == 0
    with pytest.raises(EnvironmentBusy):
        guard.acquire_job('job-a', service={'pid': os.getpid(), 'created': __import__('psutil').Process().create_time()},
                          environment='env-a')
    assert guard.end(first) and guard.end(second)


def test_unconfirmed_worker_stop_keeps_lease_and_does_not_rewrite_status(service, monkeypatch):
    import psutil
    from src.web.service import write_json
    result, _ = service
    worker = identity_for_pid(os.getpid()).to_json()
    dead = {'pid': 99999999, 'created': 1.0}
    path = result.jobs_dir / 'live' / 'job.json'
    write_json(path, {'id': 'live', 'status': 'running', 'created_at': '2026-01-01',
                      'tree_exited': False, 'allocation': {'state': 'reserved'},
                      'owner': dead, 'worker': worker})
    before = path.read_bytes()
    guard = result.environment_guard
    guard.acquire_job('live', service=dead, worker=worker)
    try:
        monkeypatch.setattr(psutil.Process, 'suspend', lambda *_: pytest.fail('viewer tried to stop worker'))
        result._refresh_jobs()
        job = result.details('live')
        assert job['status'] == 'running' and not job['lifecycle']['tree_exited']
        assert not job['lifecycle']['resources_released']
        assert job['allocation']['state'] == 'reserved' and path.read_bytes() == before
        assert guard.status()['leases'] == ['live']
    finally:
        guard.release_job('live')

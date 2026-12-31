"""Job history must not start work outside docs/protocol/capsule-run.md."""
import subprocess
import sys
from types import SimpleNamespace

import pytest

from operonsi.documents import CommandError
from src.web.admission import HostAdmission, MIB, process_identity
from src.web.graph import GraphError
from src.web.operator_catalog import catalog_from_descriptors
from src.web.service import JobService, Settings, write_json


DEAD = {'pid': 99999999, 'created': 1.0}


@pytest.fixture
def settings(tmp_path, monkeypatch):
    import src.web.service as module

    for key in ('OPERONSI_ENGINE_MODE', 'OPERONSI_ENGINE_DISABLE', 'OPERONSI_POOL_ADDRESS'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('OPERONSI_ENGINE_DIR', str(tmp_path / 'journal'))
    monkeypatch.setenv('OPERONSI_ENVIRONMENT_GATE', str(tmp_path / 'gate.json'))
    monkeypatch.setattr(module, 'HostAdmission',
                        lambda path: HostAdmission(path, available_bytes=2048 * MIB, cpu_threads=2))
    code = tmp_path / 'code'
    code.mkdir()
    return Settings(tmp_path, tmp_path / 'data', tmp_path / 'ui', testing=True, code_root=code)


def saved(settings, state, key='archive', **extra):
    path = settings.data_dir / 'jobs' / key / 'job.json'
    job = {'id': key, 'name': key, 'status': state, 'owner': DEAD, 'graph': {}, 'order': [],
           'created_at': '2026-01-01T00:00:00+00:00', 'logs_complete': False,
           'allocation': {'state': 'queued'}, 'progress': {'phase': state, 'completed': 0}, **extra}
    write_json(path, job)
    return path


@pytest.mark.parametrize('mode', ['legacy', 'shadow', 'coordinator'])
def test_reopen_has_no_scheduler_or_coordinator_claim(settings, mode):
    settings.engine_mode = mode
    service = JobService(settings, catalog_from_descriptors())
    try:
        assert service.scheduler is service.coordinator is None
        assert not service.admission.coordinator_owner()
        assert service.engine.facade.coordinator is None
        assert service.events()['available']
        with pytest.raises(CommandError) as error:
            service.launch(None)
        assert error.value.code == 'capsule_required'
        with pytest.raises(CommandError) as error:
            service._start_coordinated('no-record', 'no-attempt', {})
        assert error.value.code == 'capsule_required'
        assert not list(service.jobs_dir.iterdir())
    finally:
        service.shutdown()


@pytest.mark.parametrize('state', [
    'queued', 'preparing', 'running', 'uploading', 'waiting_connection',
    'recovery_required', 'failed', 'interrupted', 'cancelled', 'complete',
])
def test_open_history_and_close_do_not_change_records(settings, state):
    old = saved(settings, state, logs_complete=state in ('failed', 'interrupted', 'cancelled', 'complete'))
    recent = saved(settings, state, key='recent', created_at='2099-01-01T00:00:00+00:00')
    original = [path.read_bytes() for path in (old, recent)]
    service = JobService(settings, catalog_from_descriptors())
    try:
        assert [row['status'] for row in service.history()] == [state, state]
        assert service.details('recent')['status'] == state
    finally:
        service.shutdown()
    for path, content in zip((old, recent), original):
        assert path.read_bytes() == content
        assert list(path.parent.iterdir()) == [path]


def test_history_never_calls_a_remote_or_rewrites_child_status(settings):
    path = saved(settings, 'running', children=[
        {'target': {'kind': 'ssh', 'profile_id': 'offline'}, 'id': 'remote', 'status': 'running'},
        {'target': {'kind': 'local'}, 'id': 'local', 'status': 'complete'},
    ])
    original = path.read_bytes()
    calls = []
    service = JobService(settings, catalog_from_descriptors())
    try:
        service.remotes = SimpleNamespace(
            history=lambda: [], owns=lambda _: False, close=lambda: None,
            call=lambda *args: calls.append(args) or {'status': 'complete'})
        assert service.history()[0]['status'] == 'running'
        assert len(service.details('archive')['children']) == 2
        assert not calls
    finally:
        service.shutdown()
    assert path.read_bytes() == original


def test_archived_admission_failure_is_visible_without_writing_over_job(settings, monkeypatch):
    path = saved(settings, 'queued', scheduling='coordinator')
    original = path.read_bytes()
    settings.engine_mode = 'coordinator'
    service = JobService(settings, catalog_from_descriptors())
    try:
        monkeypatch.setattr(service.engine.store, 'run', lambda key: {
            'status': 'failed', 'reason': 'infeasible_resources', 'error': 'over capacity',
            'workspace_id': service.engine.workspace_id, 'principal': service.engine.principal,
            'finished_at': '2026-01-01T00:01:00+00:00'})
        assert service.history()[0]['status'] == 'failed'
        job = service.details('archive')
        assert job['status'] == 'failed' and job['logs_complete']
        assert job['admission']['reason'] == 'infeasible_resources'
        assert service.cancel('archive')['status'] == 'failed'
    finally:
        service.shutdown()
    assert path.read_bytes() == original


@pytest.mark.parametrize('field,value', [('workspace_id', 'other'), ('principal', 'other'),
                                           ('status', 'running')])
def test_unrelated_or_incomplete_journal_result_does_not_replace_job(settings, monkeypatch, field, value):
    path = saved(settings, 'queued', scheduling='coordinator')
    original = path.read_bytes()
    service = JobService(settings, catalog_from_descriptors())
    try:
        monkeypatch.setattr(service.engine.store, 'run', lambda key: {
            'status': 'failed', 'workspace_id': service.engine.workspace_id,
            'principal': service.engine.principal, field: value})
        assert service.history()[0]['status'] == 'queued'
        assert service.details('archive')['status'] == 'queued'
    finally:
        service.shutdown()
    assert path.read_bytes() == original


def test_explicit_queued_cancel_is_durable_and_idempotent(settings):
    path = saved(settings, 'queued')
    service = JobService(settings, catalog_from_descriptors())
    try:
        assert service.cancel('archive')['status'] == 'cancelled'
        content = path.read_bytes()
        assert service.cancel('archive')['cancel_state'] == 'stopped'
        assert not service.processes and not service.threads
    finally:
        service.shutdown()
    assert path.read_bytes() == content
    assert not (path.parent / 'cancel.requested').exists()


def test_explicit_cancel_does_not_take_another_live_launchers_queue(settings):
    path = saved(settings, 'queued', owner=process_identity())
    original = path.read_bytes()
    service = JobService(settings, catalog_from_descriptors())
    try:
        with pytest.raises(GraphError):
            service.cancel('archive')
    finally:
        service.shutdown()
    assert path.read_bytes() == original


def test_only_explicit_cancel_can_notify_a_surviving_worker(settings, monkeypatch):
    import psutil

    path = saved(settings, 'running')
    marker = path.parent / 'cancel.requested'
    # The dedicated child observes the same file as src/task/runner.py.
    with subprocess.Popen([sys.executable, '-I', '-c', """
import sys, time
from pathlib import Path
request, finish = map(Path, sys.argv[1:])
deadline = time.monotonic() + 20
while time.monotonic() < deadline and not finish.exists():
    if request.exists():
        sys.exit(0)
    time.sleep(.02)
sys.exit(1)
""", str(marker), str(path.parent / 'finish')]) as child:
        attempted = []

        def refuse(process):
            attempted.append(process.pid)
            raise psutil.AccessDenied(process.pid)

        monkeypatch.setattr(psutil.Process, 'suspend', refuse)
        try:
            identity = process_identity(child.pid)
            saved(settings, 'running', worker=identity)
            original = path.read_bytes()
            service = JobService(settings, catalog_from_descriptors())
            try:
                assert service.history()[0]['status'] == 'running'
                assert not attempted and not marker.exists() and path.read_bytes() == original
                assert not service.processes and not service.threads and child.poll() is None
                pending = service.cancel('archive')
                assert pending['cancel_requested'] and pending['cancel_state'] == 'requesting'
                assert not pending['logs_complete'] and pending['status'] == 'running'
                assert child.wait(timeout=5) == 0
                assert not attempted and marker.is_file()
                assert service.cancel('archive')['cancel_requested']
                assert not service.details('archive')['lifecycle']['resources_released']
            finally:
                service.shutdown()
        finally:
            (path.parent / 'finish').touch()


def test_pid_reuse_cannot_authorize_a_worker_request(settings):
    worker = process_identity()
    worker['created'] -= 1
    path = saved(settings, 'running', worker=worker)
    original = path.read_bytes()
    service = JobService(settings, catalog_from_descriptors())
    try:
        with pytest.raises(GraphError):
            service.cancel('archive')
    finally:
        service.shutdown()
    assert path.read_bytes() == original and not (path.parent / 'cancel.requested').exists()


def _queued_run(service, key, *, workspace_id=None, principal=None):
    store = service.engine.store
    store.claim_submission(
        principal=principal or service.engine.principal, key=key, digest='a' * 64, operation='job',
        run={'id': key, 'workspace_id': workspace_id or service.engine.workspace_id,
             'project': 'default', 'plan_key': key, 'plan_digest': 'a' * 64, 'plan': {}},
        units=[{'unit_id': 'main', 'node_ids': [], 'depends_on': [],
                'requirement': {'process_reservation_bytes': 1024, 'cpu_threads': 1}}])
    return store.run(key)


def test_explicit_cancel_keeps_coordinator_authority_and_never_starts_work(settings):
    path = saved(settings, 'queued', scheduling='coordinator')
    service = JobService(settings, catalog_from_descriptors())
    try:
        store = service.engine.store
        pending = _queued_run(service, 'archive')
        assert not pending['cancel_requested']
        content = path.read_bytes()
        requested = service.cancel('archive')
        assert requested['status'] == 'queued' and requested['cancel_state'] == 'requesting'
        assert not requested['logs_complete'] and not requested['lifecycle']['resources_released']
        assert path.read_bytes() == content
        assert store.run('archive')['cancel_requested']
        assert service.cancel('archive') == requested
        assert store.run('archive')['revision'] == pending['revision'] + 1
        assert not store.attempts('archive')
        store.mark_cancel_stopped('archive')
        assert service.history()[0]['status'] == service.cancel('archive')['status'] == 'cancelled'
        assert service.details('archive')['cancel_state'] == 'stopped'
        assert path.read_bytes() == content
    finally:
        service.shutdown()


@pytest.mark.parametrize('mismatch', ['principal', 'workspace', 'unavailable'])
def test_cancel_cannot_claim_an_unverified_coordinator_run(settings, mismatch):
    path = saved(settings, 'queued', scheduling='coordinator')
    original = path.read_bytes()
    service = JobService(settings, catalog_from_descriptors())
    try:
        if mismatch != 'unavailable':
            _queued_run(service, 'archive', principal='other' if mismatch == 'principal' else None,
                        workspace_id='another-workspace' if mismatch == 'workspace' else None)
        with pytest.raises(GraphError):
            service.cancel('archive')
        if mismatch != 'unavailable':
            assert not service.engine.store.run('archive')['cancel_requested']
        assert path.read_bytes() == original
    finally:
        service.shutdown()


def test_removed_or_mismatched_archive_cannot_be_cancelled_from_memory(settings):
    path = saved(settings, 'queued')
    service = JobService(settings, catalog_from_descriptors())
    try:
        assert service.details('archive')['id'] == 'archive'
        path.unlink()
        with pytest.raises(KeyError):
            service.cancel('archive')
        assert not path.exists()
        write_json(path, {'id': 'another', 'status': 'queued'})
        with pytest.raises(KeyError):
            service.cancel('archive')
        assert service.history() == []
    finally:
        service.shutdown()


@pytest.mark.parametrize('owner', [{'pid': 0, 'created': 0}, {'pid': 9}, {'pid': 'bad', 'created': 1}])
def test_incomplete_launcher_identity_cannot_authorize_cancellation(settings, owner):
    path = saved(settings, 'queued', owner=owner)
    original = path.read_bytes()
    service = JobService(settings, catalog_from_descriptors())
    try:
        with pytest.raises(GraphError):
            service.cancel('archive')
    finally:
        service.shutdown()
    assert path.read_bytes() == original

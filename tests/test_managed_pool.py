"""Real detached default pool lifecycle, through ordinary product entry points."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import psutil
import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.analysis_queue import LocalQueue, work_once
from operonsi.application import Application
from operonsi.documents import CommandError
from operonsi.engine.state import StateStore
from operonsi.engine.transport import transport_admission
from operonsi.managed_pool import inspect_pool, locations
from operonsi.pool_service import PoolClientError
from src.web.admission import HostAdmission, process_alive
from src.web.models import Graph
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]


def wait(check, timeout=30):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        value = check()
        if value:
            return value
        time.sleep(.05)
    pytest.fail('Managed pool lifecycle did not reach its expected state')


@pytest.fixture
def managed(tmp_path, monkeypatch):
    for key in ('OPERONSI_POOL_ADDRESS', 'OPERONSI_POOL_TOKEN', 'OPERONSI_ENGINE_MODE',
                'OPERONSI_ENGINE_PRINCIPAL', 'OPERONSI_POOL_PRINCIPAL'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv('OPERONSI_ENGINE_DIR', raising=False)
    monkeypatch.setenv('OPERONSI_ENVIRONMENT_GATE', str(tmp_path / 'gate.json'))
    assert locations()[0] == (tmp_path / 'admission').resolve()
    code = tmp_path / 'code'
    (code / 'scripts').mkdir(parents=True)
    (code / 'scripts/run.py').write_text(
        "from pathlib import Path\nPath(__file__).with_suffix('.started').touch()\n", encoding='utf-8')
    apps = []
    def create(name='alpha', **options):
        root = tmp_path / name; root.mkdir(exist_ok=True)
        (root / 'input.csv').write_text('a,b\n1,2\n3,4\n', encoding='utf-8')
        # testing=False is intentional: exercise the shipping default with no
        # pool address, token, engine mode or pre-registered workspace.
        app = Application(Settings(root, root / '.studio', root / 'ui',
                                   code_root=options.pop('code_root', code), **options))
        apps.append(app)
        return app
    yield create
    for app in apps:
        app.shutdown()
    _, directory = locations()
    path = directory / 'instance.json'
    if path.exists():
        record = json.loads(path.read_bytes())
        wait(lambda: not process_alive(record['owner']), timeout=35)
    assert not (code / 'scripts/run.started').exists()
    assert not (directory / 'startup-error.json').exists()


def graph(app):
    return Graph.model_validate({
        'schema_version': 2, 'name': 'automatic pool', 'base_dir': str(app.service.root),
        'memory': {'enabled': True, 'auto_spill': True, 'budget_mb': 16, 'process_limit_mb': 64},
        'nodes': [{'id': 'input', 'kind': 'source', 'position': {'x': 0, 'y': 0},
                   'source': {'path': 'input.csv', 'dims': ['sample', 'feature'],
                              'labels': {'sample': 'auto', 'feature': 'builtin'}}},
                  {'id': 'summary', 'kind': 'operator', 'operator': 'describe',
                   'position': {'x': 1, 'y': 0}, 'params': {}}],
        'edges': [{'id': 'e1', 'source': 'input', 'target': 'summary'}]})


def archive(app, key, *, coordinated=False):
    folder = app.service.jobs_dir / key
    folder.mkdir()
    job = {'id': key, 'principal': app.service.pool_principal, 'status': 'queued',
           'created_at': '2026-01-01T00:00:00+00:00', 'name': key, 'logs_complete': False}
    if coordinated:
        from operonsi.engine.facade import workspace_id

        assert app.engine_status()['available']
        job['scheduling'] = 'coordinator'
        with StateStore(locations()[0] / 'engine' / 'state.sqlite3', create=False) as store:
            store.claim_submission(
                principal=job['principal'], key=key, digest='a' * 64, operation='job',
                run={'id': key, 'workspace_id': workspace_id(app.service.root), 'project': 'default',
                     'plan_key': key, 'plan_digest': 'a' * 64, 'plan': {}},
                units=[{'unit_id': 'main', 'node_ids': [], 'depends_on': [], 'requirement': {}}])
    path = folder / 'job.json'
    path.write_text(json.dumps(job), encoding='utf-8')
    return path


def frozen(app):
    root = app.service.root
    accounts = Accounts(root / 'data', root / 'secrets')
    queue = LocalQueue(accounts, accounts.create('alice')['account'])
    example = analysis.discover()['example']
    workspace = queue.workspace
    revision = workspace.save(json.dumps(example['graph']))['revision']
    capsule = workspace.build(revision, json.dumps(example['inputs']))['capsule_id']
    return accounts, queue, capsule


def test_default_two_workspaces_start_one_pool_and_close_independently(managed):
    alpha, beta = managed('alpha'), managed('beta')
    with ThreadPoolExecutor(max_workers=2) as threads:
        states = list(threads.map(lambda app: app.engine_status(), (alpha, beta)))
    assert all(state['available'] and state['mode'] == 'pool' for state in states), states
    assert states[0]['pool']['owner'] == states[1]['pool']['owner']
    status = inspect_pool()
    assert len(status['workspaces']) == 2 and status['sessions'] == 2
    assert not status['coordinator']['running']
    assert alpha.service.admission is beta.service.admission is None
    assert alpha.service.scheduler is beta.service.scheduler is None
    assert alpha.service.execution_environment_guard().path == beta.service.execution_environment_guard().path
    a = archive(alpha, 'alpha-1', coordinated=True)
    b = archive(beta, 'beta-1', coordinated=True)
    before = (a.read_bytes(), b.read_bytes())
    assert alpha.jobs.details('alpha-1')['status'] == beta.jobs.details('beta-1')['status'] == 'queued'
    alpha.shutdown()
    assert inspect_pool()['sessions'] == 1
    assert not beta.jobs.details('beta-1').get('cancel_requested')
    reopened = managed('alpha')
    assert not reopened.jobs.details('alpha-1').get('cancel_requested')
    assert reopened.jobs.cancel('alpha-1')['cancel_requested']
    assert reopened.jobs.cancel('alpha-1')['cancel_requested']
    assert reopened.jobs.details('alpha-1')['status'] == 'queued'
    assert not beta.jobs.details('beta-1').get('cancel_requested')
    assert (a.read_bytes(), b.read_bytes()) == before
    assert inspect_pool()['owner'] == states[0]['pool']['owner']
    assert inspect_pool()['sessions'] == 2


def test_default_pool_reopens_durable_history_after_an_abrupt_daemon_exit(managed):
    app = managed()
    path = archive(app, 'retained', coordinated=True)
    original = path.read_bytes()
    before = app.jobs.details('retained')
    old = app.service.pool_client.session_id
    record = app.service.pool_client.record
    owner = record['owner']
    daemon = psutil.Process(owner['pid'])
    directory = locations()[1]
    assert daemon.create_time() == owner['created']
    argv = daemon.cmdline()
    assert 'operonsi.managed_pool' in argv and Path(argv[argv.index('--root') + 1]).resolve() == directory
    assert json.loads((directory / 'instance.json').read_bytes())['owner'] == owner
    daemon.kill()
    wait(lambda: not process_alive(owner))
    recovered = app.jobs.details('retained')
    assert recovered['pool'] == before['pool']
    assert recovered['pool']['attempt'] is None
    assert app.service.pool_client.record['owner'] != owner and app.service.pool_client.session_id != old
    assert app.events(run_id='retained')['events']
    assert inspect_pool()['sessions'] == 1
    assert path.read_bytes() == original


def test_opening_history_preserves_a_live_admission_owner_and_refuses_submission(managed):
    from operonsi.engine.facade import owner_identity

    admission = HostAdmission()
    owner = owner_identity()
    try:
        claimed = admission.claim_coordinator(owner)
        app = managed()
        state = app.engine_status()
        assert state['available'] and not state['pool']['coordinator']['running']
        assert app.service.scheduler is None and app.service.admission is None
        with pytest.raises(CommandError) as rejected:
            app.service.launch(graph(app), request_id='must-not-launch')
        assert rejected.value.code == 'capsule_required'
        assert not list(app.service.jobs_dir.glob('*/job.json'))
        assert admission.coordinator_owner() == claimed
        app.shutdown()
        assert admission.coordinator_owner() == claimed
    finally:
        admission.release_coordinator(owner)
        admission.close()


def test_shared_workspace_rejects_conflicting_data_directory(managed):
    app = managed()
    assert app.engine_status()['available']
    _, root = locations()
    from operonsi.managed_pool import _client
    record = app.service.pool_client.record
    client = _client(record, root)
    with pytest.raises(PoolClientError, match='another data directory'):
        client.request('workspace.register', {
            'root': str(app.service.root), 'data_dir': str(app.service.root / '.other'),
            'code_root': str(app.service.settings.code_root),
            'principal': app.service.pool_principal, 'implementation': record['implementation']})
    assert inspect_pool()['owner'] == record['owner']


def test_pool_status_does_not_start_an_unused_daemon(tmp_path):
    assert inspect_pool()['running'] is False
    assert not locations()[1].exists()


def test_workspace_python_setting_cannot_select_a_capsule_interpreter(managed, tmp_path):
    target = tmp_path / 'target'
    subprocess.run([sys.executable, '-m', 'venv', '--without-pip', '--system-site-packages', str(target)],
                   check=True, timeout=60)
    python = target / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    alpha, beta = managed(), managed('beta', worker_python=str(python))
    assert alpha.engine_status()['available'] and beta.engine_status()['available']
    assert alpha.service.pool_client.record['owner'] == beta.service.pool_client.record['owner']
    with pytest.raises(CommandError) as exc:
        beta.jobs.launch(graph(beta))
    assert exc.value.code == 'capsule_required'
    accounts, queue, capsule = frozen(beta)
    row = queue.submit(capsule, 'one')
    assert work_once(accounts)
    assert queue.status(row['run_id'])['state'] == 'succeeded'
    assert str(python) not in (queue.workspace.capsules / capsule / 'plan.json').read_text(encoding='utf-8')
    assert not list(beta.service.jobs_dir.glob('*/job.json'))


def test_capsules_survive_pool_shutdown_without_duplicating_a_request(managed):
    app = managed(code_root=ROOT)
    assert app.engine_status()['available']
    accounts, queue, capsule = frozen(app)
    first = queue.submit(capsule, 'science')
    assert queue.submit(capsule, 'science') == first
    stop = inspect_pool(stop=True)
    assert stop['stopping'] and not stop['active_tasks_cancelled']
    wait(lambda: not process_alive(app.service.pool_client.record['owner']))
    assert work_once(accounts)
    assert not work_once(accounts)
    assert queue.submit(capsule, 'science') == {**first, 'state': 'succeeded'}
    files = queue.workspace.export(capsule, first['run_id'])['files']
    assert set(files) == {'groups.json', 'report.txt', 'chart.svg'}
    assert not inspect_pool()['running']
    assert not list(app.service.jobs_dir.glob('*/job.json'))


def test_abrupt_client_exit_releases_its_buffers_and_keeps_queued_work(managed, tmp_path):
    app = managed()
    accounts, queue, capsule = frozen(app)
    reply = tmp_path / 'child.json'
    script = '''import json, os, sys
from pathlib import Path
from operonsi.accounts import Accounts
from operonsi.analysis_queue import LocalQueue
from operonsi.application import Application
from operonsi.engine.transport import transport_admission
from src.web.service import Settings
root = Path(sys.argv[1])
app = Application(Settings(root, root/'.studio', root/'ui', code_root=Path(sys.argv[2])))
accounts = Accounts(root/'data', root/'secrets')
queue = LocalQueue(accounts, accounts._peer_account(sys.argv[3]))
transfer = transport_admission(app.service)
assert transfer.reserve('held', {'kind': 'transport', 'reserved_bytes': transfer.capacity})
job = queue.submit(sys.argv[4], 'disconnected')
Path(sys.argv[5]).write_text(json.dumps({'job': job, 'owner': app.service.pool_client.record['owner']}))
os._exit(0)
'''
    subprocess.run([sys.executable, '-B', '-c', script, str(app.service.root),
                    str(app.service.settings.code_root), queue.workspace.username, capsule, str(reply)],
                   cwd=ROOT, check=True, timeout=90)
    result = json.loads(reply.read_bytes())
    assert queue.submit(capsule, 'disconnected') == result['job']
    wait(lambda: not process_alive(result['owner']), timeout=35)
    assert work_once(accounts) and not work_once(accounts)
    assert queue.status(result['job']['run_id'])['state'] == 'succeeded'
    assert app.engine_status()['pool']['coordinator']['pool']['transport_bytes'] == 0


def test_live_different_pool_version_waits_for_transfers_and_retires_when_idle(managed):
    app = managed()
    assert app.engine_status()['available']
    _, root = locations()
    path = root / 'instance.json'
    record = json.loads(path.read_bytes())
    transport = transport_admission(app.service)
    assert transport.reserve('live', {'kind': 'transport', 'reserved_bytes': 1024})
    try:
        path.write_text(json.dumps({**record, 'implementation': 'another-release'}), encoding='utf-8')
        other = managed('other')
        state = other.engine_status()
        assert not state['available'] and 'active tasks' in state['error']
        assert process_alive(record['owner'])
        assert inspect_pool()['coordinator']['pool']['transport_bytes'] == 1024
    finally:
        transport.release('live')
    assert other.engine_status()['available']
    new_record = json.loads(path.read_bytes())
    assert new_record['implementation'] == record['implementation']
    assert new_record['owner'] != record['owner']
    assert not process_alive(record['owner'])


def test_legacy_is_explicit_only(managed, monkeypatch):
    monkeypatch.setenv('OPERONSI_ENGINE_MODE', 'legacy')
    app = managed()
    assert not app.service.pool_remote
    assert app.service.admission is not None
    assert not locations()[1].exists()


def test_remote_entry_automatically_shares_pool_and_durable_events(managed):
    from operonsi.remote.server import RemoteService
    alpha, beta = (managed(code_root=ROOT, manifest_only_registry=True),
                   managed('beta', code_root=ROOT, manifest_only_registry=True))
    remotes = [RemoteService(app.service.root, input_roots=[app.service.root]) for app in (alpha, beta)]
    try:
        owners = [remote.service.pool_client.record['owner'] for remote in remotes]
        assert owners[0] == owners[1]
        for app, key in ((alpha, 'alpha-archived'), (beta, 'beta-archived'), (beta, 'another')):
            archive(app, key, coordinated=True)
        workflow = graph(beta)
        payload = {'graph': workflow.model_dump(mode='json'), 'request_id': 'e' * 32}
        for _ in range(2):
            with pytest.raises(CommandError) as blocked:
                remotes[1].dispatch('run', payload)
            assert blocked.value.code == 'capsule_required'
        remotes[0].close()
        assert beta.jobs.cancel('beta-archived')['cancel_requested']
        page = remotes[1].dispatch('events', {'after': 0, 'run_id': 'beta-archived'})
        assert page['available'] and {e['run_id'] for e in page['events']} == {'beta-archived'}
        assert sum(e['kind'] == 'run_cancel_requested' for e in page['events']) == 1
        assert not remotes[1].dispatch('events', {'run_id': 'alpha-archived'})['events']
        assert inspect_pool()['owner'] == owners[0]
    finally:
        for remote in remotes:
            remote.close()


@pytest.mark.parametrize('status', [psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD])
def test_exited_process_is_not_a_live_pool_owner(monkeypatch, status):
    from types import SimpleNamespace
    from operonsi.engine.supervisor import identity_alive
    monkeypatch.setattr(psutil, 'Process', lambda pid: SimpleNamespace(
        create_time=lambda: 123.0, status=lambda: status))
    assert not process_alive({'pid': 42, 'created': 123.0})
    assert not identity_alive({'pid': 42, 'created': 123.0})


@pytest.mark.skipif(os.name != 'nt', reason='Windows desktop Job Object lifecycle')
@pytest.mark.parametrize('job_flags', [0x2800, 0x3000, 0x2000],
                         ids=['desktop-breakaway', 'silent-breakaway', 'external-host-contained'])
def test_pool_and_other_client_work_survive_desktop_job_object_close(managed, tmp_path, job_flags):
    """A desktop closes its job; an enclosing service/CI job outlives clients."""
    import ctypes
    from ctypes import wintypes
    class Basic(ctypes.Structure):
        _fields_ = [('times', ctypes.c_int64 * 2), ('flags', wintypes.DWORD),
                    ('minimum', ctypes.c_size_t), ('maximum', ctypes.c_size_t),
                    ('active', wintypes.DWORD), ('affinity', ctypes.c_size_t),
                    ('priority', wintypes.DWORD), ('scheduling', wintypes.DWORD)]
    class Limits(ctypes.Structure):
        _fields_ = [('basic', Basic), ('io', ctypes.c_uint64 * 6), ('memory', ctypes.c_size_t * 4)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateJobObjectW(None, None)
    limits = Limits(); limits.basic.flags = job_flags
    assert kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)), ctypes.get_last_error()
    app = managed()
    accounts, queue, capsule = frozen(app)
    reply = tmp_path / 'host-ready.json'
    script = '''import json, sys, time
from pathlib import Path
from operonsi.accounts import Accounts
from operonsi.analysis_queue import LocalQueue
from operonsi.application import Application
from src.web.service import Settings
sys.stdin.readline()
root = Path(sys.argv[1])
app = Application(Settings(root, root/'.studio', root/'ui', code_root=Path(sys.argv[2])))
assert app.engine_status()['available']
accounts = Accounts(root/'data', root/'secrets')
queue = LocalQueue(accounts, accounts._peer_account(sys.argv[3]))
job = queue.submit(sys.argv[4], 'survive-desktop')
Path(sys.argv[5]).write_text(json.dumps({'job': job, 'owner': app.service.pool_client.record['owner']}))
time.sleep(120)
'''
    host = subprocess.Popen([sys.executable, '-B', '-c', script, str(app.service.root),
                             str(app.service.settings.code_root), queue.workspace.username, capsule, str(reply)],
                            stdin=subprocess.PIPE, cwd=ROOT)
    try:
        assert kernel.AssignProcessToJobObject(handle, int(host._handle)), ctypes.get_last_error()
        host.stdin.write(b'start\n'); host.stdin.flush()
        wait(reply.exists)
        value = json.loads(reply.read_text())
        assert app.engine_status()['available']
        assert queue.submit(capsule, 'survive-desktop') == value['job']
        assert app.service.pool_client.record['owner'] == value['owner']
        if job_flags & (0x800 | 0x1000):
            kernel.CloseHandle(handle); handle = None
        else:
            # A host that forbids breakaway (CI / container) owns the job for
            # its whole lifetime. Ending one submitting client must not kill
            # its peer's work; the outer host retains cleanup authority.
            host.kill()
        host.wait(timeout=10)
        time.sleep(.3)
        assert process_alive(value['owner']), 'Desktop Job Object killed the shared pool'
        assert app.engine_status()['pool']['owner'] == value['owner']
        assert queue.status(value['job']['run_id']) == value['job']
        assert work_once(accounts) and not work_once(accounts)
        assert queue.submit(capsule, 'survive-desktop') == {**value['job'], 'state': 'succeeded'}
    finally:
        if handle: kernel.CloseHandle(handle)
        if host.poll() is None: host.kill()
        host.wait(timeout=10)


def test_retirement_and_forced_stop_are_bound_to_one_real_test_directory(managed, tmp_path, record_property):
    from operonsi.managed_pool import stop_pool

    main = managed()
    separate = managed('other', admission_dir=tmp_path / 'other-admission')
    assert main.engine_status()['available'] and separate.engine_status()['available']
    owner = main.service.pool_client.record['owner']
    settings = separate.service.settings
    other_owner = separate.service.pool_client.record['owner']
    admission, directory = locations(settings)
    assert admission == directory.parent == (tmp_path / 'other-admission').resolve()
    assert directory.is_relative_to(tmp_path.resolve()) and owner != other_owner
    # Only the daemon for this disposable test directory can be a forced target.
    process = psutil.Process(other_owner['pid'])
    args = process.cmdline()
    assert process.create_time() == other_owner['created']
    assert 'operonsi.managed_pool' in args and Path(args[args.index('--root') + 1]).resolve() == directory
    assert Path(args[args.index('--admission') + 1]).resolve() == admission
    archive_path = archive(separate, 'history', coordinated=True)
    assert separate.jobs.details('history')['status'] == 'queued'
    original = archive_path.read_bytes()
    saved_bindings = (directory / 'workspaces.json').read_bytes()
    transport = transport_admission(separate.service)
    assert transport.reserve('charged', {'kind': 'transport', 'reserved_bytes': 4096})
    try:
        with pytest.raises(PoolClientError) as busy:
            stop_pool(settings=settings)
        assert busy.value.code == 'pool_busy'
        assert inspect_pool(settings=settings)['owner'] == other_owner
        assert inspect_pool()['owner'] == owner
        result = stop_pool(settings=settings, force=True)
        assert result['forced'] and not result['active_tasks_cancelled']
        assert result['stopped'] and result['terminated'] == [other_owner['pid']]
        assert not process_alive(other_owner) and not inspect_pool(settings=settings)['running']
        assert inspect_pool()['owner'] == owner
        assert archive_path.read_bytes() == original and (directory / 'workspaces.json').read_bytes() == saved_bindings
        assert separate.jobs.details('history')['status'] == 'queued'
        restored = inspect_pool(settings=settings)
        assert restored['owner'] != other_owner
        assert restored['coordinator']['pool']['transport_bytes'] == 4096
        assert not restored['coordinator']['running']
    finally:
        transport.release('charged')
    assert not inspect_pool(settings=settings)['coordinator']['pool']['active_leases']
    stopped = stop_pool(settings=settings)
    assert stopped['retired'] and stopped['stopped'] and not stopped['forced']
    assert archive_path.read_bytes() == original and inspect_pool()['owner'] == owner
    assert not inspect_pool(settings=settings)['running']
    record_property('isolated_stop', json.dumps({'preserved_history': True, 'separate_owner_alive': True,
                                                 'reserved_after_restart': 4096, 'released_after_reconnect': True,
                                                 'retired': stopped['retired']}))


def test_missing_discovery_cannot_discard_a_live_owner_lock(managed, tmp_path):
    from operonsi.managed_pool import stop_pool

    app = managed()
    owner = app.engine_status()['pool']['owner']
    directory = locations()[1]
    assert directory.is_relative_to(tmp_path.resolve())
    path = directory / 'instance.json'
    original = path.read_bytes()
    path.unlink()
    try:
        status = inspect_pool()
        assert status['running'] and status['stale'] and not status['available']
        for force in (False, True):
            with pytest.raises(PoolClientError) as error:
                stop_pool(force=force)
            assert error.value.code == 'pool_busy'
            assert not path.exists() and process_alive(owner)
    finally:
        if not path.exists():
            path.write_bytes(original)
    assert inspect_pool()['owner'] == owner

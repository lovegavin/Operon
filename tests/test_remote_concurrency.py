"""Destination queue admission and read-only access to historical remote events."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier

import pytest

from operonsi import analysis_queue
from operonsi.accounts import Accounts
from operonsi.analysis import AnalysisError
from operonsi.documents import CommandError
from operonsi.remote.client import RemoteError, SSHConnection
from operonsi.remote.server import RemoteService
from test_workspace_actions import _build, _call, _denied, local


def graph_payload():
    return {'schema_version': 2, 'name': 'remote-idempotency', 'base_dir': '.',
            'memory': {'enabled': True},
            'nodes': [], 'edges': []}


@pytest.fixture
def remote(tmp_path, monkeypatch):
    monkeypatch.setenv('OPERONSI_ENGINE_MODE', 'legacy')
    root = tmp_path / 'server'
    root.mkdir()
    monkeypatch.setenv('OPERONSI_ADMISSION_DIR', str(tmp_path / 'admission'))
    monkeypatch.setenv('OPERONSI_ENGINE_DIR', str(tmp_path / 'engine'))
    service = RemoteService(str(root))
    calls = []

    def unexpected(*args, **kwargs):
        calls.append(True)
        pytest.fail("An obsolete request tried to prepare, forward or launch work")

    monkeypatch.setattr(service.service, 'launch', unexpected)
    monkeypatch.setattr(service.service, '_ensure_pool_session', unexpected)
    monkeypatch.setattr('operonsi.readiness.inspect_declared_environment', unexpected)
    yield service, calls, root


@pytest.mark.parametrize("method", ["run", "cluster.submit", "cluster.plan.submit"])
def test_old_remote_submissions_never_claim_or_forward(remote, method):
    service, calls, _ = remote
    payload = {'graph': graph_payload(), 'request_id': 'a' * 32}
    try:
        journal = service._journal()
        before = set(service.service.jobs_dir.iterdir())
        for data in ({}, payload):
            with pytest.raises(CommandError) as rejected:
                service.dispatch(method, data)
            assert rejected.value.code == 'capsule_required' and rejected.value.status == 410
            with pytest.raises(RemoteError) as blocked:
                SSHConnection.__new__(SSHConnection).call(method, data)
            assert blocked.value.code == 'capsule_required'
        assert not calls and journal.request(payload['request_id']) is None
        assert set(service.service.jobs_dir.iterdir()) == before
    finally:
        service.close()


def test_same_request_after_simultaneous_submissions_reopens_one_real_run(local):
    accounts, ws, source = local
    capsule = _build(accounts)
    source.write_bytes(source.read_bytes().replace(b',2,', b',9,'))
    changed = _build(accounts)
    assert capsule != changed
    barrier = Barrier(8, timeout=15)

    def submit(_):
        fresh = Accounts(accounts.data_root, accounts.secrets_root)
        barrier.wait()
        try:
            return _call(fresh, 'submit', capsule=capsule, request_id='once')
        except AnalysisError as error:
            assert error.code == 'request_in_progress'
            return None

    with ThreadPoolExecutor(max_workers=8) as workers:
        results = list(workers.map(submit, range(8)))
    queued, = _call(accounts, 'list')['jobs']
    assert queued in results and all(row in (queued, None) for row in results)
    _denied('request_conflict', _call, accounts, 'submit', capsule=changed, request_id='once')
    assert analysis_queue.work_once(accounts) and not analysis_queue.work_once(accounts)
    reopened = Accounts(accounts.data_root, accounts.secrets_root)
    done = _call(reopened, 'submit', capsule=capsule, request_id='once')
    assert done == {**queued, 'state': 'succeeded'}
    assert _call(reopened, 'list')['jobs'] == [done]
    bundle = _call(reopened, 'export', capsule=capsule, run=done['run_id'])
    assert bundle == ws.export(capsule, done['run_id']) and len(bundle['files']) == 3


@pytest.mark.parametrize("committed", [False, True])
def test_error_at_queue_publication_retries_the_same_request_once(local, monkeypatch, committed):
    accounts, ws, _ = local
    capsule = _build(accounts)
    publish = analysis_queue._publish
    attempted = []

    def interrupt(path, value):
        if path.name != 'queue.json':
            return publish(path, value)
        attempted.append(value['entry']['run_id'])
        if committed:
            publish(path, value)
        raise OSError('interrupted durable response')

    with monkeypatch.context() as faults:
        faults.setattr(analysis_queue, '_publish', interrupt)
        _denied('storage_error', _call, accounts, 'submit', capsule=capsule, request_id='retry')
    original, = attempted
    fresh = Accounts(accounts.data_root, accounts.secrets_root)
    assert bool(_call(fresh, 'list')['jobs']) is committed
    assert analysis_queue.work_once(fresh) is committed
    recovered = _call(fresh, 'submit', capsule=capsule, request_id='retry')
    assert (recovered['run_id'] == original) is committed
    assert analysis_queue.work_once(fresh) is not committed
    assert not analysis_queue.work_once(fresh)
    result = _call(fresh, 'submit', capsule=capsule, request_id='retry')
    assert result == {**recovered, 'state': 'succeeded'}
    assert _call(fresh, 'list')['jobs'] == [result]
    assert ws.list()['capsules'][0]['runs'] == [result['run_id']]


def test_daemon_liveness_includes_transfers_leases_and_maintenance():
    from types import SimpleNamespace
    service = RemoteService.__new__(RemoteService)
    service.service = SimpleNamespace(processes={}, threads={})
    service.transport_leases = {}
    service.transport_active = {}
    service.handshake = SimpleNamespace(maintenance_running=False)
    service.transfers = SimpleNamespace(tokens={})
    assert service.alive() is False
    service.transfers.tokens['t'] = {}
    assert service.alive() is True
    service.transfers.tokens.clear()
    service.transport_leases['transfer-' + 'a' * 32] = 1e18
    assert service.alive() is True
    service.transport_leases.clear()
    service.handshake.maintenance_running = True
    assert service.alive() is True
    service.handshake.maintenance_running = False
    service.application = SimpleNamespace(canvas_plans=SimpleNamespace(active=True),
                                          plan_exports=SimpleNamespace(_active=None, _pending=[]))
    assert service.alive() is True
    service.application.canvas_plans.active = False
    service.application.plan_exports._pending.append('export')
    assert service.alive() is True


def test_remote_canvas_writes_do_not_replay_or_replace_saved_results(remote, monkeypatch):
    from operonsi.contracts.base import sha256_hex

    service, calls, root = remote
    canvas = service.application.canvas_plans
    monkeypatch.setattr(service.application.plans, 'details', lambda run: {'run_id': run, 'state': 'complete'})
    canvas.directory.mkdir()
    prepared = {'request_id': 'remote-prepare', 'status': 'ready', 'prepared': {'plan': {}, 'binding': {}}}
    canvas._path('remote-prepare').write_text(json.dumps(prepared))
    body = {'preparation_id': 'remote-prepare', 'request_id': 'remote-run', 'action': 'run'}
    accepted = {'body': body, 'status': 'accepted', 'result': {'run_id': 'native', 'state': 'queued'}}
    path = canvas.directory / ('action-' + sha256_hex('remote-run') + '.json')
    path.write_text(json.dumps(accepted))
    try:
        capabilities = service.dispatch('canvas.capabilities', {})
        assert not capabilities['prepare'] and capabilities['results']
        assert service.dispatch('canvas.status', {'request_id': 'remote-prepare'}) == prepared
        for method, payload in [('canvas.prepare', {'request_id': 'remote-prepare', 'graph': graph_payload()}),
                                ('canvas.execute', body), ('canvas.cancel', {'request_id': 'remote-prepare'})]:
            with pytest.raises(CommandError) as error:
                service.dispatch(method, payload)
            assert error.value.code == 'capsule_required' and error.value.status == 410
        assert service.dispatch('canvas.outcome', {'request_id': 'remote-run'}) == {
            'run_id': 'native', 'state': 'complete'}
        assert service.dispatch('plan.read', {'run_id': 'native', 'operation': 'details'})['state'] == 'complete'
        with pytest.raises(ValueError):
            service.dispatch('plan.read', {'run_id': 'native', 'operation': '__dict__'})
        assert not calls and canvas.history() == [accepted]
    finally:
        service.close()


def test_events_cursor_is_resumable_across_restart(remote):
    service, calls, root = remote
    key = 'd' * 32
    journal = service._journal()
    assert journal.claim(key, 'e' * 64, operation='run').created
    journal.fail(key, 'interrupted before launch')
    with pytest.raises(CommandError) as caught:
        service.dispatch('run', {'graph': graph_payload(), 'request_id': key})
    assert caught.value.code == 'capsule_required' and not calls
    page = service.dispatch('events', {'after': 0})
    cursor = page['cursor']
    assert cursor > 0
    service.close()
    reopened = RemoteService(str(root))
    try:
        later = reopened.dispatch('events', {'after': cursor})
        assert later['available']
        # A restart may re-freeze the pool when its startup snapshot changed;
        # no business event is replayed and the cursor never moves backward.
        assert all(event['kind'].startswith('pool_') for event in later['events'])
        assert later['cursor'] >= cursor
        snapshot = reopened.dispatch('engine_status', {})
        assert snapshot['journal']['active_leases'] >= 0
    finally:
        reopened.close()

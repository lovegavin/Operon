"""Pool control, historical job ownership, and capsule-only admission."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time

import pytest

from operonsi.engine.environment import EnvironmentBusy
from operonsi.engine.facade import owner_identity
from operonsi.pool_service import (PoolClient, PoolControlServer, PoolError, PoolService,
                                 WorkspaceSpec)
from src.web.models import Graph

ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 ** 2


def wait_until(check, timeout=40):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.05)
    pytest.fail('Timed out waiting for pool state')


def make_workspace(root):
    root.mkdir(parents=True)
    (root / 'input.csv').write_text('a,b,c\n1,2,4\n2,5,7\n3,8,1\n7,2,9\n4,6,3\n',
                                    encoding='utf-8')
    return root


def graph_for(root, *, budget=8, process_limit=16):
    return Graph.model_validate({
        'schema_version': 2, 'name': str(root.name), 'base_dir': str(root),
        'memory': {'enabled': True, 'auto_spill': True, 'budget_mb': budget,
                   'process_limit_mb': process_limit, 'chunk_mb': .01},
        'runtime': {'execution': {'mode': 'manual', 'max_parallel_tasks': 2}},
        'nodes': [
            {'id': 'input', 'kind': 'source', 'position': {'x': 0, 'y': 0},
             'source': {'path': 'input.csv', 'dims': ['sample', 'feature'],
                        'labels': {'sample': 'auto', 'feature': 'builtin'}}},
            {'id': 'summary', 'kind': 'operator', 'operator': 'describe',
             'position': {'x': 1, 'y': 0}, 'params': {}}],
        'edges': [{'id': 'e1', 'source': 'input', 'target': 'summary'}]})


def test_pool_uses_configured_planning_limit_without_changing_lifecycle_capacity(monkeypatch):
    monkeypatch.setenv('OPERONSI_CONTROL_PLANNING_HANDLERS', '3')
    server = PoolControlServer(None, token='configuration-test')
    try:
        assert server.loop.limits.max_planning_handlers == 3
        assert server.lifecycle_loop.limits.max_handlers == 4
        assert server.lifecycle_loop.limits.max_frame_bytes == 65536
    finally:
        server.close()


def test_no_workspace_job_or_gateway_for_obsolete_submissions(pool, monkeypatch, tmp_path):
    from operonsi.documents import CommandError
    from operonsi.managed_pool import ManagedControlServer, ManagedPoolClient
    from operonsi.pool_service import PoolAuthError, PoolClientError

    service, server, workspace, _ = pool
    space = service.resolve(workspace)
    client = PoolClient(server.address, 'test-token')
    managed = ManagedPoolClient(space.settings, principal='alice')
    listener = ManagedControlServer(service, token='managed', root=tmp_path / 'pool-state', code_root=tmp_path / 'code')
    before = set(space.jobs_dir.iterdir())
    graph = graph_for(workspace)

    def unexpected(*a, **kw):
        pytest.fail('An obsolete submission connected, prepared the graph or woke the gateway')

    monkeypatch.setattr(managed, '_bind', unexpected)
    monkeypatch.setattr(space.plugins, 'snapshot', unexpected)
    monkeypatch.setattr('operonsi.gateway.ensure_gateway', unexpected)
    monkeypatch.setattr('operonsi.gateway.touch', unexpected)
    try:
        for fn, args in ((space.launch, (graph,)), (service.launch, (workspace, graph)),
                         (service.submit_run, (space, {}))):
            with pytest.raises(CommandError) as error:
                fn(*args)
            assert error.value.code == 'capsule_required' and error.value.status == 410
        for one in (client, managed):
            with pytest.raises(PoolClientError) as rejected:
                one.submit(workspace, graph, request_id='request')
            assert rejected.value.code == 'capsule_required'
            with pytest.raises(PoolClientError) as rejected:
                one.submit_plan(workspace, {}, {}, request_id='request')
            assert rejected.value.code == 'capsule_required'
        for method in ('run.submit', 'plan.submit', 'cluster.submit', 'cluster.plan.submit'):
            for endpoint, token in ((server, 'test-token'), (listener, 'managed')):
                params = dict(workspace=str(workspace), principal='alice', request_id='request')
                with pytest.raises(PoolAuthError):
                    endpoint.dispatch(method, {**params, '_token': 'wrong'})
                with pytest.raises(PoolAuthError):
                    endpoint.dispatch(method, {**params, '_token': token, 'principal': 'bob'})
                with pytest.raises(CommandError) as blocked:
                    endpoint.dispatch(method, {**params, '_token': token})
                assert blocked.value.code == 'capsule_required'
        assert set(space.jobs_dir.iterdir()) == before and not space.jobs
        assert not service.engine.store.list_runs() and not service.engine.store.lease_details(service.engine.spec.pool_id)
        assert not listener.gateway_error and not listener.inflight
    finally:
        listener.close()


def test_authenticated_control_quota_cannot_be_reset_by_claiming_another_principal(pool):
    from operonsi.engine.admission_limits import PrincipalLimiter
    from operonsi.pool_service import PoolClientError
    service, server, wsa, wsb = pool
    server.principal_limiter = PrincipalLimiter(rate=.01, burst=1)
    client = PoolClient(server.address, 'test-token')
    session = client.open_session(wsa, principal='alice')
    with pytest.raises(PoolClientError) as error:
        client.open_session(wsa, principal='alice')
    assert error.value.code == 'rate_limited' and error.value.retry_after > 0
    with pytest.raises(PoolClientError) as error:
        client.open_session(wsa, principal='invented')
    assert error.value.code == 'unauthorized'
    other = PoolClient(server.address, 'test-token')
    assert other.open_session(wsb, principal='bob')['session_id']
    assert client.close_session(session['session_id'])['closed']


def test_separate_lifecycle_listener_survives_saturated_bulk_handlers(pool):
    import socket
    from operonsi.pool_service import PoolClientError
    service, server, wsa, _ = pool
    client = PoolClient(server.address, 'test-token', timeout=4)
    client.open_session(wsa, principal='alice')
    job = _historical_job(service, wsa, 'alice', 'lifecycle-cancel')
    client.status()
    assert client.lifecycle_address == server.lifecycle_address
    peers = []
    try:
        # Occupy every bulk handler before JSON parsing, not just dispatch slots.
        for _ in range(server.loop.limits.max_handlers):
            peers.append(socket.create_connection(server.address))
        wait_until(lambda: server.loop.stats()['active'] == server.loop.limits.max_handlers)
        started = time.monotonic()
        assert client.request('pool.ping')['pool_id']
        state = client.request('run.status', {'workspace': str(wsa), 'run_id': job['id']})
        assert state['id'] == job['id'] and 'graph' not in state
        assert client.cancel(wsa, job['id'])['id'] == job['id']
        assert client.close_session()['closed']
        assert time.monotonic() - started < 3
        direct = PoolClient(server.lifecycle_address, 'test-token')
        for forbidden in ('pool.status', 'events.page', 'environment.fingerprint'):
            with pytest.raises(PoolClientError, match='bounded lifecycle'):
                direct.request(forbidden)
        with pytest.raises(PoolClientError, match='token'):
            PoolClient(server.lifecycle_address, 'wrong-token').request('pool.ping')
        with pytest.raises(PoolClientError):
            direct.request('pool.ping', {'oversized': 'x' * 65536})
    finally:
        for peer in peers:
            peer.close()
    wait_until(lambda: server.loop.stats()['active'] == 0)
    assert server.lifecycle_loop.stats()['inflight_bytes'] == 0


def test_lifecycle_client_does_not_fall_back_to_bulk_endpoint(pool, monkeypatch):
    import socket
    _, server, _, _ = pool
    client = PoolClient(server.address, 'test-token', capabilities=server.capabilities())
    attempts = []
    def unavailable(address, **kwargs):
        attempts.append(address)
        raise ConnectionRefusedError('injected lifecycle connection loss')
    monkeypatch.setattr(socket, 'create_connection', unavailable)
    with pytest.raises(ConnectionRefusedError):
        client.request('pool.ping')
    assert attempts == [server.lifecycle_address]


def test_reset_response_is_unknown_and_not_retried():
    from operonsi.pool_service import PoolClientError

    class ResetPeer:
        calls = 0

        def recv(self, size):
            self.calls += 1
            raise ConnectionResetError('peer rejected frame')

    peer = ResetPeer()
    with pytest.raises(PoolClientError) as error:
        PoolClient._recv_exact(peer, 8)
    assert error.value.code == 'response_unavailable'
    assert peer.calls == 1


def test_both_pool_listener_threads_stop_on_close(pool):
    _, server, _, _ = pool
    server.close()
    assert not server._thread.is_alive()
    assert not server._lifecycle_thread.is_alive()


@pytest.fixture
def pool(tmp_path):
    code = tmp_path / 'code'
    code.mkdir()
    wsa = make_workspace(tmp_path / 'alpha')
    wsb = make_workspace(tmp_path / 'beta')
    service = PoolService(
        root=tmp_path / 'pool-state', admission_dir=tmp_path / 'admission',
        workspaces=[{'root': wsa, 'principal': 'alice'},
                    {'root': wsb, 'principal': 'bob'}],
        code_root=code, capacity_bytes=256 * MIB, cpu_threads=4, start=False)
    server = PoolControlServer(service, token='test-token', port=0).start()
    try:
        yield service, server, wsa, wsb
    finally:
        server.close()
        service.shutdown()


def _historical_job(service, workspace, principal, key):
    """Persist a pre-existing queue record for history and cancellation, without any worker."""
    space = service.resolve(workspace)
    store = service.engine.store
    assert service.coordinator is None
    job = {'id': key, 'principal': principal, 'status': 'queued', 'name': key,
           'created_at': '2026-01-01T00:00:00+00:00', 'logs_complete': False,
           'graph': {}, 'order': [], 'scheduling': 'coordinator'}
    folder = space.jobs_dir / key
    folder.mkdir()
    (folder / 'job.json').write_text(json.dumps(job), encoding='utf-8')
    store.claim_submission(principal=principal, key=key, digest='a' * 64, operation='job',
        run={'id': key, 'workspace_id': space.engine.workspace_id, 'project': 'default',
             'plan_key': key, 'plan_digest': 'a' * 64, 'plan': {'graph': {}, 'execution': {}}},
        units=[{'unit_id': 'main', 'node_ids': [], 'depends_on': [],
                'requirement': {'process_reservation_bytes': 1024, 'cpu_threads': 1}}])
    assert space.require(key) == job
    return job


def test_parallel_reconnect_and_cancel_keep_the_two_histories_separate(pool):
    from operonsi.pool_service import PoolClientError
    service, server, wsa, wsb = pool
    store = service.engine.store
    _historical_job(service, wsa, 'alice', 'a')
    _historical_job(service, wsb, 'bob', 'b')

    def observe(user, workspace, run):
        client = PoolClient(server.address, 'test-token')
        session = client.open_session(workspace, principal=user)
        assert client.details(workspace, run)['pool']['principal'] == user
        assert client.request('run.status', {'workspace': str(workspace), 'run_id': run})['status'] == 'queued'
        return client, session['session_id']

    with ThreadPoolExecutor(max_workers=3) as workers:
        a, b, c = [task.result() for task in (workers.submit(observe, 'alice', wsa, 'a'),
                                              workers.submit(observe, 'bob', wsb, 'b'),
                                              workers.submit(observe, 'alice', wsa, 'a'))]
    assert len({a[1], b[1], c[1]}) == 3
    assert a[0].close_session()['closed']
    assert not store.run('a')['cancel_requested']
    with pytest.raises(PoolClientError) as denied:
        b[0].cancel(wsa, 'a')
    assert denied.value.code == 'unauthorized'
    assert not store.run('a')['cancel_requested']
    assert c[0].cancel(wsa, 'a')['id'] == 'a'
    assert store.run('a')['cancel_requested'] and not store.run('b')['cancel_requested']
    assert b[0].details(wsb, 'b')['status'] == 'queued'
    assert not store.attempts('a') and not store.attempts('b')
    assert not store.lease_details(service.engine.spec.pool_id)


def test_environment_repair_is_shared_across_workspaces(pool):
    service, _, wsa, wsb = pool
    alpha, beta = service.resolve(wsa), service.resolve(wsb)
    identity = alpha.environment_identity()
    assert identity == beta.environment_identity()
    alpha.environment_guard.acquire_job('active', service=alpha.owner, environment=identity)
    try:
        with pytest.raises(EnvironmentBusy):
            beta.environment_guard.begin(owner=beta.owner, kind='repair', environment=identity)
    finally:
        alpha.environment_guard.release_job('active')
    token = beta.environment_guard.begin(owner=beta.owner, kind='repair', environment=identity)
    assert beta.environment_guard.end(token)


def test_client_reopens_lost_subscription_without_relaunch(pool):
    from operonsi.pool_service import PoolClientError
    service, server, wsa, _ = pool
    _historical_job(service, wsa, 'alice', 'reopened')
    client = PoolClient(server.address, 'test-token')
    old = client.open_session(wsa, principal='alice')['session_id']
    service.sessions.clear()
    assert client.details(wsa, 'reopened')['id'] == 'reopened'
    assert client.session_id != old
    with pytest.raises(PoolClientError) as error:
        client.submit(wsa, {}, request_id='reopened')
    assert error.value.code == 'capsule_required'
    assert len(service.resolve(wsa).jobs) == 1
    assert not service.engine.store.attempts('reopened')
    assert client.cancel(wsa, 'reopened')['cancel_requested']


def test_workspace_stop_does_not_cancel_durable_work(pool):
    service, server, wsa, _ = pool
    _historical_job(service, wsa, 'alice', 'retained')
    client = PoolClient(server.address, 'test-token')
    client.open_session(wsa, principal='alice')
    stopped = client.stop_workspace(wsa, principal='alice')
    assert stopped['accepting'] is False and stopped['pool_closed'] is False
    assert not service.engine.store.run('retained')['cancel_requested']
    assert not service.engine.store.attempts('retained')


def test_reregistration_reaps_session_from_dead_process(pool, tmp_path):
    service, _, wsa, _ = pool
    dead = {'pid': 99999999, 'created': 1.0, 'boot_id': 'dead-boot', 'host': 'test'}
    service.open_session(wsa, principal='alice', owner=dead)
    code2 = tmp_path / 'code2'
    code2.mkdir()
    service.add_workspace(wsa, principal='alice', code_root=code2)
    assert service.sessions == {}

def test_reregistration_keeps_live_client_blocked(pool, tmp_path):
    service, _, wsa, _ = pool
    service.open_session(wsa, principal='alice', owner=owner_identity())
    code2 = tmp_path / 'code2'
    code2.mkdir()
    with pytest.raises(PoolError, match='Finish tasks and close workspace clients'):
        service.add_workspace(wsa, principal='alice', code_root=code2)


def test_force_reregistration_closes_live_client(pool, tmp_path):
    service, _, wsa, _ = pool
    service.open_session(wsa, principal='alice', owner=owner_identity())
    code2 = tmp_path / 'code2'
    code2.mkdir()
    service.add_workspace(wsa, principal='alice', code_root=code2, force=True)
    assert service.sessions == {}
    assert service.workspaces[str(wsa.resolve())].settings.code_root == code2.resolve()



def test_workspace_spec_round_trips_library_root(tmp_path):
    library = tmp_path / 'library'
    spec = WorkspaceSpec(root=tmp_path / 'workspace', principal='alice',
                         library_root=library)
    data = spec.to_json()
    assert data['library_root'] == str(library)
    assert WorkspaceSpec(**data).library_root == str(library)


def test_workspace_restore_uses_the_stable_data_root(tmp_path):
    version = tmp_path / 'versions' / '5.0.1'
    code = version / 'runtime/python/Lib/site-packages'
    code.mkdir(parents=True)
    (version / 'library').mkdir()
    workspace = make_workspace(tmp_path / 'restored')
    service = PoolService(
        root=tmp_path / 'pool-state', admission_dir=tmp_path / 'admission',
        workspaces=[{'root': str(workspace), 'code_root': str(code)}],
        code_root=code, capacity_bytes=64 * MIB, cpu_threads=1)
    try:
        restored = service.workspaces[str(workspace.resolve())]
        assert restored.settings.library_root == tmp_path / 'data' / 'library'
        assert restored.settings.manifest_only_registry is False
        assert restored.plugins.manifest_only is False
    finally:
        service.shutdown()


def test_reregistration_with_library_normalizes_manifest_only(tmp_path):
    version = tmp_path / 'versions' / '5.0.1'
    code = version / 'runtime/python/Lib/site-packages'
    code.mkdir(parents=True)
    library = version / 'library'
    library.mkdir()
    workspace = make_workspace(tmp_path / 'normalized')
    service = PoolService(
        root=tmp_path / 'pool-state', admission_dir=tmp_path / 'admission',
        workspaces=[{'root': str(workspace), 'code_root': str(code),
                     'library_root': str(library),
                     'manifest_only_registry': True}],
        code_root=code, capacity_bytes=64 * MIB, cpu_threads=1)
    try:
        service.add_workspace(workspace, code_root=code,
                              manifest_only_registry=True,
                              library_root=library)
        updated = service.workspaces[str(workspace.resolve())]
        assert updated.settings.library_root == library
        assert updated.settings.manifest_only_registry is False
        assert updated.plugins.manifest_only is False
    finally:
        service.shutdown()


@pytest.mark.parametrize('start', [True, False])
def test_pool_neither_reclaims_nor_replays_queued_history(tmp_path, start, monkeypatch):
    from operonsi.engine.coordinator import Coordinator
    from operonsi.engine.state import StateStore
    from src.web.operator_catalog import catalog_from_descriptors

    root = make_workspace(tmp_path / 'workspace')
    code = tmp_path / 'code'
    code.mkdir()
    options = dict(root=tmp_path / 'pool', admission_dir=tmp_path / 'admission',
                   workspaces=[{'root': root, 'principal': 'alice'}],
                   code_root=code, catalog=catalog_from_descriptors(),
                   capacity_bytes=256 * MIB, cpu_threads=2)
    first = PoolService(**options, start=False)
    try:
        _historical_job(first, root, 'alice', 'queued')
        space = first.resolve(root)
        store = first.engine.store
        store.claim_submission(
            principal='alice', key='plan', digest='b' * 64, operation='plan',
            run={'id': 'historical-plan', 'workspace_id': space.engine.workspace_id, 'project': 'default',
                 'plan_key': 'plan', 'plan_digest': 'b' * 64,
                 'plan': {'execution': {'invocation_binding': {'archived': True}}}},
            units=[{'unit_id': 'unit', 'node_ids': [], 'depends_on': [],
                    'requirement': {'process_reservation_bytes': 1024, 'cpu_threads': 1}}])
        before = [store.run(key) for key in ('queued', 'historical-plan')]
        archive = space.jobs_dir / 'queued' / 'job.json'
        initial = archive.read_bytes()
    finally:
        first.shutdown()
    observed = []

    def forbidden(*args, **kwargs):
        observed.append(True)
        raise AssertionError('historical pool attempted to acquire execution authority')

    monkeypatch.setattr(Coordinator, 'claim', forbidden)
    monkeypatch.setattr(Coordinator, 'start', forbidden)
    monkeypatch.setattr(StateStore, 'create_attempt', forbidden)
    reopened = PoolService(**options, start=start)
    try:
        assert reopened.coordinator is reopened.engine.facade.coordinator is None
        assert not reopened.admission.coordinator_owner()
        assert not reopened.status()['coordinator']['running']
        assert reopened.details(root, 'queued', principal='alice')['status'] == 'queued'
        assert reopened.plan_details(root, 'historical-plan', principal='alice')['state'] == 'queued'
        assert not (reopened.resolve(root).directory / 'invocations').exists()
        assert [reopened.engine.store.run(row['id']) for row in before] == before
        assert all(not reopened.engine.store.attempts(row['id']) for row in before)
        assert not observed
    finally:
        reopened.shutdown()
    assert archive.read_bytes() == initial
    readback = StateStore(tmp_path / 'admission' / 'engine' / 'state.sqlite3', create=False)
    try:
        assert [readback.run(row['id']) for row in before] == before
        assert not readback.lease_details(first.engine.spec.pool_id)
    finally:
        readback.close()


def test_identical_names_in_two_workspaces_never_share_journal_or_cancellation(pool):
    from operonsi.pool_service import PoolAuthError

    service, _, wsa, wsb = pool
    _historical_job(service, wsa, 'alice', 'same')
    other = service.resolve(wsb)
    record = other.jobs_dir / 'same' / 'job.json'
    record.parent.mkdir()
    record.write_text(json.dumps({'id': 'same', 'status': 'queued', 'created_at': '2026-01-01',
                                  'scheduling': 'coordinator', 'principal': 'bob'}), encoding='utf-8')
    original = record.read_bytes()
    with pytest.raises(PoolAuthError):
        service.details(wsb, 'same', principal='bob')
    with pytest.raises(PoolAuthError):
        service.cancel(wsb, 'same', principal='bob')
    assert not service.engine.store.run('same')['cancel_requested']
    assert record.read_bytes() == original
    assert service.cancel(wsa, 'same', principal='alice')['cancel_requested']
    assert service.engine.store.run('same')['cancel_requested']


def test_same_principal_cannot_cancel_or_view_a_different_workspace_run(pool, tmp_path):
    from operonsi.pool_service import PoolAuthError

    service, _, wsa, _ = pool
    _historical_job(service, wsa, 'alice', 'matching')
    other = service.add_workspace(make_workspace(tmp_path / 'other'), principal='alice')
    record = other.jobs_dir / 'matching' / 'job.json'
    record.parent.mkdir()
    record.write_text(json.dumps({'id': 'matching', 'status': 'queued', 'created_at': '2026-01-01',
                                  'scheduling': 'coordinator', 'principal': 'alice'}), encoding='utf-8')
    original = record.read_bytes()
    for method in (service.details, service.run_status, service.cancel):
        with pytest.raises(PoolAuthError):
            method(other.root, 'matching', principal='alice')
    assert not service.engine.store.run('matching')['cancel_requested']
    assert record.read_bytes() == original


def test_journal_pages_and_snapshots_are_scoped_even_for_the_same_user(pool, tmp_path):
    from operonsi.engine.contracts import UnauthorizedError

    service, server, root, _ = pool
    first = service.resolve(root)
    other = service.add_workspace(make_workspace(tmp_path / 'other'), principal='alice')
    for space, key in ((first, 'one'), (other, 'other'), (first, 'two')):
        _historical_job(service, space.root, 'alice', key)
        space._engine_journal.record_event('archived', job_id=key, label=key)

    store = service.engine.store
    store.claim_submission(
        principal='bob', key='separate', digest='d' * 64, operation='job',
        run={'id': 'separate', 'workspace_id': first.engine.workspace_id, 'project': 'default',
             'plan_key': 'separate', 'plan_digest': 'd' * 64, 'plan': {}},
        units=[{'unit_id': 'main', 'node_ids': [], 'depends_on': [], 'requirement': {}}])
    for view in (first._engine_journal, first.engine.facade):
        assert {run['id'] for run in view.snapshot()['runs']} == {'one', 'two'}
    with pytest.raises(UnauthorizedError):
        first.engine.facade.status('other')
    with pytest.raises(UnauthorizedError):
        first.engine.facade.status('separate')
    assert first.engine.facade.status('one')['id'] == 'one'
    assert {e['run_id'] for e in first._engine_journal.page(
        principal='bob', workspace_id=other.engine.workspace_id).events} == {'one', 'two'}
    client = PoolClient(server.address, 'test-token')
    client.open_session(root, principal='alice')
    page = {'cursor': 0, 'has_more': True}
    seen = []
    while page['has_more']:
        after = page['cursor']
        page = client.request('events.page', {'workspace': str(root), 'limit': 1, 'after': after})
        assert page['cursor'] > after and len(page['events']) == 1
        seen.append(page['events'][0]['run_id'])
    assert set(seen) == {'one', 'two'}
    for key in ('one', 'other', 'separate'):
        events = client.request('events.page', {'workspace': str(root), 'run_id': key})['events']
        assert {row['run_id'] for row in events} == ({'one'} if key == 'one' else set())


def test_compact_plan_cancellation_checks_owner_and_acknowledges_retries(pool, tmp_path):
    from operonsi.pool_service import PoolClientError

    service, server, root, second = pool
    first = service.resolve(root)
    other = service.add_workspace(make_workspace(tmp_path / 'other'), principal='alice')
    store = service.engine.store
    key = 'plan-to-stop'
    store.claim_submission(
        principal='alice', key=key, digest='b' * 64, operation='plan',
        run={'id': key, 'workspace_id': first.engine.workspace_id, 'project': 'default',
             'plan_key': key, 'plan_digest': 'b' * 64,
             'plan': {'execution': {'invocation_binding': {'archived': True}}}},
        units=[{'unit_id': 'unit', 'node_ids': [], 'depends_on': [], 'requirement': {}}])
    before = store.run(key)
    for workspace, user in ((second, 'bob'), (other.root, 'alice')):
        peer = PoolClient(server.address, 'test-token')
        peer.open_session(workspace, principal=user)
        for method in (peer.plan_details, peer.cancel_plan):
            with pytest.raises(PoolClientError) as failure:
                method(workspace, key)
            assert failure.value.code == 'unauthorized'
    assert store.run(key) == before
    client = PoolClient(server.address, 'test-token')
    client.open_session(root, principal='alice')
    assert not client.plan_details(root, key)['cancel_requested']
    with ThreadPoolExecutor(max_workers=4) as workers:
        accepted = list(workers.map(lambda _: client.cancel_plan(root, key), range(4)))
    assert all(value == accepted[0] and value['cancel_requested'] for value in accepted)
    assert accepted[0]['state'] == 'queued'
    assert int(accepted[0]['revision']) == before['revision'] + 1
    assert store.run(key)['cancel_requested'] and not store.attempts(key)
    assert not (first.directory / 'invocations').exists()
    events = store.events_after(0, run_id=key, kinds=['run_cancel_requested'])['events']
    assert len(events) == 1
    terminal = store.mark_cancel_stopped(key)
    assert client.cancel_plan(root, key)['state'] == 'cancelled'
    assert store.run(key) == terminal


def test_pool_does_not_mix_two_generations_of_an_archived_job(pool, monkeypatch):
    service, _, root, _ = pool
    job = _historical_job(service, root, 'alice', 'replaced')
    space = service.resolve(root)
    path = space.jobs_dir / job['id'] / 'job.json'
    require = space.require

    def replace_after_read(key):
        observed = require(key)
        path.write_text(json.dumps({**job, 'principal': 'bob', 'name': 'other-archive'}), encoding='utf-8')
        return observed

    monkeypatch.setattr(space, 'require', replace_after_read)
    value = service.details(root, job['id'], principal='alice')
    assert (value['principal'], value['name']) == ('alice', job['name'])


def test_transport_reclaims_only_verified_exited_owners_without_a_coordinator(pool):
    import subprocess
    import sys
    from operonsi.engine.transport import transport_admission

    service, _, root, _ = pool
    engine = service.engine
    pool_id = engine.spec.pool_id
    store = engine.store
    transport = transport_admission(service.resolve(root))
    size = transport.capacity // 4
    live = dict(owner_identity(), boot_id='rounded-differently')
    incomplete = dict(owner_identity(), created=None)
    dead = json.loads(subprocess.check_output([sys.executable, '-B', '-c',
        'import json; from operonsi.engine.facade import owner_identity; print(json.dumps(owner_identity()))'],
        cwd=ROOT, text=True, timeout=30))
    foreign = dict(dead, host='another-host')
    owners = {'gone': dead, 'live': live, 'incomplete': incomplete, 'foreign': foreign}
    for key, who in owners.items():
        assert store.transport_lease(pool_id=pool_id, lease_id=key, owner=who, size=size)
    try:
        assert transport.reserve('another', {'kind': 'transport', 'reserved_bytes': size})
        assert store.lease_by_id('gone')['state'] == 'released'
        assert all(store.lease_by_id(key)['state'] == 'granted' for key in ('live', 'incomplete', 'foreign'))
        assert engine.resources.snapshot().transport == 4 * size
        assert store.coordinator(pool_id) is None
    finally:
        transport.release('another')
        for key, who in owners.items():
            store.transport_lease(pool_id=pool_id, lease_id=key, owner=who, release=True)
    assert not engine.resources.snapshot().active


def test_local_cancel_rechecks_the_archived_owner_before_any_write(pool, monkeypatch):
    from src.web.service import GraphError

    service, _, root, _ = pool
    space = service.resolve(root)
    path = space.jobs_dir / 'standalone' / 'job.json'
    path.parent.mkdir()
    job = {'id': 'standalone', 'status': 'queued', 'created_at': '2026-01-01', 'principal': 'alice'}
    path.write_text(json.dumps(job), encoding='utf-8')
    replacement = {**job, 'principal': 'bob'}
    require = space.require

    def replace_after_read(key):
        observed = require(key)
        path.write_text(json.dumps(replacement), encoding='utf-8')
        return observed

    monkeypatch.setattr(space, 'require', replace_after_read)
    with pytest.raises(GraphError):
        service.cancel(root, job['id'], principal='alice')
    assert json.loads(path.read_bytes()) == replacement
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize('mismatch', ['invocation', 'standalone'])
def test_archive_cannot_cancel_a_different_type_of_record_under_the_same_id(pool, mismatch):
    service, _, root, _ = pool
    space = service.resolve(root)
    key = 'collision'
    job = _historical_job(service, root, 'alice', key)
    path = space.jobs_dir / key / 'job.json'
    store = service.engine.store
    if mismatch == 'standalone':
        job.pop('scheduling')
        path.write_text(json.dumps(job), encoding='utf-8')
    else:
        plan = {'execution': {'invocation_binding': {'archived': True}}}
        with store.transaction():
            store.connection.execute('UPDATE runs SET plan_json=? WHERE id=?', (json.dumps(plan), key))
    original = path.read_bytes()
    before = store.run(key)
    for method in (service.details, service.run_status, service.cancel):
        with pytest.raises(PoolError, match='different'):
            method(root, key, principal='alice')
    assert store.run(key) == before and not store.attempts(key)
    assert path.read_bytes() == original

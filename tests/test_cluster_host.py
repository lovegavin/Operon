"""Real local host-store/pool tests; not the two-compute-host K09 gate."""
import pytest

from operonsi.engine.state import StateStore
from operonsi.engine.contracts import StaleAttemptError
from operonsi.pool_service import PoolClient, PoolClientError, PoolControlServer
from test_pool_service import pool, graph_for


def test_controller_epoch_survives_host_store_restart(tmp_path):
    path = tmp_path / 'host.sqlite3'
    identity = dict(controller_id='configured', principal='alice', request_key='key')
    with StateStore(path) as store:
        assert store.cluster_request(**identity, epoch=7) is None
    with StateStore(path) as store:
        with pytest.raises(StaleAttemptError, match='epoch'):
            store.cluster_request(**identity, epoch=6)
        assert store.cluster_request(**identity, epoch=8) is None


def test_epoch_is_rechecked_at_actual_submit_and_cancel_mutation(tmp_path):
    with StateStore(tmp_path / 'host.sqlite3') as store:
        store.cluster_request(controller_id='configured', epoch=8, principal='alice', request_key='key')
        with store.controller_guard('configured', 7):
            with pytest.raises(StaleAttemptError):
                store.claim_submission(principal='alice', key='key', digest='digest', operation='job',
                    run={'id': 'run', 'plan': {}}, units=[])
        with store.controller_guard('configured', 7, run_id='run', cancel=True):
            with pytest.raises(StaleAttemptError): store.request_cancel('run')


def envelope(workspace, **changes):
    return {'controller_id': 'configured', 'controller_epoch': 4, 'request_key': 'cluster-key',
            'command_id': 'command', 'cluster_run_id': 'cluster-run', 'cluster_unit_id': 'unit',
            'cluster_attempt_id': 'attempt', 'workspace': str(workspace), 'principal': 'alice', **changes}


def test_host_rejects_submissions_before_validation_or_claim_and_preserves_history(pool):
    from operonsi.documents import CommandError
    service, _, workspace, _ = pool
    server = PoolControlServer(service, token='cluster-token', controller_id='configured').start()
    client = PoolClient(server.address, 'cluster-token', capabilities=server.capabilities())
    try:
        assert 'cluster.controller_fence.v1' in client.capabilities
        assert not {'execution.invocation.v1', 'cluster.invocation.v1',
                    'cluster.same_host_artifacts.v1'}.intersection(client.capabilities)
        control = envelope(workspace)
        store = service.engine.store
        identity = dict(controller_id='configured', epoch=4, principal='alice', request_key='cluster-key')
        for method, extra in [('cluster.submit', {'graph': graph_for(workspace).model_dump(mode='json')}),
                              ('cluster.plan.submit', {'plan': {}}),
                              ('cluster.plan.submit', {'preparation': {}})]:
            params = {**control, **extra}
            with pytest.raises(CommandError) as blocked:
                server.cluster_endpoint.dispatch(method, params)
            assert blocked.value.code == 'capsule_required'
            with pytest.raises(PoolClientError) as rejected:
                client.request(method, params)
            assert rejected.value.code == 'capsule_required'
        assert store.cluster_request(**identity) is None
        history = {k: v for k, v in control.items() if k not in ('controller_id', 'controller_epoch')}
        created, receipt = store.claim_cluster_request(**identity, digest='a' * 64, envelope=history)
        assert created
        assert client.request('cluster.lookup', control)['phase'] == 'submission_unknown'
        with pytest.raises(PoolClientError) as foreign:
            client.request('cluster.cancel', {**control, 'host_run_id': 'unrelated'})
        assert foreign.value.code == 'unauthorized'
        with pytest.raises(PoolClientError) as stale:
            client.request('cluster.lookup', envelope(workspace, controller_epoch=3))
        assert stale.value.code == 'stale_controller_epoch'
        assert store.cluster_request(**identity) == receipt
        assert not service.resolve(workspace).jobs and not store.list_runs()
    finally:
        server.close()


def test_controller_identity_is_bound_to_authenticated_endpoint(pool):
    service, old_server, workspace, _ = pool
    assert 'cluster.controller_fence.v1' not in old_server.capabilities()
    server = PoolControlServer(service, token='cluster-token', controller_id='configured').start()
    try:
        client = PoolClient(server.address, 'cluster-token')
        with pytest.raises(PoolClientError) as error:
            client.request('cluster.lookup', envelope(workspace, controller_id='forged'))
        assert error.value.code == 'unauthorized'
        with pytest.raises(PoolClientError):
            PoolClient(server.address, 'wrong').request('cluster.lookup', envelope(workspace))
    finally:
        server.close()


def test_lookup_missing_key_never_creates_host_request_or_job(pool):
    service, _, workspace, _ = pool
    server = PoolControlServer(service, token='cluster-token', controller_id='configured').start()
    try:
        before = set(service.resolve(workspace).jobs_dir.iterdir())
        client = PoolClient(server.address, 'cluster-token', capabilities=server.capabilities())
        value = client.request('cluster.lookup', envelope(workspace))
        assert value['found'] is False
        assert set(service.resolve(workspace).jobs_dir.iterdir()) == before
        with service.engine.store.lock:
            assert service.engine.store.connection.execute('SELECT COUNT(*) FROM cluster_requests').fetchone()[0] == 0
    finally:
        server.close()

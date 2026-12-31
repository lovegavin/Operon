"""Ordinary workspace history remains accessible after the admission change."""
import pytest

from operonsi.application import Application
from operonsi.documents import CommandError
from operonsi.pool_service import PoolControlServer, PoolService
from src.web.operator_catalog import catalog_from_descriptors
from src.web.service import Settings
from test_pool_service import _historical_job, graph_for

MIB = 1024 ** 2


def test_application_task_entry_uses_pool_and_has_no_local_allocator(tmp_path, monkeypatch):
    workspace = tmp_path / 'workspace'; workspace.mkdir()
    (workspace / 'input.csv').write_text('a,b\n1,2\n3,4\n', encoding='utf-8')
    code = tmp_path / 'code'
    code.mkdir()
    gate = tmp_path / 'environment-gate.json'
    monkeypatch.setenv('OPERONSI_ENVIRONMENT_GATE', str(gate))
    pool = PoolService(root=tmp_path / 'pool', admission_dir=tmp_path / 'admission',
                       workspaces=[{'root': workspace, 'principal': 'alice'}],
                       code_root=code, capacity_bytes=256 * MIB, cpu_threads=4,
                       environment_gate=gate)
    server = PoolControlServer(pool, token='unified-token', port=0).start()
    app = None
    try:
        settings = Settings(workspace, workspace / '.studio', workspace / 'frontend',
                            testing=True, code_root=code,
                            pool_address=f'127.0.0.1:{server.address[1]}',
                            pool_token='unified-token', pool_principal='alice')
        app = Application(settings, catalog_from_descriptors())
        assert app.service.admission is None
        assert app.service.engine is None
        assert app.service.scheduler is None
        with pytest.raises(CommandError) as rejected:
            app.jobs.launch(graph_for(workspace))
        assert rejected.value.code == 'capsule_required'
        for _ in range(2):
            with pytest.raises(CommandError) as rejected:
                app.jobs.submit({'graph': graph_for(workspace).model_dump(mode='json'),
                                 'request_id': 'unified-stable-request'})
            assert rejected.value.code == 'capsule_required'
        assert app.service.pool_session_id is None
        assert not pool.engine.store.list_runs() and not list(app.service.jobs_dir.iterdir())
        for key in ('retained', 'other'):
            _historical_job(pool, workspace, 'alice', key)
        resources = app.service.resources()
        assert resources['engine']['mode'] == 'pool' and not resources['pool']['coordinator']['running']
        assert app.jobs.details('retained')['status'] == 'queued'
        assert app.jobs.cancel('retained')['cancel_requested']
        assert app.jobs.cancel('retained')['cancel_requested']
        events = app.events(0, limit=50, run_id='retained')
        assert events['available'] and {e['run_id'] for e in events['events']} == {'retained'}
        assert sum(e['kind'] == 'run_cancel_requested' for e in events['events']) == 1
        assert not pool.engine.store.run('other')['cancel_requested']
        assert not any(pool.engine.store.attempts(key) for key in ('retained', 'other'))
        pool.engine.store.mark_cancel_stopped('retained')
        assert app.jobs.details('retained')['status'] == 'cancelled'
        assert app.jobs.details('other')['status'] == 'queued'
        assert not pool.engine.resources.snapshot().active
    finally:
        if app is not None:
            app.shutdown()
        server.close()
        pool.shutdown()


def test_unavailable_pool_returns_explicit_error_without_local_job(tmp_path):
    workspace = tmp_path / 'workspace'; workspace.mkdir()
    (workspace / 'input.csv').write_text('a,b\n1,2\n', encoding='utf-8')
    code = tmp_path / 'code'; (code / 'scripts').mkdir(parents=True)
    (code / 'scripts/run.py').write_text('print("should not run")\n', encoding='utf-8')
    app = Application(Settings(workspace, workspace / '.studio', workspace / 'frontend',
                               testing=True, code_root=code,
                               pool_address='127.0.0.1:1', pool_token='missing',
                               pool_principal='alice'),
                      catalog_from_descriptors())
    try:
        with pytest.raises(CommandError) as error:
            app.jobs._launch(graph_for(workspace), validated=True)
        assert error.value.code == 'capsule_required'
        assert not app.service.pool_session_id
        state = app.engine_status()
        assert state['mode'] == 'pool' and not state['available'] and state['error']
        assert app.service.jobs == {}
        assert list((workspace / '.studio/jobs').glob('*/job.json')) == []
    finally:
        app.shutdown()

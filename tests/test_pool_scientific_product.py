"""Test the boundary between historical transfers and docs/protocol/capsule-run.md."""
import ast
import json
from pathlib import Path

import pytest

from operonsi.application import Application
from operonsi.developer import scaffold, build
from operonsi.pool_service import PoolService, PoolControlServer
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]
CACHE = {'deterministic': True, 'stochastic': False, 'side_effects': 'none'}


def cached_package(root, name, reader=False):
    project = root / name
    scaffold(project, template='reader' if reader else 'operator')
    source = project / name / '__init__.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    declaration = next(n for n in cls.body if isinstance(n, ast.Assign)
                       and any(isinstance(t, ast.Name) and t.id == 'definition' for t in n.targets))
    value = ast.literal_eval(declaration.value)
    value['resources']['cache'] = CACHE
    declaration.value = ast.parse(repr(value), mode='eval').body
    source.write_text(ast.unparse(tree), encoding='utf-8')
    return build(project)['wheels'][0]


def test_installed_cache_declarations_survive_a_registry_reload(tmp_path):
    from operonsi.plugins import PluginManager

    registry = tmp_path / 'workspace' / '.studio'
    for name, reader in [('cache_reader', True), ('cache_scale', False)]:
        PluginManager(registry).install(cached_package(tmp_path, name, reader))
    entries = {entry['id']: entry for entry in PluginManager(registry).state()['descriptors']}
    for name in ('example.cache_reader', 'example.cache_scale'):
        assert entries[name]['resources']['cache'] == CACHE


@pytest.mark.parametrize('mode', ['grouped', 'named', 'publish_error'])
def test_pooled_workspace_runs_only_the_frozen_capsule(tmp_path, monkeypatch, mode):
    from operonsi import analysis, analysis_queue
    from operonsi.accounts import Accounts
    from operonsi.analysis_queue import LocalQueue, work_once
    from operonsi.capsules import interpreter
    from operonsi.documents import CommandError

    workspace = tmp_path / 'workspace'
    accounts = Accounts(workspace / 'data', workspace / 'secrets')
    queue = LocalQueue(accounts, accounts.create('test')['account'])
    ws = queue.workspace
    pool = PoolService(root=tmp_path / 'pool', admission_dir=tmp_path / 'admission',
                       workspaces=[{'root': workspace, 'principal': 'test'}], code_root=ROOT,
                       capacity_bytes=2 * 1024**3, cpu_threads=4)
    server = PoolControlServer(pool, token='test-only', port=0).start()
    app = None
    try:
        app = Application(Settings(workspace, workspace / '.studio', ROOT / 'frontend/dist',
                                   code_root=ROOT, testing=True,
                                   pool_address=f'127.0.0.1:{server.address[1]}',
                                   pool_token='test-only', pool_principal='test'))
        assert app.service.admission is None
        assert app.service.resources()['capacity_bytes'] == pool.engine.resources.snapshot().capacity
        graph = analysis.discover()['example']['graph']
        if mode == 'named':
            graph['outputs'] = {'by_region': 'grouped.groups', 'plot': 'chart.svg', 'text': 'summary.report'}
        with pytest.raises(CommandError) as exc:
            app.jobs.submit({'graph': graph, 'request_id': 'science-1'})
        assert exc.value.code == 'capsule_required'
        revision = ws.save(json.dumps(graph))['revision']
        csv = 'group,value\nA,1\nB,4\nA,3\n'
        capsule = ws.build(revision, json.dumps({'csv': csv}))['capsule_id']
        changed = ws.build(revision, json.dumps({'csv': csv.replace('A,1', 'A,9')}))['capsule_id']
        assert changed != capsule
        plan = ws.capsules / capsule / 'plan.json'
        frozen = plan.read_bytes()
        monkeypatch.setattr(analysis, 'TABLES', tmp_path / 'removed')
        caches = []
        execute = interpreter.execute

        def observe(graph, raw, operators, cache_parent, **options):
            assert not cache_parent.exists() and cache_parent not in caches
            caches.append(cache_parent)
            return execute(graph, raw, operators, cache_parent, **options)

        monkeypatch.setattr(interpreter, 'execute', observe)
        first = queue.submit(capsule, 'science-1')
        run = first['run_id']
        assert queue.submit(capsule, 'science-1') == first
        if mode == 'publish_error':
            publish = analysis_queue._publish

            def fail_once(path, obj):
                if path == ws.capsules / capsule / 'runs' / (run + '.json'):
                    raise OSError('injected result publication failure')
                return publish(path, obj)

            with monkeypatch.context() as patch:
                patch.setattr(analysis_queue, '_publish', fail_once)
                with pytest.raises(analysis.AnalysisError) as error:
                    work_once(accounts)
                assert error.value.code == 'storage_error'
                assert queue.status(run)['state'] == 'started'
            assert work_once(accounts)
            assert queue.submit(capsule, 'science-1') == {**first, 'state': 'failed'}
            with pytest.raises(analysis.AnalysisError) as error:
                ws.export(capsule, run)
            assert error.value.code == 'worker_interrupted'
        else:
            assert work_once(accounts)
            assert queue.submit(capsule, 'science-1') == {**first, 'state': 'succeeded'}
        assert not work_once(accounts) and caches == [ws.base / 'cache' / run]
        second = queue.submit(capsule, 'science-2')['run_id']
        third = queue.submit(changed, 'science-3')['run_id']
        assert len({run, second, third}) == 3
        assert work_once(accounts) and work_once(accounts) and not work_once(accounts)
        assert caches == [ws.base / 'cache' / key for key in (run, second, third)]
        assert not any(path.exists() for path in caches)
        assert plan.read_bytes() == frozen
        row = ws.result(capsule, second)
        assert len(row['steps']) == 3 and row['status'] == 'succeeded'
        name = 'by_region' if mode == 'named' else 'groups'
        assert row['result'][name] == [{'group': 'A', 'count': 2, 'sum': 4, 'mean': 2},
                                      {'group': 'B', 'count': 1, 'sum': 4, 'mean': 4}]
        assert ws.result(changed, third)['result'][name][0]['mean'] == 6
        fmt = 'json' if mode == 'named' else None
        files = ws.export(capsule, second, fmt)['files']
        if mode == 'named':
            assert json.loads(files['outputs.json']['content']) == row['result']
        else:
            assert set(files) == {'groups.json', 'chart.svg', 'report.txt'}
            assert json.loads(files['groups.json']['content']) == row['result'][name]
            assert files['chart.svg']['content'] == row['result']['chart']
            assert files['report.txt']['content'] == row['result']['report']
        if mode != 'publish_error':
            assert ws.export(capsule, run, fmt)['files'] == files
        assert not pool.engine.store.list_runs() and not pool.resolve(workspace).jobs
        assert not pool.engine.resources.snapshot().active
    finally:
        if app:
            app.shutdown()
        server.close()
        pool.shutdown()


def test_cache_declaration_is_strict_and_optional():
    from operonsi_sdk.protocol import CacheContract
    with pytest.raises(ValueError):
        CacheContract.model_validate({**CACHE, 'deterministic': 'yes'})
    with pytest.raises(ValueError):
        CacheContract.model_validate({**CACHE, 'stochastic': True})


@pytest.mark.parametrize('resource', [{'external_tools': ['bwa']}, {'r': {}}, {'environment': 'other'}])
def test_external_environments_are_not_assumed_cache_verified(resource):
    from types import SimpleNamespace
    from operonsi.engine.cache_environment import fingerprint
    state = {'descriptors': [{'id': 'op', 'resources': resource}]}
    service = SimpleNamespace(pool_remote=False, plugins=SimpleNamespace(snapshot=lambda graph: state))
    result = fingerprint(service, SimpleNamespace(plugin_lock={'op': {}}))
    assert result == {'verified': False, 'error': 'isolated-or-external-environment-unverified'}


def test_studio_bootstrap_uses_pool_capacity(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from src.web.api import create_app
    monkeypatch.setenv('OPERONSI_ENVIRONMENT_GATE', str(tmp_path / 'gate.json'))
    workspace = tmp_path / 'workspace'
    pool = PoolService(root=tmp_path / 'pool', admission_dir=tmp_path / 'admission',
                       workspaces=[{'root': workspace, 'principal': 'test'}], code_root=ROOT,
                       capacity_bytes=1024**3, cpu_threads=2)
    server = PoolControlServer(pool, token='test-only', port=0).start()
    try:
        app = create_app(Settings(workspace, workspace / '.studio', ROOT / 'frontend/dist',
                                  code_root=ROOT, testing=True,
                                  pool_address=f'127.0.0.1:{server.address[1]}',
                                  pool_token='test-only', pool_principal='test'))
        with TestClient(app) as client:
            data = client.get('/api/bootstrap').json()
            assert data['automatic_memory_budget_bytes'] == pool.engine.resources.snapshot().capacity
            assert app.state.service.admission is None
    finally:
        server.close()
        pool.shutdown()


def test_transfer_bytes_share_the_worker_pool(tmp_path):
    from operonsi.engine.transport import transport_admission
    pool = PoolService(root=tmp_path / 'pool', admission_dir=tmp_path / 'admission',
                       workspaces=[{'root': tmp_path / 'workspace', 'principal': 'test'}],
                       code_root=ROOT, capacity_bytes=1024**3, cpu_threads=2)
    try:
        service = pool.resolve(tmp_path / 'workspace')
        transport = transport_admission(service)
        before = pool.engine.resources.snapshot()
        amount = 6 * 1024**2
        allocation = {'kind': 'transport', 'cpu_threads': 0, 'reserved_bytes': amount}
        assert transport.reserve('upload-a', allocation)
        assert transport.reserve('upload-a', allocation)  # same request is not charged twice
        held = pool.engine.resources.snapshot()
        assert held.used.ram - before.used.ram == amount
        assert held.transport - before.transport == amount
        transport.release('upload-a')
        transport.release('upload-a')
        assert pool.engine.resources.snapshot().used.ram == before.used.ram
    finally:
        pool.shutdown()

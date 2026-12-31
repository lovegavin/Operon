"""Retire only the confirmed pool. Do not discard a live gateway or history."""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from operonsi import managed_pool
from operonsi.remote import server as remote_server
from src.web import remote_service


def pool_root(tmp_path: Path) -> Path:
    root = tmp_path / 'managed-pool'
    root.mkdir(parents=True, exist_ok=True)
    return root


def instance(root, *, pid=4242, created=123.0):
    record = {'owner': {'pid': pid, 'created': created, 'service_id': 'viewer'},
              'managed': True, 'implementation': 'fixture', 'address': ['127.0.0.1', 1]}
    (root / 'instance.json').write_text(json.dumps(record), encoding='utf-8')
    return record


@pytest.fixture
def pool(monkeypatch, tmp_path):
    root = pool_root(tmp_path)
    admission = tmp_path / 'admission'
    admission.mkdir()
    monkeypatch.setattr(managed_pool, 'locations', lambda settings=None: (admission, root))

    def unexpected(*args, **kwargs):
        pytest.fail('A stale or unverified identity must not receive a signal')

    monkeypatch.setattr(managed_pool, '_terminate', unexpected)
    return root


def test_stop_pool_without_running_owner_only_removes_stale_discovery(pool, monkeypatch):
    import psutil

    instance(pool, pid=psutil.Process().pid, created=psutil.Process().create_time() - 10)
    sentinels = {pool / name: name.encode() for name in ('workspaces.json', 'history.bin', 'pool.log')}
    for path, content in sentinels.items():
        path.write_bytes(content)
    assert not managed_pool.inspect_pool()['running']
    result = managed_pool.stop_pool()
    assert result['stopped'] and not result['forced']
    assert not (pool / 'instance.json').exists()
    assert all(path.read_bytes() == data for path, data in sentinels.items())


def test_stop_pool_busy_never_interrupts_gateway_or_drops_its_files(pool, monkeypatch):
    calls = []
    record = instance(pool)
    monkeypatch.setattr(managed_pool, '_alive', lambda value: value == record)
    monkeypatch.setattr(managed_pool, '_stop_gateway_quiet', lambda directory: calls.append(directory))

    class Client:
        def request(self, method, *args, **kwargs):
            assert method == 'pool.retire'
            raise managed_pool.PoolClientError('tasks active', code='pool_busy')

    monkeypatch.setattr(managed_pool, '_client', lambda *a, **kw: Client())
    with pytest.raises(managed_pool.PoolClientError) as failure:
        managed_pool.stop_pool()
    assert failure.value.code == 'pool_busy'
    assert not calls and json.loads((pool / 'instance.json').read_bytes()) == record


@pytest.mark.parametrize('force', [False, True])
def test_detached_coordinator_is_never_the_target_of_a_viewer_stop(pool, tmp_path, monkeypatch, force):
    import psutil

    process = psutil.Process()
    path = tmp_path / 'admission' / 'resources.json'
    state = {'clients': {}, 'reservations': {}, 'coordinator': {
        'owner': {'pid': process.pid, 'created': process.create_time(), 'service_id': 'external'}}}
    path.write_text(json.dumps(state), encoding='utf-8')
    instance(pool, pid=process.pid, created=process.create_time() - 1)
    original = path.read_bytes()
    assert managed_pool.inspect_pool()['stale']
    with pytest.raises(managed_pool.PoolClientError) as failure:
        managed_pool.stop_pool(force=force)
    assert failure.value.code == 'pool_busy'
    assert path.read_bytes() == original and (pool / 'instance.json').exists()


@pytest.mark.parametrize('force', [False, True])
def test_failed_gateway_stop_preserves_unverified_gateway_and_workspaces(pool, monkeypatch, force):
    marker = pool / 'gateway.json'
    marker.write_text('{"pid":123}', encoding='utf-8')
    monkeypatch.setattr(managed_pool, '_stop_gateway_quiet',
                        lambda _: {'running': True, 'stopped': False, 'unverified': True})
    with pytest.raises(managed_pool.PoolClientError) as failure:
        managed_pool.stop_pool(force=force)
    assert failure.value.code == 'pool_busy'
    assert marker.read_bytes() == b'{"pid":123}'


def test_force_cannot_report_success_while_the_confirmed_pool_is_still_alive(pool, monkeypatch):
    record = instance(pool)
    attempts = []
    monkeypatch.setattr(managed_pool, '_alive', lambda value: value == record)
    monkeypatch.setattr(managed_pool, '_terminate', lambda *args: attempts.append(args) or False)
    monkeypatch.setattr(managed_pool, '_stop_gateway_quiet',
                        lambda _: pytest.fail('pool has not exited'))

    class Server:
        def request(self, *args, **kwargs):
            raise managed_pool.PoolClientError('tasks active', code='pool_busy')

    monkeypatch.setattr(managed_pool, '_client', lambda *a, **kw: Server())
    with pytest.raises(managed_pool.PoolClientError) as failure:
        managed_pool.stop_pool(force=True)
    assert failure.value.code == 'pool_busy' and len(attempts) == 1
    assert json.loads((pool / 'instance.json').read_bytes()) == record


def test_force_rechecks_owner_before_acting_on_a_new_discovery_record(pool, monkeypatch):
    first = instance(pool)
    updated = []

    class Server:
        def request(self, *args, **kwargs):
            updated.append(instance(pool, created=456.0))
            raise managed_pool.PoolClientError('tasks active', code='pool_busy')

    monkeypatch.setattr(managed_pool, '_alive', lambda value: bool(value))
    monkeypatch.setattr(managed_pool, '_client', lambda *a, **kw: Server())
    with pytest.raises(managed_pool.PoolClientError) as failure:
        managed_pool.stop_pool(force=True)
    assert failure.value.code == 'pool_busy'
    assert updated and updated[0] != first
    assert json.loads((pool / 'instance.json').read_bytes()) == updated[0]


def test_remote_pool_stop_reports_busy_and_success(monkeypatch):
    class Service:
        pass

    monkeypatch.setattr(managed_pool, 'stop_pool',
                        lambda force=False, settings=None: (_ for _ in ()).throw(
                            managed_pool.PoolClientError('active', code='pool_busy')))
    busy = remote_server.pool_stop(Service(), {'force': False})
    assert busy['stopped'] is False and busy['busy'] is True and 'active' in busy['error']

    monkeypatch.setattr(managed_pool, 'stop_pool',
                        lambda force=False, settings=None: {'stopped': True, 'forced': bool(force)})
    ok = remote_server.pool_stop(Service(), {'force': True})
    assert ok == {'stopped': True, 'forced': True}


def test_remote_manager_pool_stop_clears_cache():
    manager = object.__new__(remote_service.RemoteManager)
    manager.lock = threading.RLock()
    manager.pools = {'srv': (0.0, {'available': True})}
    calls = []
    manager.call = lambda key, method, params=None: calls.append((key, method, params)) or {'stopped': True}
    assert manager.pool_stop('srv', force=True) == {'stopped': True}
    assert calls == [('srv', 'pool_stop', {'force': True})]
    assert manager.pools == {}
    assert manager.pool_stop('srv', force='false') == {'stopped': True}
    assert calls[-1] == ('srv', 'pool_stop', {'force': False})


def test_mcp_does_not_advertise_retired_pool_controls():
    from operonsi import mcp_server

    names = {tool.name for tool in mcp_server.tool_definitions()}
    assert 'analysis__status' in names
    for name in ('operonsi_pool_status', 'operonsi_pool_stop', 'operonsi_remote_pool_stop',
                 'pool__status', 'pool__stop', 'remote__pool_stop'):
        assert name not in names


@pytest.mark.parametrize('owner', [None, {}, {'pid': True, 'created': 10},
                                   {'pid': 2, 'created': 0}, {'pid': 200, 'created': 'unknown'}])
def test_unknown_identity_does_not_authorize_cleanup(pool, owner):
    path = pool / 'instance.json'
    path.write_text(json.dumps({'owner': owner}), encoding='utf-8')
    content = path.read_bytes()
    with pytest.raises(managed_pool.PoolClientError) as failure:
        managed_pool.stop_pool(force=True)
    assert failure.value.code == 'pool_busy'
    assert path.read_bytes() == content


@pytest.mark.parametrize('different', [
    'time', 'host', 'application', 'root', 'admission', 'launcher', 'after-wait',
    'installer', 'implementation', 'python', 'changed-announcement',
])
def test_force_never_signals_an_unrelated_process(monkeypatch, tmp_path, different):
    import psutil
    import socket
    import sys

    signals = []
    root = pool_root(tmp_path)
    admission = tmp_path / 'admission'
    record = instance(root)
    code = Path(managed_pool.__file__).resolve().parents[1]
    if different != 'implementation':
        record['implementation'] = managed_pool.implementation(str(code))
    owner = record['owner']
    owner['host'] = 'other-host' if different == 'host' else socket.gethostname()
    path = root / 'instance.json'
    path.write_text(json.dumps(record), encoding='utf-8')
    args = [sys.executable, '-m', 'operonsi.managed_pool', '--root', str(root),
            '--admission', str(admission), '--code-root', str(code)]
    if different == 'installer':
        args[8] = str(tmp_path / 'other-installation')
    elif different == 'implementation':
        assert record['implementation'] != managed_pool.implementation(str(code))
    elif different == 'python':
        args[0] = str(tmp_path / 'other-python')
    elif different == 'changed-announcement':
        path.write_text(json.dumps({**record, 'managed': False}), encoding='utf-8')
    elif different == 'application':
        args[2] = 'other'
    elif different == 'root':
        args[4] = str(tmp_path / 'other-pool')
    elif different == 'admission':
        args[6] = str(tmp_path / 'other-admission')
    elif different == 'launcher':
        args.insert(3, '--start')

    class Process:
        def create_time(self):
            return owner['created'] + (different == 'time')

        def cmdline(self):
            return args

        def terminate(self):
            signals.append('terminate')

        def wait(self, timeout):
            instance(root, created=999)
            raise psutil.TimeoutExpired(timeout)

        def kill(self):
            pytest.fail('Forced a replacement process')

    monkeypatch.setattr(psutil, 'Process', lambda pid: Process())
    assert not managed_pool._terminate(record, root, admission)
    assert signals == (['terminate'] if different == 'after-wait' else [])


def test_local_and_remote_controls_keep_the_selected_pool_and_only_forward_true(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from operonsi.bridge import Bridge
    from src.web.pool_api import mount_pool
    from src.web.remote_api import mount_remote

    app = FastAPI()
    settings = SimpleNamespace(admission_dir=tmp_path / 'chosen')
    calls = []

    def stop(key=None, *, force=False, settings=None):
        calls.append((key, force, settings))
        return {'stopped': True}

    service = SimpleNamespace(directory=tmp_path, settings=settings, remotes=SimpleNamespace(pool_stop=stop))
    monkeypatch.setattr(managed_pool, 'stop_pool', stop)
    mount_pool(app, service)
    mount_remote(app, service)
    Bridge(app, service, 'temporary')
    with TestClient(app) as client:
        for prefix in ('/api', '/api/agent'):
            for suffix, target in (('/pool/stop', None), ('/remote/node/pool/stop', 'node')):
                for flag in ('false', 'true', 1, False, True):
                    reply = client.post(prefix + suffix, headers={'x-studio-token': 'temporary'},
                                        json={'force': flag})
                    assert reply.status_code == 200
                    assert calls.pop() == (target, flag is True, None if target else settings)
        assert client.post('/api/agent/pool/stop', json={'force': True}).status_code == 403
    assert not calls


@pytest.mark.parametrize('owner', [{'pid': 123}, {'pid': 123, 'created': 0}, {}])
def test_unverified_admission_owner_cannot_be_reported_stopped(pool, tmp_path, owner):
    path = tmp_path / 'admission' / 'resources.json'
    state = {'clients': {}, 'reservations': {}, 'coordinator': {'owner': owner}}
    path.write_text(json.dumps(state), encoding='utf-8')
    original = path.read_bytes()
    with pytest.raises(managed_pool.PoolClientError) as failure:
        managed_pool.stop_pool(force=True)
    assert failure.value.code == 'pool_busy' and path.read_bytes() == original


@pytest.mark.parametrize('filename,raw', [
    ('resources.json', b'[]'), ('resources.json', b'null'), ('resources.json', b'false'),
    ('instance.json', b'null'), ('gateway.json', b'{'), ('gateway.json', b'null'),
    ('gateway.json', b'{}'), ('gateway.json', b'{"pid":0}'),
])
def test_incomplete_records_are_never_evidence_of_a_confirmed_stop(pool, tmp_path, filename, raw):
    path = (tmp_path / 'admission' if filename == 'resources.json' else pool) / filename
    path.write_bytes(raw)
    with pytest.raises(managed_pool.PoolClientError) as failure:
        managed_pool.stop_pool(force=True)
    assert failure.value.code == 'pool_busy'
    assert path.read_bytes() == raw


def test_local_cli_stop_uses_the_same_confirmed_retirement(monkeypatch):
    from types import SimpleNamespace
    from operonsi import cli, gateway

    monkeypatch.delenv('OPERONSI_POOL_ADDRESS', raising=False)
    monkeypatch.delenv('OPERONSI_POOL_TOKEN', raising=False)
    monkeypatch.setattr(managed_pool, 'inspect_pool', lambda **kw: {'stale': True, 'running': True})
    monkeypatch.setattr(gateway, 'stop_gateway', lambda **kw: pytest.fail('unconfirmed pool shutdown'))
    expected = {'running': False, 'stopped': True, 'forced': False}
    monkeypatch.setattr(managed_pool, 'stop_pool', lambda: expected)
    args = SimpleNamespace(action='stop', address=None, token=None, gateway_action=None)
    assert cli.execute_pool(args) == expected

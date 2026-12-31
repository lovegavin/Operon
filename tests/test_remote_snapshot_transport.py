"""The snapshot RPC waits for the probe, and the daemon warms it at startup.

Probing every environment imports every declared dependency.  On a loaded host
that legitimately costs minutes, which used to exceed the fixed 90 s read
timeout and surface as ``remote_transport_error`` after dispatch.  The snapshot
methods therefore keep a longer read window, and the daemon probes once at
startup so the first client is served from cache.
"""
import types

import pytest

from operonsi.remote import server


def test_snapshot_methods_get_the_long_read_window():
    assert server.read_timeout('environments') == server._RPC_SLOW_SECONDS
    assert server.read_timeout('environments_log') == server._RPC_SLOW_SECONDS
    assert server.read_timeout('environments_prepare') == server._RPC_SLOW_SECONDS
    assert server.read_timeout('environments_dependency') == server._RPC_SLOW_SECONDS


def test_ordinary_methods_keep_the_short_read_window():
    assert server.read_timeout('handshake') == server._RPC_READ_SECONDS
    assert server.read_timeout(None) == server._RPC_READ_SECONDS


class FakeSocket:
    def __init__(self, *args, **kwargs):
        self.timeout = None

    def settimeout(self, value):
        self.timeout = value

    def connect(self, address):
        return None

    def sendall(self, data):
        return None

    def close(self):
        return None


@pytest.mark.parametrize('method,expected', [
    ('environments', server._RPC_SLOW_SECONDS),
    ('handshake', server._RPC_READ_SECONDS),
])
def test_rpc_sets_the_timeout_by_method(monkeypatch, tmp_path, method, expected):
    created = []

    def factory(*args, **kwargs):
        created.append(FakeSocket())
        return created[-1]

    # The daemon socket is AF_UNIX only; Windows interpreters without that
    # address family still run the other suites, so the module is replaced.
    monkeypatch.setattr(server, 'socket',
                        types.SimpleNamespace(socket=factory, AF_UNIX=1))
    monkeypatch.setattr(server, 'socket_path', lambda workspace: tmp_path / 'daemon.sock')

    def boom(*args, **kwargs):
        raise OSError('send failed')

    monkeypatch.setattr(server, 'send_message', boom)
    with pytest.raises(server.RpcTransportError):
        server.rpc(tmp_path, {'id': 'r1', 'method': method, 'params': {}})
    assert created and created[0].timeout == expected


def test_warm_snapshot_refreshes_the_cache(monkeypatch):
    calls = []

    class Service:
        root = '/srv/workspace'

    monkeypatch.setattr(server, '_refresh_snapshot',
                        lambda service, key: calls.append((service, key)))
    server.warm_snapshot(Service())
    assert calls and calls[0][0].root == '/srv/workspace'
    assert calls[0][1] == '/srv/workspace'


def test_warm_snapshot_never_raises(monkeypatch):
    def boom(service, key):
        raise RuntimeError('probe failed')

    monkeypatch.setattr(server, '_refresh_snapshot', boom)
    server.warm_snapshot(object())  # must not raise during startup


def test_cold_snapshot_answers_before_the_probe_finishes(monkeypatch):
    """A cold cache must not make the client wait for the full probe.

    The probe imports every declared dependency; on a loaded host that
    outlasts the client's read timeout and surfaces as
    ``remote_disconnected`` instead of an environments payload.
    """
    key = '/srv/cold-workspace'
    server._SNAPSHOT_CACHE.pop(key, None)
    started = []

    class Service:
        root = key

    monkeypatch.setattr(server, '_refresh_snapshot',
                        lambda service, name: started.append(name))
    monkeypatch.setattr(server, '_quick_snapshot',
                        lambda service: {'environments':
                                        {'core': {'status': 'missing'}},
                                        'running': {}})
    result = server.environment_snapshot(Service())
    assert result['pending'] is True
    assert result['environments']['core']['status'] == 'missing'
    assert started == [key]
    server._SNAPSHOT_CACHE.pop(key, None)

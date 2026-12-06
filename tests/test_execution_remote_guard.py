"""An unavailable server fails submission instead of leaving a queued job."""
from types import SimpleNamespace

import pytest

from operon.remote.client import RemoteError
from src.web.execution import ExecutionService


class FakeRemotes:
    def __init__(self, connected):
        self.connected = dict(connected)
        self.ensured = []

    def status(self):
        return [{'profile': {'id': key, 'name': key.upper()}, 'connected': value}
                for key, value in self.connected.items()]

    def ensure(self, key):
        self.ensured.append(key)


def plan(*keys):
    return {'units': [{'target': {'kind': 'ssh', 'profile_id': key}} for key in keys]}


def coordinator(remotes):
    instance = object.__new__(ExecutionService)
    instance.service = SimpleNamespace(remotes=remotes)
    return instance


def test_disconnected_remote_is_rejected_before_any_job_is_recorded():
    remotes = FakeRemotes({'p1': False})
    with pytest.raises(RemoteError) as info:
        coordinator(remotes)._require_connected(plan('p1'))
    assert info.value.code == 'remote_disconnected'
    assert '未连接' in str(info.value)
    assert remotes.ensured == ['p1']


def test_connected_remote_passes_and_local_plans_skip_the_check():
    remotes = FakeRemotes({'p1': True})
    coordinator(remotes)._require_connected(plan('p1'))
    coordinator(remotes)._require_connected({'units': [{'target': {'kind': 'local'}}]})
    assert remotes.ensured == []

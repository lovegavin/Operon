"""The remote environment endpoints must acknowledge before probing.

A full environment snapshot imports every declared dependency; on a busy host
that took longer than the remote transport timeout, so ``prepare`` never even
enqueued the work the operator had asked for.  These tests pin the contract:
requests use the cheap plan, the expensive probe is cached, and a stale cache is
served while a background thread refreshes it.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from operonsi import environment_install
from operonsi.remote import server


class _Plugins:
    source_root = Path('/tmp/source')


class _Service:
    def __init__(self, root: Path):
        self.root = root
        self.plugins = _Plugins()
        self.catalog = {'operators': [{'id': 'op', 'environment': 'core'}], 'readers': []}


@pytest.fixture()
def service(tmp_path, monkeypatch):
    server._SNAPSHOT_CACHE.clear()
    server._SNAPSHOT_REFRESHING.clear()
    service = _Service(tmp_path / 'workspace')
    service.root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr('operonsi.environments.root', lambda: tmp_path / 'envs')
    monkeypatch.setattr(environment_install, 'plan',
                        lambda root, descriptors, source='', alive=(): {
                            'core': {'status': 'stale', 'location': str(tmp_path / 'envs' / 'core')},
                            'ready': {'status': 'ready', 'location': str(tmp_path / 'envs' / 'ready')},
                        })
    monkeypatch.setattr(environment_install, 'needs_preparation', lambda status: status != 'ready')
    monkeypatch.setattr(environment_install, 'dependency_counts', lambda rows: {'ready': 0, 'total': 0})
    monkeypatch.setattr('operonsi.environments.load', lambda: {})
    monkeypatch.setattr(server, 'resource_readiness', lambda names, environment='': (0, 0, []))
    return service


def test_prepare_acknowledges_before_the_expensive_snapshot(service, monkeypatch):
    started = []
    released = threading.Event()

    def slow_prepare(name, root, **kwargs):
        started.append(name)
        released.wait(2)

    probes = []

    def slow_probe(entry, location):
        probes.append(location)
        time.sleep(3)
        return {}, {}, []

    monkeypatch.setattr(environment_install, 'prepare', slow_prepare)
    monkeypatch.setattr(environment_install, 'dependency_status', slow_probe)
    monkeypatch.setattr(environment_install, 'mark_failed', lambda *args, **kwargs: None)

    begin = time.monotonic()
    receipt = server.environment_prepare(service, {'names': ['core']})
    elapsed = time.monotonic() - begin
    released.set()

    assert elapsed < 1.0, elapsed
    assert receipt['started'] == ['core']
    assert set(receipt['jobs']) == {'core'}
    assert probes == [], 'prepare must not probe dependencies before acknowledging'
    assert started == ['core']


def test_snapshot_is_cached_and_served_while_stale(service, monkeypatch):
    calls = []

    def probe(entry, location):
        calls.append(location)
        time.sleep(0.4)
        return {}, {}, []

    monkeypatch.setattr(environment_install, 'dependency_status', probe)

    first = server.environment_snapshot(service)
    assert set(first['environments']) == {'core', 'ready'}
    assert calls, 'the first snapshot must probe'

    calls.clear()
    second = server.environment_snapshot(service)
    assert second == first
    assert calls == [], 'a fresh cache must not probe again'

    # A stale cache is served immediately and refreshed in the background, so
    # the read must not wait for the slow probe it schedule.
    calls.clear()
    begin = time.monotonic()
    stale = server.environment_snapshot(service, max_age=0)
    elapsed = time.monotonic() - begin
    assert stale.get('stale') is True
    assert elapsed < 0.3, elapsed
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and len(calls) < 2:
        time.sleep(0.02)
    assert len(calls) == 2, calls


def test_prepare_marks_the_cache_stale(service, monkeypatch):
    monkeypatch.setattr(environment_install, 'prepare', lambda *args, **kwargs: None)
    monkeypatch.setattr(environment_install, 'dependency_status', lambda *args: ({}, {}, []))
    server.environment_snapshot(service)
    before = server._SNAPSHOT_CACHE[str(service.root)]['at']

    server.environment_prepare(service, {'names': ['core']})
    after = server._SNAPSHOT_CACHE[str(service.root)]['at']
    assert after == 0.0
    assert before > 0.0

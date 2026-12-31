"""Scheduling rules of the remote preparation endpoint."""

from __future__ import annotations

import threading

import operonsi.environment_install as installer
import operonsi.remote.server as server


class _Service:
    plugins = type('plugins', (), {'source_root': '.'})()


def _snapshot(statuses):
    return {
        'root': '.',
        'source': '.',
        'environments': {
            name: {'status': status, 'error': ''} for name, status in statuses.items()
        },
    }


def test_a_dead_worker_does_not_reserve_its_environment(monkeypatch):
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    server._ENVIRONMENT_JOBS['demo'] = {'id': 'env-dead', 'phase': 'queued'}
    server._ENVIRONMENT_THREADS['demo'] = dead
    monkeypatch.setattr(server, '_quick_snapshot', lambda service: _snapshot({'demo': 'stale'}))
    monkeypatch.setattr(installer, 'prepare', lambda *args, **kwargs: None)
    try:
        result = server.environment_prepare(_Service(), {'names': ['demo']})
    finally:
        server._ENVIRONMENT_JOBS.pop('demo', None)
        server._ENVIRONMENT_THREADS.pop('demo', None)
    assert 'demo' in result['started']


def test_an_explicit_stale_name_is_scheduled(monkeypatch):
    monkeypatch.setattr(server, '_quick_snapshot', lambda service: _snapshot({'demo': 'stale'}))
    monkeypatch.setattr(installer, 'prepare', lambda *args, **kwargs: None)
    try:
        result = server.environment_prepare(_Service(), {'names': ['demo']})
    finally:
        server._ENVIRONMENT_JOBS.pop('demo', None)
    assert result['started'] == ['demo']


def test_a_ready_name_is_not_restarted_without_force(monkeypatch):
    monkeypatch.setattr(server, '_quick_snapshot', lambda service: _snapshot({'demo': 'ready'}))
    monkeypatch.setattr(installer, 'prepare', lambda *args, **kwargs: None)
    result = server.environment_prepare(_Service(), {'names': ['demo']})
    assert result['started'] == []


def test_force_restarts_only_the_named_environment(monkeypatch):
    monkeypatch.setattr(
        server, '_quick_snapshot',
        lambda service: _snapshot({'demo': 'ready', 'other': 'ready'}),
    )
    monkeypatch.setattr(installer, 'prepare', lambda *args, **kwargs: None)
    try:
        result = server.environment_prepare(_Service(), {'names': ['demo'], 'force': True})
    finally:
        server._ENVIRONMENT_JOBS.clear()
        server._ENVIRONMENT_THREADS.clear()
    assert result['started'] == ['demo']


def test_the_snapshot_stays_json_serialisable(monkeypatch):
    import json

    monkeypatch.setattr(server, '_quick_snapshot', lambda service: _snapshot({'demo': 'stale'}))
    monkeypatch.setattr(installer, 'prepare', lambda *args, **kwargs: None)
    try:
        server.environment_prepare(_Service(), {'names': ['demo']})
        running = server._public_jobs()
        json.dumps({'running': running}, allow_nan=False)
    finally:
        server._ENVIRONMENT_JOBS.clear()
        server._ENVIRONMENT_THREADS.clear()

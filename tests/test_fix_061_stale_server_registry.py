"""FIX-061: dead service registrations must be pruned, live ones kept."""
import json
import os
import time
from pathlib import Path

from operonsi import client


def _write(path, **value):
    path.write_text(json.dumps(value), encoding="utf-8")


def test_dead_registrations_are_pruned(tmp_path):
    servers = tmp_path / "agent" / "servers"
    servers.mkdir(parents=True)
    dead = servers / "dead.json"
    _write(dead, url="http://127.0.0.1:9/", pid=2 ** 22 + 12345,
           created=time.time(), secret="s", instance_id="i", agent_protocol=1)
    assert client.instances(tmp_path) == []
    assert not dead.exists()


def test_live_registration_survives_identity_failure(tmp_path, monkeypatch):
    servers = tmp_path / "agent" / "servers"
    servers.mkdir(parents=True)
    live = servers / "live.json"
    _write(live, url="http://127.0.0.1:9/", pid=os.getpid(),
           created=__import__("psutil").Process().create_time(),
           secret="s", instance_id="i", agent_protocol=1)

    def boom(*args, **kwargs):
        raise client.httpx.ConnectError("no server")

    monkeypatch.setattr(client.httpx, "get", boom)
    assert client.instances(tmp_path) == []
    # A live process may simply be busy: the registration must be preserved.
    assert live.exists()

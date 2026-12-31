"""Self-connection profiles can reconnect. Archived jobs cannot be submitted."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from operonsi.remote_ops import RemoteOps, RemoteOpsError
from src.web.remote_service import RemoteManager


def _service(tmp_path: Path, *, port: int = 8765, server_id: str = "srv-local"):
    root = tmp_path / "install"
    data = root / "data"
    (data / "remote").mkdir(parents=True)
    (data / "machine_id").write_text("machine-local\n", encoding="utf-8")
    (data / "remote" / "server.json").write_text(
        json.dumps({"server_id": server_id}), encoding="utf-8")
    settings = SimpleNamespace(
        root=root,
        data_dir=data,
        instance_url=f"http://127.0.0.1:{port}",
        code_root=root,
    )
    return SimpleNamespace(directory=data, root=root, settings=settings)


class _Connection:
    def __init__(self, info):
        self.info = dict(info)
        self.connected = True
        self.closed = False
        self.calls = []

    def call(self, method, params=None):
        self.calls.append((method, params))
        return {}

    def close(self):
        self.connected = False
        self.closed = True


def _manager(tmp_path, info, *, port=8765, server_id="srv-local"):
    service = _service(tmp_path, port=port, server_id=server_id)
    holder = {}

    def factory(profile, secret):
        holder["connection"] = _Connection(info)
        return holder["connection"]

    remote = RemoteManager(service, connection_factory=factory)
    remote.local_build = lambda: {"build_id": "local-build"}  # type: ignore[assignment]
    return remote, holder


def _profile(**overrides):
    value = {
        "name": "local gateway",
        "host": "127.0.0.1",
        "port": 8765,
        "username": "researcher",
        "auth": "password",
        "environment": "existing",
        "app_dir": "/home/researcher/OperonSI",
        "workspace": "/home/researcher/OperonSI",
    }
    value.update(overrides)
    return value


def test_local_client_profile_to_own_gateway_is_allowed(tmp_path):
    info = {
        "workspace": str(tmp_path / "install"),
        "code_root": str(tmp_path / "install"),
        "history": [],
        "handshake": {"server_id": "srv-local"},
        "build": {"build_id": "remote-build"},
    }
    remote, holder = _manager(tmp_path, info)
    saved = remote.save(_profile())
    assert saved["role"] == "client"
    connection_info = remote.connect(saved["id"], {})
    assert connection_info["handshake"]["server_id"] == "srv-local"
    assert remote.connections[saved["id"]].connected
    assert holder["connection"].closed is False


def test_profile_pointing_at_self_is_saved_and_connected(tmp_path):
    # The peer advertises POSIX paths even when the client runs on Windows.
    root = "/home/researcher/OperonSI"
    info = {
        "workspace": root,
        "code_root": root,
        "history": [],
        "handshake": {"server_id": "srv-local"},
        "build": {"build_id": "remote-build"},
    }
    remote, holder = _manager(tmp_path, info)
    with pytest.raises(ValueError, match="absolute Linux server path"):
        remote.save(_profile(role="peer", managed_root=r"C:\OperonSI"))
    assert not remote.state["profiles"]
    saved = remote.save(_profile(
        name="same gateway", role="peer", managed_root=root))
    assert saved["role"] == "peer"
    assert remote.state["profiles"][saved["id"]]["managed_root"] == root
    remote.connect(saved["id"], {})
    assert remote.connections[saved["id"]].connected
    assert holder["connection"].closed is False


class _Transport:
    def __init__(self):
        self.connects = 0
        self.uploads = []
        self.calls = []
        self.closed = False

    def connect(self):
        self.connects += 1
        return {"status": "connected"}

    def call(self, method, params=None):
        self.calls.append((method, params))
        return {}

    def close(self):
        self.closed = True

    def upload_capsule(self, archive, sha256=""):
        self.uploads.append((archive, sha256))
        return {"upload_id": "upload-1", "capsule": "stub"}


class _Preview:
    @staticmethod
    def open_preview(source):
        return {"capsule_id": "capsule-1", "checks": []}


@pytest.mark.parametrize("nested", [True, False])
def test_self_connection_does_not_allow_historical_submission(tmp_path, monkeypatch, nested):
    if nested:
        monkeypatch.setenv("OPERONSI_RUN_ID", "run-1")
        monkeypatch.setenv("OPERONSI_CLUSTER_CONTROLLER_ID", "controller-1")
    else:
        monkeypatch.delenv("OPERONSI_RUN_ID", raising=False)
        monkeypatch.delenv("OPERONSI_CLUSTER_CONTROLLER_ID", raising=False)
    transport = _Transport()
    archive = tmp_path / "payload.capsule"
    archive.write_bytes(b"capsule-bytes")
    ops = RemoteOps(transport, capsule_service=_Preview())
    with pytest.raises(RemoteOpsError) as rejected:
        ops.submit_capsule(archive, wait=False, fetch=False)
    assert rejected.value.code == "history_read_only"
    assert not transport.connects and not transport.calls and not transport.uploads

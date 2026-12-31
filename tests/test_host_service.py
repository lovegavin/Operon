"""Local service scripts and one running gateway per data directory."""
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys

import httpx
import pytest

from operonsi.accounts import Accounts, AccountsError
from operonsi.host_service import stop_request
from operonsi.mcp_service import endpoint_path


def _port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _arguments(port):
    return ["--host", "127.0.0.1", "--port", str(port)]


def _setup(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    initial = accounts.bootstrap("owner")
    accounts.change_password("owner", initial["password"], "Test-Service-12345")
    for name in ("admin", "user"):
        accounts.create(name, password="Test-Service-12345")
    accounts.set_role(initial["account"], "admin", "admin")
    return accounts


def _call(root, *args, code=0, foreground=False, user="owner", password="Test-Service-12345"):
    data = ""
    if args[0] != "status" and user:
        args = (*args, "--user", user, "--password-stdin")
        data = password + "\n"
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    env["OPERONSI_ROOT"] = str(root)
    entry = ["operonsi.entry", "host", "serve"] if foreground else ["operonsi.host_service"]
    run = subprocess.run([sys.executable, "-B", "-m", *entry, *args],
                         cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True,
                         input=data, encoding="utf-8", timeout=60)
    assert run.returncode == code, (run.returncode, run.stdout, run.stderr)
    return run.stdout + run.stderr


def test_local_lifecycle_and_duplicate_start(tmp_path):
    root = tmp_path / "root one"
    assert "stopped" in _call(root, "status")
    assert not root.exists()
    _setup(root)
    port = _port()
    args = _arguments(port)
    try:
        assert "running" in _call(root, "start", *args)
        record = json.loads(endpoint_path(root).read_bytes())
        assert set(record["listeners"]) == {"studio"}
        assert record["url"] == record["listeners"]["studio"]["url"].rstrip("/") + "/mcp"
        assert str(record["pid"]) in _call(root, "start", *_arguments(_port()))
        assert "already" in _call(root, *_arguments(_port()), foreground=True, code=3)
        assert json.loads(endpoint_path(root).read_bytes()) == record
        trust = root / "data/OperonSI-Trust.cer"
        context = ssl.create_default_context(cafile=str(trust))
        assert record["url"].startswith("https://")
        assert record["trust_sha256"] in _call(root, "status")
        with httpx.Client(trust_env=False, verify=context) as client:
            assert client.get(record["listeners"]["studio"]["url"] + "/ready").is_success
            assert client.post(record["url"], json={}).status_code == 401
        assert "stopped" in _call(root, "stop")
        assert not endpoint_path(root).exists()
        # A stale marker and endpoint (including a live, unrelated PID) are harmless.
        stop_request(root, record["instance"]).touch()
        record["pid"] = os.getpid()
        endpoint_path(root).write_text(json.dumps(record))
        assert "stopped" in _call(root, "stop")
        assert "running" in _call(root, "start", *args)
        current = json.loads(endpoint_path(root).read_bytes())
        assert current["instance"] != record["instance"]
        assert str(current["pid"]) in _call(root, "status")
    finally:
        _call(root, "stop")
    assert "stopped" in _call(root, "stop")
    with socket.socket() as check:
        assert check.connect_ex(("127.0.0.1", port)) != 0


def test_busy_port_never_publishes_ready(tmp_path):
    _setup(tmp_path)
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        assert "Startup failed" in _call(tmp_path, "start", *_arguments(occupied.getsockname()[1]), code=3)
        assert not endpoint_path(tmp_path).exists()
        assert "stopped" in _call(tmp_path, "status")


@pytest.mark.parametrize("extra", ["--compute-port", "--mcp-port"])
def test_old_secondary_ports_are_rejected(tmp_path, extra):
    _setup(tmp_path)
    _call(tmp_path, "start", *_arguments(_port()), extra, str(_port()), code=3)
    assert not endpoint_path(tmp_path).exists()


def test_service_control_requires_a_local_admin_or_owner(tmp_path):
    root = tmp_path / "roles"
    args = _arguments(_port())
    _call(root, "start", *args, code=3)
    accounts = _setup(root)
    for user in ("user", None):
        _call(root, "start", *args, user=user, code=3)
        _call(root, *args, user=user, code=3, foreground=True)
        assert not endpoint_path(root).exists()
    _call(root, "start", *args, user="admin", password="incorrect", code=3)
    with pytest.raises(AccountsError):
        accounts.issue_elevated("user", "host.start")
    try:
        _call(root, "start", *args, user="admin")
        record = json.loads(endpoint_path(root).read_bytes())
        for user in ("user", None):
            _call(root, "stop", user=user, code=3)
        _call(root, "stop", user="owner", password="incorrect", code=3)
        assert str(record["pid"]) in _call(root, "status")
        marker = stop_request(root, record["instance"])
        marker.write_text(accounts.issue_elevated("admin", "host.stop", service_instance="1"*32)["token"])
        import time
        for _ in range(50):
            if not marker.exists():
                break
            time.sleep(.1)
        assert not marker.exists()
        assert str(record["pid"]) in _call(root, "status")
        assert "stopped" in _call(root, "stop", user="owner")
        _call(root, "start", *args, user="owner")
        assert "stopped" in _call(root, "stop", user="admin")
    finally:
        _call(root, "stop")
    assert "Test-Service" not in (root / "data/service.log").read_text()

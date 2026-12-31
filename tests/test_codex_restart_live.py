"""Real Codex client reconnection after losing a running OperonSI gateway."""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import time

import httpx
import pytest

from operonsi.accounts import Accounts
from operonsi.mcp_service import endpoint_path
from operonsi.root_maintenance import tls_rotate
from test_codex_mcp_live import CSV, _payload, _read_groups, native_client
from test_codex_tls_live import _client


def wait_for_endpoint(server, root, url, deadline, previous_pid=None):
    # A working HTTP listener does not identify the process that published this root's MCP address.
    path = endpoint_path(root)
    while True:
        assert server.poll() is None and time.monotonic() < deadline
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            pass
        else:
            published = json.loads(raw)
            pid = published["pid"]
            assert type(pid) is int
            if pid == server.pid:
                assert published["listeners"]["studio"]["url"] == url
                assert published["url"] == published["listeners"]["mcp"]["url"]
                return published["url"]
            assert pid == previous_pid
        time.sleep(.05)


@contextmanager
def _timed_client(config, directory, ca, record_property):
    started = time.monotonic()
    closing = None
    try:
        with _client(config, directory, ca) as session:
            record_property(directory.name + "_connect_seconds", round(time.monotonic() - started, 2))
            try:
                yield session
            finally:
                closing = time.monotonic()
    finally:
        if closing is not None:
            record_property(directory.name + "_close_seconds", round(time.monotonic() - closing, 2))


@native_client
@pytest.mark.parametrize("tls", [False, True], ids=["http", "https"])
def test_codex_service_loss_and_restart(tls, tmp_path, record_property):
    root = tmp_path / "工作空间"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="Owner-Test-12345")
    accounts.create("alice", "agent", password="Alice-Test-12345")
    cwd = Path(__file__).resolve().parents[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    base = [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root)]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"{'https' if tls else 'http'}://127.0.0.1:{port}"
    serve = [*base, "host", "serve", "--port", str(port)]
    ca, verify = None, True
    if tls:
        tls_rotate(root / "data")
        material = root / "data/tls"
        ca = material / "ca.pem"
        verify = ssl.create_default_context(cafile=str(ca))
        serve += ["--tls-cert", str(material / "server.pem"), "--tls-key", str(material / "server.key"),
                  "--public-url", origin]

    def cli(*args, stdin=""):
        proc = subprocess.run([*base, "--json", *args], cwd=cwd, env=env, input=stdin,
                              capture_output=True, encoding="utf-8", timeout=30)
        if proc.returncode:
            pytest.fail(f"{args[:2]} failed with code {proc.returncode}", pytrace=False)
        return json.loads(proc.stdout)

    with ExitStack() as stack:
        def start(phase, previous_pid=None):
            started = time.monotonic()
            server = stack.enter_context(subprocess.Popen(serve, cwd=cwd, env=env))
            stack.callback(server.terminate)
            wait_for_endpoint(server, root, origin, started + 30, previous_pid)
            with httpx.Client(base_url=origin, trust_env=False, timeout=5, verify=verify) as web:
                while True:
                    assert server.poll() is None and time.monotonic() - started < 30
                    try:
                        ready = web.get("/ready").raise_for_status().json()
                        break
                    except httpx.ConnectError as error:
                        if "CERTIFICATE_VERIFY_FAILED" in str(error):
                            raise
                        time.sleep(.05)
            assert ready["ok"] is True
            if tls:
                assert "root" not in ready
            else:
                assert Path(ready["root"]) == root.resolve()
            record_property(phase + "_pid", server.pid)
            record_property(phase + "_seconds", round(time.monotonic() - started, 2))
            return server

        def login(user, password):
            web = stack.enter_context(httpx.Client(base_url=origin, trust_env=False, timeout=10, verify=verify))
            signed = web.post("/api/auth/login", json={"account": user, "password": password})
            web.headers["Authorization"] = "Bearer " + signed.raise_for_status().json()["token"]
            return web

        first = start("start")
        owner = login("owner", "Owner-Test-12345")
        cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
        issued = cli("mcp-token", "issue", "--account", "alice", "--scope", "@analysis")
        config = issued["mcp_config"]["mcpServers"]["operonsi"]
        assert config["url"] == json.loads(endpoint_path(root).read_bytes())["listeners"]["mcp"]["url"]
        owner.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
        columns = {"group": "门店", "value": "实收"}
        with _timed_client(config, tmp_path / "original", ca, record_property) as (_, call):
            started = time.monotonic()
            record = _payload(call("group", csv=CSV, **columns))
            ids = _read_groups(record)
            record_property("group_seconds", round(time.monotonic() - started, 2))
            history = _payload(call("list"))
            capsule, = history["capsules"]
            assert capsule["runs"] == [ids["run"]]
            # Drop the actual listener without asking the connected client to close.
            first.kill()
            first.wait(timeout=10)
            with pytest.raises(httpx.ConnectError):
                httpx.get(origin + "/ready", trust_env=False, verify=verify, timeout=5)
            started = time.monotonic()
            with pytest.raises(RuntimeError, match="HTTP request failed|[Tt]ransport|[Cc]onnect"):
                call("group", csv=CSV, **columns)
            record_property("offline_refusal_seconds", round(time.monotonic() - started, 2))
            second = start("restart", first.pid)
            assert second.pid != first.pid
            alice = login("alice", "Alice-Test-12345")

            def api(verb, args):
                response = alice.post("/api/execute", json={"command": "analysis." + verb, "args": args})
                return response.raise_for_status().json()["result"]

            assert api("list", {}) == history

        with _timed_client(config, tmp_path / "recovery", ca, record_property) as (_, call):
            started = time.monotonic()
            assert _payload(call("result", **ids)) == record == api("result", ids)
            exported = _payload(call("export", **ids))
            assert exported == api("export", ids)
            assert _payload(call("list")) == history
            record_property("recovery_checks_seconds", round(time.monotonic() - started, 2))
            cli("mcp-token", "revoke", issued["key_id"])
            with pytest.raises(RuntimeError, match="401|Unauthorized"):
                call("list")

        assert alice.post("/mcp", headers=config["headers"], json={}).status_code == 401
        started = time.monotonic()
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            with _client(config, tmp_path / "revoked", ca):
                pytest.fail("Revoked key reconnected after service restart")
        record_property("revoked_client_seconds", round(time.monotonic() - started, 2))
        assert cli("analysis", "list") == {"graphs": [], "capsules": []}
        cli("logout")
        cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
        flags = ("--capsule", ids["capsule"], "--run", ids["run"])
        assert cli("analysis", "result", *flags) == record
        assert cli("analysis", "export", *flags) == exported
        assert cli("analysis", "list") == api("list", {}) == history

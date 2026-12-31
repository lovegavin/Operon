"""Start the real CLI in temporary workspaces and exercise all three listeners."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
import pytest

from operonsi.accounts import Accounts
from operonsi.compute_service import _address
from operonsi.root_remote import RemoteAdapter, RemoteError, _trust_context
from runtime_assets import install
from test_analysis_surfaces import analysts
from test_compute_transfer_live import _collect
from test_studio_analysis_live import live_studio, studio_chrome


def _port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _command(root, ui, compute):
    return [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root), "host", "serve", "--password-stdin",
            "--host", "127.0.0.1", "--port", str(ui), "--compute-host", "127.0.0.1",
            "--compute-port", str(compute), "--mcp-port", str(_port())]


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}


@contextmanager
def _running(root, port, *args):
    ui = _port()
    url = f"http://127.0.0.1:{ui}"
    command = _command(root, ui, port)
    mcp_port = int(command[-1])
    mcp_url = f"http://127.0.0.1:{mcp_port}/mcp"
    with subprocess.Popen([*command, *args], env=_env(), cwd=Path(__file__).resolve().parents[1],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.PIPE) as proc:
        proc.stdin.write(b"chief\nChief-Test-12345\n")
        proc.stdin.flush()
        try:
            with httpx.Client(base_url=url, trust_env=False, timeout=5) as web:
                deadline = time.monotonic() + 25
                while True:
                    if proc.poll() is not None:
                        pytest.fail(proc.stdout.read().decode(errors="replace"))
                    assert time.monotonic() < deadline
                    try:
                        if web.get("/ready").status_code == 200:
                            break
                    except httpx.ConnectError:
                        time.sleep(.05)
                assert not {"listeners", "compute_service"}.intersection(web.get("/api/status").json())
                login = web.post("/api/auth/login", json={"account": "worker", "password": "Worker-Test-12345"})
                web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
                status = web.get("/api/status").raise_for_status().json()
                service = status["compute_service"]
                listeners = status["listeners"]
                for kind, number, scheme, address in [
                    ("studio", ui, "http", url), ("compute", port, "https", service["url"]),
                    ("mcp", mcp_port, "http", mcp_url)
                ]:
                    assert listeners[kind] == {"host": "127.0.0.1", "port": number, "scheme": scheme, "url": address}
                with httpx.Client(base_url=mcp_url.removesuffix("/mcp"), trust_env=False, timeout=5) as client:
                    assert client.post("/mcp", json={}).status_code == 401
                    for path in ("/", "/ready", "/api/status", "/api/auth/login", "/api/compute/access", "/mcp/"):
                        assert client.get(path).status_code == 404
                assert web.post("/mcp", json={}).status_code == 401
                assert service["url"] == f"https://127.0.0.1:{port}"
                assert "PRIVATE" not in json.dumps(service)
                yield service, web
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                output = proc.communicate(timeout=12)[0]
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                pytest.fail("gateway did not stop")
        ready, = [json.loads(line.split(b" ", 1)[1]) for line in output.splitlines() if line.startswith(b"OPERONSI_READY ")]
        assert ready["url"] == url and ready["mcp"] == mcp_url and ready["compute_url"] == service["url"]
        assert ready["listeners"] == listeners
        assert b"PRIVATE KEY" not in output and b"Worker-Test" not in output


@pytest.fixture
def remote(tmp_path_factory):
    root = tmp_path_factory.mktemp("compute-host")
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("chief", "owner", password="Chief-Test-12345")
    accounts.create("worker", "user", password="Worker-Test-12345")
    return root


@pytest.fixture
def running_peer(remote):
    with _running(remote, _port()) as (service, _):
        yield service


def test_fixed_origin_and_rejected_inputs():
    assert _address(SimpleNamespace()) == ("127.0.0.1", 8443, "https://127.0.0.1:8443")
    assert _address(SimpleNamespace(compute_host="192.0.2.20"))[2] == "https://192.0.2.20:8443"
    assert _address(SimpleNamespace(compute_host="::1"))[2] == "https://[::1]:8443"
    for invalid in ({"compute_port": 0}, {"compute_port": 65536}, {"compute_host": "0.0.0.0"},
                    {"compute_url": "http://localhost"}, {"compute_url": "https://example.org/path"}):
        with pytest.raises(ValueError):
            _address(SimpleNamespace(**invalid))


def test_preconfigured_certificate_covers_advertised_identity(remote):
    from operonsi.root_maintenance import tls_rotate

    tls_rotate(remote / "data")
    directory = remote / "data/tls"
    args = ["--compute-cert", str(directory / "server.pem"), "--compute-key", str(directory / "server.key")]
    port = _port()
    with _running(remote, port, *args) as (service, _):
        assert service == {"url": f"https://127.0.0.1:{port}"}
        context = ssl.create_default_context(cafile=str(directory / "ca.pem"))
        with httpx.Client(verify=context, trust_env=False) as client:
            result = client.post(service["url"] + "/api/compute/access",
                                 json={"method": "root.info", "params": {}, "root_id": ""})
            assert result.json()["result"]["root_id"].startswith("root:")
    invalid = [*_command(remote, _port(), port), *args, "--compute-url", "https://other.example:8443"]
    proc = subprocess.run(invalid, env=_env(), timeout=20, capture_output=True, input=b"chief\nChief-Test-12345\n")
    assert proc.returncode != 0 and b"OPERONSI_READY" not in proc.stdout
    assert b"HTTPS compute service" in proc.stderr


@pytest.mark.parametrize("conflict", ["compute", "mcp", "same", "zero"])
def test_port_collision_prevents_false_ready(remote, conflict):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        ui = _port()
        command = _command(remote, ui, busy.getsockname()[1] if conflict == "compute" else _port())
        if conflict != "compute":
            command[-1] = str({"mcp": busy.getsockname()[1], "same": ui, "zero": 0}[conflict])
        proc = subprocess.run(command, env=_env(), timeout=20,
                              capture_output=True, input=b"chief\nChief-Test-12345\n")
    assert proc.returncode != 0 and b"OPERONSI_READY" not in proc.stdout
    assert (b"bind" if conflict in ("mcp", "compute") else b"fixed port") in proc.stderr
    assert not (remote / "data/mcp-endpoint.json").exists()


def test_independent_listener_and_restart(analysts, tmp_path, remote, record_property):
    alice, bob = analysts
    port = _port()
    install(remote / "data")
    local = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    with _running(remote, port) as (service, web):
        origin, ca = service["url"], service["ca"]
        body = {"method": "root.info", "root_id": "", "params": {}}
        assert web.post("/api/compute/access", json=body, headers={"X-Forwarded-Proto": "https"}).status_code == 403
        context = _trust_context(ca)
        context.verify_flags |= ssl.VERIFY_X509_STRICT
        with httpx.Client(base_url=origin, trust_env=False, verify=context) as peer:
            for path in ("/", "/ready", "/mcp", "/api/files", "/api/execute", "/api/auth/login", "/api/catalog"):
                assert peer.get(path).status_code == peer.post(path, json={}).status_code == 404
            pin = peer.post("/api/compute/access", json=body).raise_for_status().json()["result"]["root_id"]
            with pytest.raises(httpx.ConnectError):
                peer.get(origin.replace("127.0.0.1", "localhost") + "/")
        local.add("plain", "https", target=origin)
        with pytest.raises(RemoteError) as denied:
            local.connect("plain")
        assert denied.value.code == "remote_unreachable"
        import base64
        import hashlib

        digest = hashlib.sha256(base64.b64decode(ca)).hexdigest()
        assert denied.value.details == {"ca_sha256": digest, "service_address": origin + "/"}
        assert not local.get("plain").get("ca") and not local.get("plain")["root_id"]
        with pytest.raises(RemoteError, match="changed"):
            local.connect("plain", confirm_ca_sha256="a" * 64)
        assert not local.get("plain").get("ca")
        assert local.connect("plain", confirm_ca_sha256=digest)["root_id"] == pin
        assert local.get("plain")["ca"] == ca
        with pytest.raises(RemoteError, match="new location"):
            local.connect("plain", confirm_ca_sha256=digest)
        assert local.connect("plain")["root_id"] == pin
        local.remove("plain")
        with pytest.raises(RemoteError):
            local.add("invalid", "https", target=origin, ca="not a certificate")
        local.add("lab", "https", target=origin, ca=ca)
        assert local.connect("lab")["root_id"] == pin
        assert local.login("lab", "Worker-Test-12345", "worker")["analysis_submission"]
        assert not RemoteAdapter(tmp_path, tmp_path / "data", actor="bob").list()
        example = alice.http("discover")["example"]
        revision = alice.http("save", graph=json.dumps(example["graph"]))["revision"]
        capsule = alice.http("build", revision=revision, inputs=json.dumps(example["inputs"]))["capsule_id"]
        destination = dict(target="lab", expected_account="worker", expected_root_id=pin)
        preview = alice.http("review", capsule=capsule, **destination)
        assert not preview["sent"] and not (remote / "data/incoming").exists()
        submitted = alice.http("delegate", capsule=capsule, request_id="test1", confirmation=preview["confirmation"],
                               **destination)
        run = submitted["run_id"]
        assert _collect(alice.http, destination, run)["state"] == "succeeded"
        assert len(alice.http("result", capsule=capsule, run=run)["steps"]) == 3
    with _running(remote, port) as (renewed, _):
        assert renewed == service
        assert local.check("lab")["analysis_submission"]
        assert _collect(alice.cli, destination, run)["state"] == "succeeded"
    assert len(list((remote / "data/incoming").glob("*/jobs/*/request.json"))) == 1
    assert not list((remote / "data/accounts").glob("compute-*"))
    record_property("two_roots", json.dumps({"transport": "https", "peer_role": "user", "steps": 3,
                                             "survived_restart": True, "accepted_runs": 1}))


def _connect(request):
    service = request.getfixturevalue("running_peer")
    return "const peer = " + json.dumps(service) + ";\n" + SCENARIO


SCENARIO = r"""
  const el = id => doc.getElementById(id);
  await workspacePage("remotes");
  await wait("local identity", () => !el("remote-management").hidden);
  el("remote-name").value = "test-server";
  el("remote-url").value = peer.url;
  el("remote-trust").open = true;
  el("remote-ca").value = peer.ca;
  el("remote-add").click();
  for (const [type, value] of [["text","worker"], ["password","Worker-Test-12345"]]) {
    await wait("verified " + type, () => el("credential-dialog").open && el("credential-input").type === type);
    check(el("credential-title").textContent.includes(new URL(peer.url).host), "verified origin");
    el("credential-input").value = value;
    el("credential-form").requestSubmit();
  }
  const probe = () => doc.querySelector("[data-remote-check=test-server]");
  await wait("saved sign-in", () => probe() && !el("credential-dialog").open);
  probe().click();
  await wait("check sign-in", () => !probe().disabled && /可提交委托|Ready to submit/.test(el("remote-rows").innerText));
  check(!el("remote-ca").value && !el("credential-input").value, "transient fields cleared");
  check(!el("remote-rows").innerText.includes(peer.ca), "no certificate in list");
  await logout();
  await login("Bob", "canvas");
  await workspacePage("remotes");
  await wait("other workspace", () => el("remote-workspace").innerText.includes("bob"));
  await observe({isolated: !probe() && !el("remote-rows").innerText.includes(peer.url)});
"""


def _auto_connect(request):
    import base64
    import hashlib

    service = request.getfixturevalue("running_peer")
    digest = hashlib.sha256(base64.b64decode(service["ca"])).hexdigest().upper()
    scenario = _connect(request).replace('  el("remote-trust").open = true;', '').replace(
        '  el("remote-ca").value = peer.ca;', '').replace(
        '  el("remote-add").click();', r"""
  el("remote-add").click();
  const review = () => el("compute-trust-dialog");
  await wait("first connection", () => review()?.open);
  check(!el("credential-dialog").open && review().innerText.replaceAll(" ","").includes("DIGEST"), "CA review");
  review().querySelector("[data-cancel]").click();
  await wait("still unverified", () => doc.querySelector("[data-remote-connect=test-server]"));
  check(!el("credential-dialog").open, "no credentials before confirmation");
  doc.querySelector("[data-remote-connect=test-server]").click();
  await wait("confirm issuer", () => review()?.open);
  review().querySelector("[data-trust]").click();
""".replace("DIGEST", digest))
    return scenario


@pytest.mark.parametrize("live_studio", [_connect, _auto_connect], indirect=True, ids=["private-ca", "discover-ca"])
def test_personal_connection_from_studio(live_studio, running_peer, tmp_path, remote):
    observations, _, _, _ = live_studio
    assert observations.get(timeout=55) == {"isolated": True}
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    assert adapter.check("test-server")["account"] == "worker"
    assert not (remote / "data/incoming").exists()

"""Deployment names and real clients under docs/protocol/remote-connection.md."""

import asyncio
import base64
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import ssl
import subprocess
import sys
from threading import Thread
from types import SimpleNamespace

from cryptography import x509
from cryptography.hazmat.primitives import serialization
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from operonsi import mcp_service
from operonsi.root_maintenance import tls_rotate
from operonsi.serve import _service_addresses
from test_host_service import _call, _port, _setup
from test_studio_analysis_live import studio_chrome


@pytest.mark.parametrize("name", ["0.0.0.0", "::", "example.org:8765", "https://lab.example.org",
                                  "user@remote", "bad..example", "host/path", "127.1", "", "host\\n"])
def test_invalid_installation_name(name):
    with pytest.raises(ValueError):
        mcp_service.public_origin(name, 8765)


def test_advertised_prefix_overrides_installed_name_and_retired_address(monkeypatch):
    args = SimpleNamespace(host="127.0.0.1", public_host="LAB.Example.org",
                           public_url="https://studio.example.org/institute/root/")
    monkeypatch.setenv("OPERONSI_MCP_URL", "https://old.example.org:9443/mcp")
    assert _service_addresses(args, 8765) == (
        "https://studio.example.org/institute/root", "https://studio.example.org/institute/root/mcp")
    args.public_url = None
    assert _service_addresses(args, 8765) == ("https://lab.example.org:8765", "https://lab.example.org:8765/mcp")
    args.public_host = "2001:db8::19"
    assert _service_addresses(args, 8765)[1] == "https://[2001:db8::19]:8765/mcp"


@contextmanager
def live_service(root, port, *options):
    try:
        assert "running" in _call(root, "start", "--host", "127.0.0.1", "--port", str(port), *options)
        yield
    finally:
        assert "stopped" in _call(root, "stop")


def login(web):
    result = web.post("api/auth/login", json={"account": "user", "password": "Test-Service-12345"})
    return {"Authorization": "Bearer " + result.raise_for_status().json()["token"]}


def test_installed_name_preserves_bind_and_is_independent_of_headers(tmp_path):
    _setup(tmp_path)
    name = "lab.example.org"
    (tmp_path / "data/public-host.json").write_text(json.dumps({"host": name}), encoding="utf-8")
    port = _port()
    public = f"https://{name}:{port}"
    with live_service(tmp_path, port), httpx.Client(
            base_url=f"https://127.0.0.1:{port}/", trust_env=False,
            verify=ssl.create_default_context(cafile=str(tmp_path / "data/OperonSI-Trust.cer"))) as web:
        assert "listeners" not in web.get("api/status").raise_for_status().json()
        headers = {**login(web), "Host": "proxy.example.org"}
        status = web.get("api/status", headers=headers).raise_for_status().json()
        assert status["listeners"] == mcp_service.read_listeners(tmp_path) == {
            "studio": {"host": "127.0.0.1", "port": port, "scheme": "https", "url": public}}
        assert "compute_service" not in status
        assert mcp_service.read_runtime_endpoint(tmp_path) == public + "/mcp"
        info = web.get("api/mcp-service", headers=headers).raise_for_status().json()
        assert info["capability"]["endpoint"] == public + "/mcp"


def exercise_clients(root, origin, expected, tls):
    context = ssl.create_default_context(cafile=str(tls / "ca.pem"))
    environment = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    environment.update(SSL_CERT_FILE=str(tls / "ca.pem"), NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")

    def cli(*argv):
        reply = subprocess.run(
            [sys.executable, "-B", "-m", "operonsi", "--url", origin, "--user", "user", "--password-stdin", *argv],
            env=environment, cwd=Path(__file__).resolve().parents[1], capture_output=True, input="Test-Service-12345\n",
            encoding="utf-8", timeout=30)
        assert reply.returncode == 0, reply.stderr
        return json.loads(reply.stdout)

    with httpx.Client(base_url=origin + "/", trust_env=False, verify=context) as web:
        assert web.get("ready").is_success
        session = login(web)
        assert web.get("api/status", headers=session).raise_for_status().json()["listeners"] == expected
        assert cli("status")["listeners"] == expected
        params = json.dumps({"scope": "@all"})
        grant = cli("api-token", "issue", "--args", params)["result"]
        auth = {"Authorization": "Bearer " + grant["key"]}
        assert web.get("api/status", headers=auth).raise_for_status().json()["listeners"] == expected
        config = cli("mcp-token", "issue", "--args", params)["result"]["mcp_config"]["mcpServers"]["operonsi"]
        assert config["url"] == mcp_service.read_runtime_endpoint(root) == origin + "/mcp"
        source = root.parent / "client.txt"
        source.write_text("one instance", encoding="utf-8")
        cli("upload", "--from", str(source), "--to", "~/")
        response = web.get("api/workspace/download", headers=auth, params={"path": "~/client.txt"})
        assert response.raise_for_status().content == source.read_bytes()

    async def inspect():
        async with httpx.AsyncClient(headers=config["headers"], trust_env=False, verify=context) as web:
            async with streamable_http_client(config["url"], http_client=web) as (read, write, _):
                async with ClientSession(read, write) as mcp:
                    await mcp.initialize()
                    for tool in ("root__status", "workspace__list"):
                        reply = await mcp.call_tool(tool, {})
                        assert not reply.isError, reply.content
                        payload = json.loads(reply.content[0].text)
                        if tool == "root__status":
                            assert payload["listeners"] == expected
                        else:
                            assert "client.txt" in {item["name"] for item in payload["entries"]}

    asyncio.run(inspect())


def test_direct_tls_verifies_certificate_before_use_and_advertises_one_port(tmp_path):
    root = tmp_path / "direct"
    _setup(root)
    tls_rotate(root / "data")
    tls = root / "data/tls"
    port = _port()
    origin = f"https://127.0.0.1:{port}"
    with live_service(root, port, "--tls-cert", str(tls / "server.pem"), "--tls-key", str(tls / "server.key")):
        with pytest.raises(httpx.ConnectError):
            httpx.get(origin + "/ready", trust_env=False)
        expected = {"studio": {"host": "127.0.0.1", "port": port, "scheme": "https", "url": origin}}
        exercise_clients(root, origin, expected, tls)


PREFIX = "/institution/root/"
BROWSER = r"""<!doctype html><meta charset="utf-8"><iframe src="./"></iframe>
<script>
const frame = document.querySelector('iframe');
const el = id => frame.contentDocument.getElementById(id);
async function wait(stage, test) {
  const end = Date.now() + 15000;
  while (!test()) {
    if (Date.now() > end) throw new Error(stage);
    await new Promise(resolve => setTimeout(resolve, 50));
  }
}
async function check() {
  await wait('login form', () => frame.contentDocument.readyState === 'complete' && el('login-form'));
  el('login-account').value = 'user';
  el('login-password').value = 'Test-Service-12345';
  el('login-form').requestSubmit();
  await wait('signed in', () => !el('app-view').hidden);
  el('menu-remotes').click();
  await wait('service address', () => !el('page-remotes').hidden && el('studio-bind').textContent);
  const addresses = ['studio-url', 'mcp-url', 'studio-bind', 'mcp-bind'].map(id => el(id).textContent);
  el('menu-workspace').click();
  await wait('file from CLI', () => !el('page-workspace').hidden &&
     el('page-workspace').querySelector('[data-select-path="~/client.txt"]'));
  return {addresses};
}
check().catch(error => ({error: error.message})).then(result =>
  fetch('_observed', {method:'POST', body:JSON.stringify(result)}));
</script>"""


@contextmanager
def prefix_proxy(tls, port, root):
    observations = queue.Queue()
    forwarded, misplaced = [], []

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, kind, data):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def forward(self):
            path = self.path.split("?", 1)[0]
            if not path.startswith(PREFIX):
                if path.startswith(("/api/", "/mcp")):
                    misplaced.append(path)
                return self.reply(404, "text/plain", b"prefix required")
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.path == PREFIX + "_browser":
                return self.reply(200, "text/html", BROWSER.encode())
            if self.path == PREFIX + "_observed":
                observations.put(json.loads(body))
                return self.reply(200, "text/plain", b"ok")
            forwarded.append(path)
            headers = {k: v for k, v in self.headers.items() if k.lower() in (
                "accept", "content-type", "authorization", "mcp-protocol-version", "mcp-session-id")}
            target = f"https://127.0.0.1:{port}/" + self.path.removeprefix(PREFIX)
            reply = httpx.request(self.command, target, headers=headers, content=body, trust_env=False, timeout=15,
                                  verify=ssl.create_default_context(cafile=str(root / "data/OperonSI-Trust.cer")))
            return self.reply(reply.status_code, reply.headers["content-type"], reply.content)

        do_POST = do_GET = do_DELETE = forward

    with ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as proxy:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls / "server.pem", tls / "server.key")
        proxy.socket = context.wrap_socket(proxy.socket, server_side=True)
        origin = f"https://127.0.0.1:{proxy.server_port}" + PREFIX.rstrip("/")
        thread = Thread(target=proxy.serve_forever, daemon=True)
        thread.start()
        try:
            yield origin, observations, forwarded, misplaced
        finally:
            proxy.shutdown()
            thread.join(timeout=15)
            assert not thread.is_alive()


def test_forwarded_tls_login_status_and_workspace_use_the_same_url(studio_chrome, tmp_path):
    root = tmp_path / "instance"
    _setup(root)
    tls_rotate(tmp_path)
    tls = tmp_path / "tls"
    port = _port()
    with prefix_proxy(tls, port, root) as (origin, observations, forwarded, misplaced), \
            live_service(root, port, "--public-url", origin):
        expected = {"studio": {"host": "127.0.0.1", "port": port, "scheme": "https", "url": origin}}
        exercise_clients(root, origin, expected, tls)

        # Trust only this fixture's freshly generated public key in an isolated Chromium profile.
        cert = x509.load_pem_x509_certificate((tls / "server.pem").read_bytes())
        key = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        pin = base64.b64encode(hashlib.sha256(key).digest()).decode("ascii")
        with subprocess.Popen([studio_chrome, "--headless", "--no-first-run", "--disable-background-networking",
                               "--ignore-certificate-errors-spki-list=" + pin, f"--user-data-dir={tmp_path / 'chrome'}",
                               origin + "/_browser"], env={**os.environ, "HOME": str(tmp_path)},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as browser:
            try:
                result = observations.get(timeout=60)
            finally:
                browser.terminate()
        assert not misplaced
        assert "error" not in result, result
        studio, mcp, local, local_mcp = result["addresses"]
        assert (studio, mcp) == (origin, origin + "/mcp")
        assert local == local_mcp and f"127.0.0.1:{port}" in local
        assert all(PREFIX + path in forwarded for path in (
            "", "api/auth/login", "api/status", "api/execute", "api/files", "api/workspace/download", "mcp"))

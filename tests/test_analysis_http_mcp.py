"""Live analysis via the HTTP configuration distributed by the root."""

import asyncio
import json
import os
import socket
import ssl
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def test_failed_start_does_not_publish_or_replace_live_endpoint(tmp_path):
    from operon import mcp_service
    from operon.root_maintenance import tls_rotate

    env = {k: v for k, v in os.environ.items() if not k.startswith('OPERON_')}
    cwd = Path(__file__).resolve().parents[1]
    base = [sys.executable, '-B', '-m', 'operon.entry', '--root', str(tmp_path), 'host', 'serve']
    mcp_service.write_runtime_endpoint(tmp_path, 'https://existing.example/mcp')
    record = mcp_service.endpoint_path(tmp_path)
    before = record.read_bytes()

    def rejected(*args):
        proc = subprocess.run([*base, *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=15)
        assert proc.returncode != 0 and b'OPERON_READY' not in proc.stdout
        assert record.read_bytes() == before
        return proc.stderr

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        sock.listen()
        assert b'bind' in rejected('--port', str(sock.getsockname()[1])).lower()
    assert b'--tls-cert' in rejected('--host', '0.0.0.0')
    assert b'--tls-cert' in rejected('--accept-free-capsules')
    assert b'--tls-key' in rejected('--tls-cert', 'unused.pem')
    assert b'--public-url' in rejected('--public-url', 'http://lab.example')
    tls_rotate(tmp_path / 'data')
    material = tmp_path / 'data' / 'tls'
    if os.name == 'posix':
        for name in ('server.key', 'ca.key'):
            assert (material / name).stat().st_mode & 0o077 == 0
    error = rejected('--tls-cert', str(material / 'server.pem'), '--tls-key', str(material / 'ca.key'))
    assert b'matching private key' in error and b'ca.key' not in error


@pytest.fixture
def gateway(tmp_path, request):
    from operon.accounts import Accounts

    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("owner", "owner", password="Owner-Test-12345")
    accounts.create("alice", "agent", password="Alice-Test-12345")
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERON_")}
    cwd = Path(__file__).resolve().parents[1]
    base = [sys.executable, "-B", "-m", "operon.entry", "--root", str(tmp_path)]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    scope, tls = getattr(request, "param", (None, False))
    url = f"{'https' if tls else 'http'}://127.0.0.1:{port}"
    command = [*base, "host", "serve", "--port", str(port)]
    verify = True
    if tls:
        from operon.root_maintenance import tls_rotate

        tls_rotate(tmp_path / "data")
        material = tmp_path / "data" / "tls"
        verify = ssl.create_default_context(cafile=str(material / "ca.pem"))
        command += ["--tls-cert", str(material / "server.pem"), "--tls-key", str(material / "server.key"),
                    "--public-url", url]
    with subprocess.Popen(command, env=env, cwd=cwd) as server:
        try:
            with httpx.Client(base_url=url, trust_env=False, timeout=5, verify=verify) as client:
                deadline = time.monotonic() + 15
                while True:
                    assert server.poll() is None and time.monotonic() < deadline
                    try:
                        response = client.post("/api/auth/login", json={"account": "owner", "password": "Owner-Test-12345"})
                        break
                    except httpx.ConnectError as error:
                        if "CERTIFICATE_VERIFY_FAILED" in str(error):
                            raise
                        time.sleep(.05)
                response.raise_for_status()
                token = response.json()["token"]
                client.headers["Authorization"] = "Bearer " + token

                def cli(*args, stdin=""):
                    command = [*base, "--json", *args]
                    # Text mode would rewrite LF on Windows before the CLI checks the file digest.
                    raw = stdin.encode("utf-8") if isinstance(stdin, str) else stdin
                    proc = subprocess.run(command, cwd=cwd, env=env, input=raw,
                                          capture_output=True, timeout=15)
                    assert proc.returncode == 0, proc.stderr
                    return json.loads(proc.stdout)

                assert cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")["logged_in"]
                flags = ["--scope", scope] if scope else []
                issued = cli("mcp-token", "issue", "--account", "alice", *flags)
                config = issued["mcp_config"]["mcpServers"]["operon"]
                assert config["type"] == "http" and config["url"] == url + "/mcp"
                selection = client.post("/api/mcp-service", json={"key_id": issued["key_id"]})
                assert selection.json()["capability"]["effective_key_id"] == issued["key_id"]
                assert selection.json()["capability"]["endpoint"] == config["url"]
                yield config, client, cli, issued["key_id"]
        finally:
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
                pytest.fail("gateway did not exit after client shutdown")


@asynccontextmanager
async def connect(config, verify=True):
    async with httpx.AsyncClient(headers=config["headers"], trust_env=False, verify=verify) as client:
        async with streamable_http_client(config["url"], http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                async def call(verb, **args):
                    reply = await session.call_tool("analysis__" + verb, args)
                    assert not reply.isError, reply.content
                    return json.loads(reply.content[0].text)
                yield session, call


def test_published_config_to_live_analysis_and_reconnect(gateway, tmp_path):
    from runtime_assets import install

    install(tmp_path / "data")
    config, admin, _, _ = gateway

    async def journey():
        async with connect(config) as (session, call):
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert "account__create" not in names
            assert {"analysis__" + verb for verb in "discover group save show build run list result export".split()} <= names
            graph = (await call("discover"))["example"]["graph"]
            node = next(n for n in graph["nodes"] if n["operator"]["operator_id"] == "table.group")
            node["params"] = {"group": "地区", "value": "净额"}
            saved = await call("save", graph=json.dumps(graph, ensure_ascii=False))
            raw = {"csv": '地区,净额\n"南,区",9\n北,-2\n北,\n北,6\n'}
            built = await call("build", revision=saved["revision"], inputs=json.dumps(raw))
            capsule = built["capsule_id"]
            record = await call("run", capsule=capsule)
            assert record["result"].keys() == {"chart", "report"}
            assert record["steps"][0]["outputs"]["groups"] == [
                {"group": "北", "count": 2, "sum": 4, "mean": 2},
                {"group": "南,区", "count": 1, "sum": 9, "mean": 9},
            ]
        async with connect(config) as (_, call):
            assert await call("result", capsule=capsule, run=record["run_id"]) == record
            bundle = await call("export", capsule=capsule, run=record["run_id"])
            assert bundle["result_sha256"] == record["result_sha256"]
            assert bundle["groups_source"] == "grouped.groups"
            assert bundle["files"].keys() == {"chart.svg", "report.txt"}
            assert bundle["files"]["chart.svg"]["content"] == record["result"]["chart"]
            assert bundle["files"]["report.txt"]["content"] == record["result"]["report"]
            assert (await call("list"))["capsules"][0]["runs"] == [record["run_id"]]
            quick = await call("group", csv=raw["csv"], group="地区", value="净额")
            assert quick["capsule_id"] == capsule and quick["revision"] == saved["revision"]
            assert quick["result"] == record["result"] and quick["run_id"] != record["run_id"]
            assert quick["steps"] == record["steps"] and quick["result_sha256"] == record["result_sha256"]

    asyncio.run(asyncio.wait_for(journey(), timeout=30))
    own = admin.post("/api/execute", json={"command": "analysis.list", "args": {}})
    assert own.json()["result"] == {"graphs": [], "capsules": []}
    assert admin.post("/api/mcp-service", json={"key_id": None}).json()["service"]["enabled"] is False
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401


@pytest.mark.parametrize("gateway", [("@analysis", True)], indirect=True)
def test_tls_studio_api_and_scoped_mcp_share_one_origin(gateway, tmp_path):
    from runtime_assets import install

    install(tmp_path / "data")
    config, admin, cli, key_id = gateway
    url = config["url"]
    assert url.startswith("https://")
    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
        httpx.get(url, trust_env=False)
    assert admin.get("/").status_code == 200
    assert "root" not in admin.get("/ready").json()
    assert admin.get("/api/mcp-service").json()["capability"]["endpoint"] == url
    verify = ssl.create_default_context(cafile=str(tmp_path / "data/tls/ca.pem"))

    async def journey():
        async with connect(config, verify) as (session, call):
            assert len((await session.list_tools()).tools) == 5
            result = await call("group", csv="store,actual\nwest,5\nwest,8", group="store", value="actual")
            assert result["steps"][0]["outputs"]["groups"] == [
                {"group": "west", "count": 2, "sum": 13, "mean": 6.5}]
        async with connect(config, verify) as (_, call):
            assert await call("result", capsule=result["capsule_id"], run=result["run_id"]) == result

    asyncio.run(asyncio.wait_for(journey(), timeout=30))
    cli("mcp-token", "revoke", key_id)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401


@pytest.mark.parametrize("gateway", [("remote.list,remote.show,remote.check,root.targets", False)], indirect=True)
def test_https_address_registration_does_not_contact_the_service(gateway):
    config, admin, cli, _ = gateway

    def execute(command, **args):
        return admin.post("/api/execute", json={"command": command, "args": args}).raise_for_status().json()["result"]

    async def read_as_analyst():
        async with connect(config) as (session, _):
            tools = (await session.list_tools()).tools
            assert {t.name for t in tools} == {"remote__list", "remote__show", "remote__check", "root__targets"}
            assert all("browser" not in t.description.lower() for t in tools)
            for verb, args in (("remote__list", {}), ("remote__show", {"name": "lab"}), ("root__targets", {})):
                reply = await session.call_tool(verb, args)
                assert not reply.isError, reply.content
                payload = json.loads(reply.content[0].text)
                if verb == "root__targets":
                    assert next(r for r in payload["targets"] if not r["local"]) == dict(target, next_action=None)
                elif verb == "remote__list":
                    assert payload == {"profiles": [dict(added, next_action=None)]}
                else:
                    assert payload == dict(added, next_action=None)
            denied = await session.call_tool("remote__check", {"name": "lab"})
            assert denied.isError and "remote_unverified" in denied.content[0].text

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
        added = execute("remote.add", name="lab", target=origin)
        assert added["service_address"] == origin + "/" and "workspace_url" not in added
        assert added["state"] == "unverified" and added["next_action"] == "remote.connect"
        assert added["selectable"] is added["logged_in"] is added["analysis_submission"] is False
        assert execute("remote.list") == {"profiles": [added]}
        assert execute("remote.show", name="lab") == cli("remote", "show", "lab") == added
        target, = [r for r in execute("root.targets")["targets"] if not r["local"]]
        assert target == dict(added, target="lab", label="lab", local=False, admin=False, ok=False)
        asyncio.run(asyncio.wait_for(read_as_analyst(), timeout=30))
        assert execute("analysis.list") == {"graphs": [], "capsules": []}
        listener.setblocking(False)
        with pytest.raises(BlockingIOError):
            listener.accept()


@pytest.mark.parametrize("gateway", [("@analysis", True)], indirect=True)
def test_direct_tls_login_keeps_runs_at_the_host(gateway, tmp_path, tmp_path_factory):
    from fastapi.testclient import TestClient
    from operon.accounts import Accounts
    from src.web.v0 import create_app

    from runtime_assets import install

    install(tmp_path / "data")
    config, _, _, _ = gateway
    source = tmp_path_factory.mktemp("source")
    accounts = Accounts(source / "data", source / "secrets")
    accounts.create("alice", "owner", password="Local-Test-12345")
    history = {"command": "analysis.list", "args": {}}
    with TestClient(create_app(source)) as local:
        login = local.post("/api/auth/login", json={"account": "alice", "password": "Local-Test-12345"})
        local.headers["Authorization"] = "Bearer " + login.json()["token"]
        origin = config["url"].removesuffix("/mcp")
        verify = ssl.create_default_context(cafile=str(tmp_path / "data/tls/ca.pem"))
        with httpx.Client(base_url=origin, verify=verify, trust_env=False) as peer:
            page = peer.get("/")
            assert page.status_code == 200 and "login-form" in page.text
            assert not {"authorization", "cookie", "referer"}.intersection(page.request.headers)
            assert peer.post("/api/execute", json=history).status_code == 401
            signed = peer.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
            peer.headers["Authorization"] = "Bearer " + signed.json()["token"]
            assert peer.post("/api/execute", json=history).json()["result"]["capsules"] == []
            result = peer.post("/api/execute", json={"command": "analysis.group", "args": {
                "csv": "门店,收入\n西,4\n西,8", "group": "门店", "value": "收入"}}).json()["result"]
            assert result["steps"][0]["outputs"]["groups"] == [
                {"group": "西", "count": 2, "sum": 12, "mean": 6}]
            capsule, = peer.post("/api/execute", json=history).json()["result"]["capsules"]
            assert capsule["runs"] == [result["run_id"]]
            assert peer.post("/api/auth/logout").is_success
            assert peer.post("/api/execute", json=history).status_code == 401
        assert local.post("/api/execute", json=history).json()["result"] == {"graphs": [], "capsules": []}

    async def recover():
        async with connect(config, verify) as (_, call):
            assert await call("result", capsule=result["capsule_id"], run=result["run_id"]) == result

    asyncio.run(asyncio.wait_for(recover(), timeout=30))


READ_SCOPE = "analysis.list,analysis.result,analysis.export"


async def read_on_windows(config, verify):
    async with connect(config, verify) as (session, call):
        names = {t.name for t in (await session.list_tools()).tools}
        assert names == {cmd.replace('.', '__') for cmd in READ_SCOPE.split(',')}
        history = await call('list', group='门店', value='收入')
        match, = history['matches']
        assert match['status'] == 'succeeded'
    async with connect(config, verify) as (_, call):
        ids = dict(capsule=match['capsule_id'], run=match['run_id'])
        return {'record': await call('result', **ids), 'bundle': await call('export', **ids)}


@pytest.mark.skipif(not os.environ.get('OPERON_TEST_WINDOWS_PYTHON'), reason='opt-in Windows client from WSL')
@pytest.mark.parametrize('gateway', [('@results', False), ('@results', True)], indirect=True)
def test_windows_client_reads_linux_run_after_reconnect(gateway, tmp_path):
    from runtime_assets import install

    install(tmp_path / 'data')
    config, _, cli, key_id = gateway
    assert sys.platform == 'linux'
    script = subprocess.check_output(['wslpath', '-w', str(Path(__file__).resolve())], text=True).strip()
    command = [os.environ['OPERON_TEST_WINDOWS_PYTHON'], '-B', script]

    def windows(action):
        # Only a read-only configuration and the public CA cross stdin, never the CSV or its IDs.
        ca = tmp_path / "data/tls/ca.pem"
        payload = {"config": config, "ca": ca.read_text() if ca.is_file() else None}
        proc = subprocess.run([*command, action], input=json.dumps(payload), capture_output=True,
                              encoding='utf-8', errors='replace', timeout=45)
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    assert cli('logout')['logged_out']
    assert cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')['logged_in']
    record = cli('analysis', 'group', '--csv', '门店,收入,备注\n西,7,linux-only\n西,5,\n',
                 '--group', '门店', '--value', '收入')
    before = cli('analysis', 'list')
    observed = windows('recover')
    assert 'linux-only' not in json.dumps(observed)
    assert observed['record'] == record
    assert observed['bundle'] == cli('analysis', 'export', '--capsule', record['capsule_id'], '--run', record['run_id'])
    assert cli('analysis', 'list') == before
    cli('logout')
    cli('login', '--user', 'owner', '--password-stdin', stdin='Owner-Test-12345\n')
    cli('mcp-token', 'revoke', key_id)
    assert windows('revoked') == 401


if __name__ == '__main__':
    assert sys.platform == 'win32'
    payload = json.load(sys.stdin)
    configuration = payload["config"]
    verify = ssl.create_default_context(cadata=payload["ca"]) if payload["ca"] else True
    if sys.argv[1] == 'recover':
        print(json.dumps(asyncio.run(read_on_windows(configuration, verify))))
    elif sys.argv[1] == 'revoked':
        print(httpx.post(configuration['url'], headers=configuration['headers'], json={}, trust_env=False, verify=verify).status_code)

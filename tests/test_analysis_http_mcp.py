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
    from operonsi import mcp_service
    from operonsi.root_maintenance import tls_rotate

    env = {k: v for k, v in os.environ.items() if not k.startswith('OPERONSI_')}
    cwd = Path(__file__).resolve().parents[1]
    base = [sys.executable, '-B', '-m', 'operonsi.entry', '--root', str(tmp_path), 'host', 'serve', '--user', 'chief', '--password-stdin']
    from operonsi.accounts import Accounts
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    first = accounts.bootstrap("chief")
    accounts.change_password("chief", first["password"], "Chief-Test-12345")
    mcp_service.write_runtime_endpoint(tmp_path, 'https://existing.example/mcp')
    record = mcp_service.endpoint_path(tmp_path)
    before = record.read_bytes()

    def rejected(*args):
        proc = subprocess.run([*base, *args], cwd=cwd, env=env, input=b"Chief-Test-12345\n",
                              capture_output=True, timeout=15)
        assert proc.returncode != 0 and b'OPERONSI_READY' not in proc.stdout
        assert record.read_bytes() == before
        return proc.stderr

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        sock.listen()
        assert b'bind' in rejected('--host', '127.0.0.1', '--port', str(sock.getsockname()[1])).lower()
    assert b'--tls-cert' in rejected('--host', '0.0.0.0')
    assert b'--accept-free-capsules' in rejected('--accept-free-capsules')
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
def gateway(tmp_path, request, monkeypatch):
    from operonsi.accounts import Accounts

    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    role = (getattr(request, "param", ())[2:] or ("user",))[0]
    admin = "alice" if role == "owner" else "owner"
    accounts.mint_bootstrap_token()
    first = accounts.bootstrap(admin)
    accounts.change_password(admin, first["password"], admin.capitalize() + "-Test-12345")
    if role != "owner":
        accounts.create("alice", password="Alice-Test-12345")
        if role == "admin":
            accounts.set_role(first["account"], "alice", "admin")
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    cwd = Path(__file__).resolve().parents[1]
    base = [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(tmp_path)]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    scope, tls = getattr(request, "param", (None, False))[:2]
    url = f"https://127.0.0.1:{port}"
    command = [*base, "host", "serve", "--host", "127.0.0.1", "--port", str(port), "--user", admin]
    mcp_url = url + "/mcp"
    if not tls:
        from operonsi.lan_identity import ensure_identity
        _, _, trust = ensure_identity(tmp_path, ["127.0.0.1"])
        env["SSL_CERT_FILE"] = str(trust)
    else:
        from operonsi.root_maintenance import tls_rotate

        tls_rotate(tmp_path / "data")
        material = tmp_path / "data" / "tls"
        env["SSL_CERT_FILE"] = str(material / "ca.pem")
        command += ["--tls-cert", str(material / "server.pem"), "--tls-key", str(material / "server.key"),
                    "--public-url", url]
    verify = ssl.create_default_context(cafile=env["SSL_CERT_FILE"])
    monkeypatch.setenv("SSL_CERT_FILE", env["SSL_CERT_FILE"])
    with subprocess.Popen([*command, "--password-stdin"], env=env, cwd=cwd, stdin=subprocess.PIPE) as server:
        server.stdin.write((admin.capitalize() + "-Test-12345\n").encode())
        server.stdin.flush()
        try:
            with httpx.Client(base_url=url, trust_env=False, timeout=5, verify=verify) as client:
                deadline = time.monotonic() + 15
                while True:
                    assert server.poll() is None and time.monotonic() < deadline
                    try:
                        response = client.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
                        break
                    except httpx.ConnectError as error:
                        if "CERTIFICATE_VERIFY_FAILED" in str(error):
                            raise
                        time.sleep(.05)
                response.raise_for_status()
                token = response.json()["token"]
                client.headers["Authorization"] = "Bearer " + token

                session = None

                def cli(*args, stdin="", **fields):
                    nonlocal session
                    command = [sys.executable, "-B", "-X", "utf8", "-m", "operonsi", "--url", url]
                    if args[0] == "login":
                        command.extend(args)
                        raw = stdin.encode("utf-8") if isinstance(stdin, str) else stdin
                    else:
                        assert session and not stdin, "Use a URL CLI session and a personal file binding"
                        raw = (session + "\n").encode()
                        command += ["--session-stdin", *args[:2]]
                        tail = list(args[2:])
                        if args[:2] == ("mcp-token", "revoke") and tail and not tail[0].startswith("--"):
                            fields["key_id"] = tail.pop(0)
                        while tail:
                            field = tail.pop(0)
                            assert field.startswith("--"), field
                            key = field[2:].replace("-", "_")
                            value = tail.pop(0) if tail and not str(tail[0]).startswith("--") else True
                            fields[key] = json.loads(value) if key in ("files", "inputs") else value
                        if fields:
                            command += ["--args", json.dumps(fields)]
                    proc = subprocess.run(command, cwd=cwd, env=env, input=raw, capture_output=True, timeout=30)
                    assert proc.returncode == 0, proc.stderr
                    response = json.loads(proc.stdout)
                    if args[0] == "login":
                        session = response["token"]
                    elif args[0] == "logout":
                        session = None
                    return response.get("result", response)

                login = cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
                assert login["account"]["username"] == "alice"
                issued = cli("mcp-token", "issue", scope=scope or "@all")
                assert issued["account"] == "alice"
                config = issued["mcp_config"]["mcpServers"]["operonsi"]
                assert config["type"] == "http" and config["url"] == mcp_url
                capability = client.get("/api/mcp-service").raise_for_status().json()["capability"]
                assert "effective_key_id" not in capability and capability["endpoint"] == config["url"]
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
    if verify is True:
        verify = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
    async with httpx.AsyncClient(headers=config["headers"], trust_env=False, verify=verify) as client:
        async with streamable_http_client(config["url"], http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                async def call(verb, **args):
                    reply = await session.call_tool("analysis__" + verb, args)
                    assert not reply.isError, reply.content
                    return json.loads(reply.content[0].text)
                yield session, call


@pytest.mark.parametrize("gateway", [("root.status,root.targets", False, r)
                                     for r in ("owner", "admin", "user")], indirect=True)
def test_each_role_reads_the_same_listener_information(gateway):
    config, web, cli, _ = gateway
    listeners = web.get("/api/status").raise_for_status().json()["listeners"]
    assert set(listeners) == {"studio"}
    assert listeners["studio"]["url"] + "/mcp" == config["url"]
    assert listeners["studio"]["url"] == str(web.base_url).rstrip("/")
    for name in ("status", "targets"):
        assert cli("root", name)["listeners"] == listeners
        response = web.post("/api/execute", json={"command": "root." + name, "args": {}})
        assert response.raise_for_status().json()["result"]["listeners"] == listeners

    async def read():
        async with connect(config) as (session, _):
            for name in ("status", "targets"):
                reply = await session.call_tool("root__" + name, {})
                assert not reply.isError, reply.content
                assert json.loads(reply.content[0].text)["listeners"] == listeners
    asyncio.run(asyncio.wait_for(read(), timeout=30))


def _group_graph(discovery, group, value):
    graph = discovery["example"]["graph"]
    node = next(n for n in graph["nodes"] if n["operator"]["operator_id"] == "table.group")
    node["params"] = {"group": group, "value": value}
    return json.dumps(graph, ensure_ascii=False)


def _http_analysis(client, verb, **args):
    request = {"command": "analysis." + verb, "args": args}
    return client.post("/api/execute", json=request).raise_for_status().json()["result"]


def _stage(client, csv, name="sample.csv"):
    client.post("/api/workspace/upload", params={"directory": "~/data/", "name": name},
                content=csv.encode("utf-8")).raise_for_status()
    return _http_analysis(client, "inspect", path="~/data/" + name, graph_inputs=True)


def _run_group(client, discovery, csv, group, value):
    graph = _group_graph(discovery, group, value)
    saved = _http_analysis(client, "save", graph=graph)
    built = _http_analysis(client, "build-files", revision=saved["revision"], files={"csv": _stage(client, csv)})
    return _http_analysis(client, "run", capsule=built["capsule_id"])


def test_published_config_to_live_analysis_and_reconnect(gateway, tmp_path):
    from runtime_assets import install

    install(tmp_path / "data")
    config, alice, cli, key_id = gateway

    async def journey():
        async with connect(config) as (session, call):
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert "account__create" not in names
            assert {"analysis__" + verb for verb in "discover save show build_files run list result export".split()} <= names
            assert "analysis__build" not in names
            graph = _group_graph(await call("discover"), "地区", "净额")
            saved = await call("save", graph=graph)
            assert (await call("show", revision=saved["revision"]))["graph"] == saved["graph"]
            raw = {"csv": '地区,净额\n"南,区",9\n北,-2\n北,\n北,6\n'}
            file = await asyncio.to_thread(_stage, alice, raw["csv"])
            built = await call("build_files", revision=saved["revision"], files={"csv": file})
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
            again = await call("run", capsule=capsule)
            assert again["capsule_id"] == capsule and again["revision"] == saved["revision"]
            assert again["result"] == record["result"] and again["run_id"] != record["run_id"]
            assert again["steps"] == record["steps"] and again["result_sha256"] == record["result_sha256"]

    assert cli("logout")["ok"]
    assert cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")["account"]["is_owner"]
    issued = cli("mcp-token", "issue", "--account", "owner", "--scope", "@results")
    owner_config = issued["mcp_config"]["mcpServers"]["operonsi"]

    async def owner_history():
        async with connect(owner_config) as (_, call):
            return await call("list")

    verify = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
    with httpx.Client(base_url=alice.base_url, trust_env=False, timeout=5, verify=verify) as owner:
        auth = owner.post("/api/auth/login", json={"account": "owner", "password": "Owner-Test-12345"})
        owner.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["token"]
        assert key_id not in owner.get("/api/mcp-service").raise_for_status().text
        for client in (alice, owner):
            assert client.post("/api/mcp-service", json={"key_id": key_id}).status_code in (404, 405)
            assert "effective_key_id" not in client.get("/api/mcp-service").json()["capability"]
        assert issued["key_id"] not in alice.get("/api/mcp-service").raise_for_status().text
        asyncio.run(asyncio.wait_for(journey(), timeout=30))
        empty = {"graphs": [], "capsules": []}
        assert _http_analysis(owner, "list") == asyncio.run(asyncio.wait_for(owner_history(), timeout=15)) == empty
        assert cli("mcp-token", "revoke", issued["key_id"])["revoked"]
        assert owner.post("/mcp", headers=owner_config["headers"], json={}).status_code == 401
        assert not alice.post("/mcp", headers=config["headers"], json={}).status_code == 401
    revoked = alice.post("/api/execute", json={"command": "mcp-token.revoke", "args": {"key_id": key_id}})
    assert revoked.raise_for_status().json()["result"]["revoked"]
    assert alice.post("/mcp", headers=config["headers"], json={}).status_code == 401


@pytest.mark.parametrize("gateway", [("@analysis", True)], indirect=True)
def test_tls_studio_api_and_scoped_mcp_share_the_same_url(gateway, tmp_path):
    from runtime_assets import install

    install(tmp_path / "data")
    config, alice, cli, key_id = gateway
    url = config["url"]
    assert url.startswith("https://")
    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
        httpx.get(url, trust_env=False)
    assert alice.get("/").status_code == 200
    assert "root" not in alice.get("/ready").json()
    assert alice.get("/api/mcp-service").json()["capability"]["endpoint"] == url
    verify = ssl.create_default_context(cafile=str(tmp_path / "data/tls/ca.pem"))

    async def journey():
        async with connect(config, verify) as (session, call):
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert names == {"analysis__discover", "analysis__list", "analysis__result", "analysis__export"}
            discovery = await call("discover")
            result = await asyncio.to_thread(_run_group, alice, discovery, "store,actual\nwest,5\nwest,8", "store", "actual")
            assert result["steps"][0]["outputs"]["groups"] == [
                {"group": "west", "count": 2, "sum": 13, "mean": 6.5}]
        async with connect(config, verify) as (_, call):
            assert await call("result", capsule=result["capsule_id"], run=result["run_id"]) == result

    asyncio.run(asyncio.wait_for(journey(), timeout=30))
    cli("mcp-token", "revoke", key_id)
    assert alice.post("/mcp", headers=config["headers"], json={}).status_code == 401


@pytest.mark.parametrize("gateway", [("root.targets", False)], indirect=True)
def test_delegated_address_registration_is_unavailable_without_contacting_a_peer(gateway):
    config, alice, cli, _ = gateway
    targets = cli("root", "targets")
    assert all(row["local"] for row in targets["targets"])

    async def read():
        async with connect(config) as (session, _):
            assert {t.name for t in (await session.list_tools()).tools} == {"root__targets"}
            response = await session.call_tool("root__targets", {})
            assert not response.isError
            assert all(row["local"] for row in json.loads(response.content[0].text)["targets"])

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
        for command in ("remote.add", "remote.show", "remote.check", "analysis.delegate"):
            response = alice.post("/api/execute", json={"command": command, "args": {"target": origin}})
            assert response.status_code == 404
        asyncio.run(asyncio.wait_for(read(), timeout=30))
        assert _http_analysis(alice, "list") == {"graphs": [], "capsules": []}
        listener.setblocking(False)
        with pytest.raises(BlockingIOError):
            listener.accept()


@pytest.mark.parametrize("gateway", [("@analysis", True)], indirect=True)
def test_direct_tls_login_keeps_runs_at_the_host(gateway, tmp_path, tmp_path_factory):
    from fastapi.testclient import TestClient
    from operonsi.accounts import Accounts
    from src.web.v0 import create_app

    from runtime_assets import install

    install(tmp_path / "data")
    config, _, _, _ = gateway
    source = tmp_path_factory.mktemp("source")
    accounts = Accounts(source / "data", source / "secrets")
    accounts.create("alice", password="Local-Test-12345")
    history = {"command": "analysis.list", "args": {}}
    with TestClient(create_app(source)) as local:
        login = local.post("/api/auth/login", json={"account": "alice", "password": "Local-Test-12345"})
        local.headers["Authorization"] = "Bearer " + login.json()["token"]
        origin = str(gateway[1].base_url).rstrip("/")
        verify = ssl.create_default_context(cafile=str(tmp_path / "data/tls/ca.pem"))
        with httpx.Client(base_url=origin, verify=verify, trust_env=False) as peer:
            page = peer.get("/")
            assert page.status_code == 200 and "login-form" in page.text
            assert not {"authorization", "cookie", "referer"}.intersection(page.request.headers)
            assert peer.post("/api/execute", json=history).status_code == 401
            signed = peer.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
            peer.headers["Authorization"] = "Bearer " + signed.json()["token"]
            assert peer.post("/api/execute", json=history).json()["result"]["capsules"] == []
            result = _run_group(peer, _http_analysis(peer, "discover"), "门店,收入\n西,4\n西,8", "门店", "收入")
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


@pytest.mark.skipif(not os.environ.get('OPERONSI_TEST_WINDOWS_PYTHON'), reason='opt-in Windows client from WSL')
@pytest.mark.parametrize('gateway', [('@results', False), ('@results', True)], indirect=True)
def test_windows_client_reads_linux_run_after_reconnect(gateway, tmp_path):
    from runtime_assets import install

    install(tmp_path / 'data')
    config, _, cli, key_id = gateway
    assert sys.platform == 'linux'
    script = subprocess.check_output(['wslpath', '-w', str(Path(__file__).resolve())], text=True).strip()
    command = [os.environ['OPERONSI_TEST_WINDOWS_PYTHON'], '-B', script]

    def windows(action):
        # Only a read-only configuration and the public CA cross stdin, never the CSV or its IDs.
        ca = Path(os.environ["SSL_CERT_FILE"])
        payload = {"config": config, "ca": ca.read_text() if ca.is_file() else None}
        proc = subprocess.run([*command, action], input=json.dumps(payload), capture_output=True,
                              encoding='utf-8', errors='replace', timeout=45)
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    graph = _group_graph(cli('analysis', 'discover'), '门店', '收入')
    saved = cli('analysis', 'save', '--graph', graph)
    inputs = json.dumps({'csv': '门店,收入,备注\n西,7,linux-only\n西,5,\n'})
    item = _stage(gateway[1], json.loads(inputs)["csv"])
    built = cli("analysis", "build-files", revision=saved["revision"], files={"csv": item})
    record = cli('analysis', 'run', '--capsule', built['capsule_id'])
    assert record['steps'][0]['outputs']['groups'] == [
        {'group': '西', 'count': 2, 'sum': 12, 'mean': 6}]
    before = cli('analysis', 'list')
    observed = windows('recover')
    assert 'linux-only' not in json.dumps(observed)
    assert observed['record'] == record
    assert observed['bundle'] == cli('analysis', 'export', '--capsule', record['capsule_id'], '--run', record['run_id'])
    assert cli('analysis', 'list') == before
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

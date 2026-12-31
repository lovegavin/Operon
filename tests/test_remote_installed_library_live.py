"""Optional dedicated installation trial for docs/protocol/{operator-library,asset-plan,asset-library}.md."""

import base64
from contextlib import contextmanager
import hashlib
import inspect
import json
import os
from pathlib import Path, PurePosixPath
import queue
import re
import shlex
import ssl
import subprocess
import sys
import threading

import httpx
import pytest

from operonsi.libraries import read_library_wheel
from library_fixtures import legacy_wheel
from sales_library import RUNTIME, RUNTIME_REF
from scripts.build_operator_runtime import FILENAME, SHA256, SIZE
from test_codex_asset_plan_live import _detail
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import BUNDLE, HOST, SHA, SSH, Peer, _login
from test_codex_queue_live import _select
from test_selected_library_assets import FILES, NAME, VERSION, _approved, _source
from test_supplied_library_live import _execute, approved_supply


PYTHON = "OperonSI/python/bin/python3"
ROUTES = {"/" + name + ".csv": FILES[name] for name in ("prices", "totals")}
OPERATORS = ["count", "empty", "total"]


def _origin(routes):
    """Run in a disposable directory on the same machine as the temporary host."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json
    from pathlib import Path
    import ssl
    import sys
    from tempfile import TemporaryDirectory
    import threading

    from operonsi.root_maintenance import tls_rotate

    calls = []

    class Source(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            if self.path not in routes:
                self.send_error(404)
                return
            raw = routes[self.path]
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    with TemporaryDirectory(prefix="origin-", dir=".") as private:
        tls_rotate(Path(private))
        tls = Path(private) / "tls"
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls / "server.pem", tls / "server.key")
        with ThreadingHTTPServer(("127.0.0.1", 0), Source) as server:
            server.socket = context.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                print(json.dumps([server.server_port, Path(private).name]), flush=True)
                if sys.platform.startswith("linux"):
                    import select
                    select.select([sys.stdin], [], [], 420)
                else:
                    sys.stdin.readline()
            finally:
                server.shutdown()
                thread.join(10)
    print(json.dumps(calls), flush=True)


def _program():
    return inspect.getsource(_origin) + "\n_origin(" + repr(ROUTES) + ")\n"


@contextmanager
def _mirror(command, *, cwd=None):
    with subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, encoding="utf-8") as proc:
        first = queue.Queue()
        reader = threading.Thread(target=lambda: first.put(proc.stdout.readline()), daemon=True)
        reader.start()
        calls = []
        try:
            try:
                line = first.get(timeout=35)
            except queue.Empty:
                pytest.fail("Temporary HTTPS origin did not start", pytrace=False)
            port, folder = json.loads(line)
            assert type(port) is int and 0 < port <= 65535 and re.fullmatch("origin-[a-z0-9_]+", folder)
            yield f"https://127.0.0.1:{port}", folder + "/tls/ca.pem", calls
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
                pytest.fail("Temporary HTTPS origin did not stop", pytrace=False)
            reader.join(timeout=5)
        assert proc.returncode == 0
        calls.extend(json.loads(proc.stdout.readline()))


def _wheel(tmp_path, url):
    source = tmp_path / NAME
    _source(source, url, union=True)
    return Path(legacy_wheel(source))


def test_disposable_origin_exposes_only_the_selected_downloads(tmp_path):
    local = f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r})\n"
    with _mirror([sys.executable, "-I", "-B", "-c", local + _program()], cwd=tmp_path) as (url, ca, calls):
        wheel = _wheel(tmp_path, url)
        package = read_library_wheel(wheel)
        assert package["name"] == NAME and package["version"] == VERSION
        plan = json.loads(package["files"]["asset-plan.json"])
        declared = {s["url"] for entry in plan["entries"] for s in entry["sources"] if s["kind"] == "https"}
        runtime, = [entry for entry in plan["entries"] if entry["id"] == RUNTIME]
        assert runtime["sha256"] == SHA256 and runtime["size"] == SIZE
        assert runtime["sources"] == [{"kind": "local", "path": FILENAME, "mode": "hardlink"}]
        assert declared == {url + route for route in ROUTES}
        verify = ssl.create_default_context(cafile=str(tmp_path / ca))
        with httpx.Client(verify=verify, trust_env=False, timeout=5) as client:
            for route, expected in ROUTES.items():
                assert client.get(url + route).raise_for_status().content == expected
            assert client.get(url + "/regions.csv").status_code == 404
    assert calls == [*ROUTES, "/regions.csv"] and not (tmp_path / ca).exists()


@contextmanager
def _peer_mirror(peer):
    command = peer.prefix + "exec " + shlex.join([PYTHON, "-I", "-B", "-c", _program()])
    with _mirror([*SSH, "-o", "ClearAllForwardings=yes", HOST, command]) as (url, ca, calls):
        original = peer.prefix
        try:
            peer.prefix += f'export OPERONSI_ASSET_CA_BUNDLE="$PWD/{ca}"; '
            yield url, calls
        finally:
            peer.prefix = original


def _stock(raw, prepare, filename, digest, size):
    """Use the supplied ZIP and synthetic CSV only inside the new trial's workspace."""
    from hashlib import sha256
    from pathlib import Path
    from operonsi.accounts import Accounts

    data = Path.cwd() / "OperonSI/workspace/data"
    workspace = Accounts.workspace_directory(data, "supplier")
    original = Path.cwd().parent / filename
    assert original.resolve() == original and original.stat().st_size == size
    runtime = original.read_bytes()
    assert sha256(runtime).hexdigest() == digest
    for source, content in ((workspace / "现有/regions.csv", raw), (workspace / filename, runtime)):
        blob = data / "assets/blobs" / sha256(content).hexdigest()
        assert data.resolve() == data and source.resolve() == source and blob.resolve() == blob
        if prepare:
            assert not (data / "assets/store.json").exists() and not blob.exists()
            source.parent.mkdir(parents=True, exist_ok=True)
            with source.open("xb") as stream:
                stream.write(content)
        else:
            assert source.samefile(blob) and source.read_bytes() == content
            source.unlink()
            assert not source.exists() and blob.read_bytes() == content
    assert sha256(original.read_bytes()).hexdigest() == digest


def _stage(peer, prepare):
    args = FILES["regions"], prepare, FILENAME, SHA256, SIZE
    script = inspect.getsource(_stock) + f"\n_stock(*{args!r})\n"
    peer.shell(PYTHON + " -I -B -X utf8 -", stdin=script, label="independent supplier files")


def _install(peer, wheel, owner):
    raw = wheel.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    name = shlex.quote(wheel.name)
    peer.shell(f"set -C; base64 -d > {name}; sha256sum --status -c - <<'CHECK'\n{digest}  {name}\nCHECK\n",
               stdin=base64.b64encode(raw).decode("ascii"), label="verify transferred library")
    grant = peer.cli("elevated", "issue", "--purpose", "library-installer.install",
                     "--password-stdin", stdin=owner + "\n")
    result = peer.cli("library-installer", "install", "--file", wheel.name, ticket=grant["token"])
    assert (result["name"], result["version"], result["digest"]) == (NAME, VERSION, digest)
    return digest


def _approve(admin, root, plan, password):
    material = admin.post("/api/plans", json={"document": plan}).raise_for_status().json()
    folder = PurePosixPath(root) / "data/workspaces/supplier/plans"
    path = PurePosixPath(material["path"])
    assert material["account"] == "supplier" and path.parent == folder and ".." not in path.parts
    task = approved_supply(admin, str(path), plan, password)
    assert task["state"] == "succeeded", (task.get("error") or {}).get("code")
    return task


@contextmanager
def _scope(peer, web, scope):
    config, key = _select(peer.cli, web, scope, account="analyst")
    try:
        assert config["url"] == web.get("/api/status").raise_for_status().json()["listeners"]["mcp"]["url"]
        yield config
    finally:
        peer.cli("mcp-token", "revoke", key)
        assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401


def _journey(peer, tmp_path, record_property, mirror):
    cli = peer.cli
    cli("account", "bootstrap-token")
    owner = cli("account", "bootstrap", "--user", "owner", "--token-file")

    def login(account, password):
        assert cli("login", "--user", account, "--password-stdin", stdin=password + "\n")["logged_in"]

    def create(account, role):
        grant = cli("elevated", "issue", "--purpose", "account.create", "--password-stdin", stdin=owner + "\n")
        return cli("account", "create", account, "--role", role, ticket=grant["token"])

    login("owner", owner)
    supplier, analyst, other = create("supplier", "admin"), create("analyst", "agent"), create("other", "agent")
    with mirror(peer) as (url, calls):
        digest = _install(peer, _wheel(tmp_path, url), owner)
        cli("logout")
        login("other", other)
        names = ",".join(reversed(OPERATORS))
        second = cli("asset", "resolve", "--library", NAME, "--version", VERSION,
                     "--operators", names, "--save")["receipt"]["detail"]["plan"]
        other_ref, = cli("asset", "list")["receipt"]["detail"]["verification_refs"]
        assert other_ref == _approved(second)
        cli("logout")
        login("owner", owner)
        with peer.gateway() as (web, root):
            _login(web, "owner", owner)
            with _scope(peer, web, "asset.resolve,asset.list") as config:
                with _codex(config, tmp_path / "指定库版", family="asset") as (tools, call):
                    assert set(tools) == {"asset__list", "asset__resolve"}
                    selected = call("resolve", library=NAME, version=VERSION, operators=",".join(OPERATORS), save=True)
                    first = _detail(selected, root)["plan"]
                    ref, = _detail(call("list"), root)["verification_refs"]
                    assert ref == _approved(first) and ref["plan_id"] != other_ref["plan_id"]
                    assert first["source"]["library_version"] == VERSION
                    assert sorted(first["operators"]) == [f"{NAME}@{VERSION}:{op}" for op in OPERATORS]
                    assert first["operators"][f"{NAME}@{VERSION}:empty"] == [RUNTIME_REF]
                    assert [e["id"] for e in first["entries"]] == sorted([*FILES, RUNTIME])
                    assert all(first[field] == second[field] for field in ("operators", "entries", "source"))

            with _scope(peer, web, "analysis.verify-assets") as config:
                with _codex(config, tmp_path / "供给前后") as (tools, call):
                    assert set(tools) == {"analysis__verify_assets"}
                    denied = call("verify_assets", **other_ref)
                    assert denied["isError"] and "asset_plan_not_found" in denied["content"][0]["text"]
                    before = _payload(call("verify_assets", **ref))
                    assert before["entry_count"] == 4 and before["verified_count"] == 0
                    with httpx.Client(base_url=web.base_url, trust_env=False, timeout=30) as user:
                        _login(user, "analyst", analyst)
                        assert _execute(user, "analysis.verify-assets", **ref) == before
                        command = {"command": "library-installer.deploy-assets", "args": {"plan": ref["plan_id"]}}
                        assert user.post("/api/tasks", json=command).status_code == 403
                        user.post("/api/auth/logout", json={}).raise_for_status()
                        _login(user, "supplier", supplier)
                        _stage(peer, True)
                        task = _approve(user, root, first, supplier)
                        assert task["result"]["network_downloads"] == 2
                        assert {row["id"]: row["mode"] for row in task["result"]["installed"]} == {
                            "prices": "download", "regions": "hardlink", "totals": "download", RUNTIME: "hardlink"}
                        _stage(peer, False)
                        user.post("/api/auth/logout", json={}).raise_for_status()
                    checked = _payload(call("verify_assets", **ref))
                    assert checked["verified_count"] == len(FILES) + 1 and root not in str(checked)
                    assert url not in str(checked)
                    expected = {key: hashlib.sha256(raw).hexdigest() for key, raw in FILES.items()}
                    assert {row["id"]: row["sha256"] for row in checked["entries"]} == {**expected, RUNTIME: SHA256}
            web.post("/api/auth/logout", json={}).raise_for_status()
    assert sorted(calls) == sorted(ROUTES)
    cli("logout")

    with peer.gateway() as (web, restarted):
        assert root == restarted
        _login(web, "supplier", supplier)
        query = {"request_id": task["correlation"]}
        recovered, = web.get("/api/tasks", params=query).raise_for_status().json()["tasks"]
        assert recovered == task and recovered["receipt_id"]
        repeat = _approve(web, root, second, supplier)
        assert repeat["receipt_id"] != task["receipt_id"] and repeat["task_id"] != task["task_id"]
        assert not repeat["result"]["installed"] and repeat["result"]["network_downloads"] == 0
        assert {row["id"] for row in repeat["result"]["skipped"]} == {*FILES, RUNTIME}
        assert web.get("/api/tasks", params=query).raise_for_status().json()["tasks"] == [task]
        web.post("/api/auth/logout", json={}).raise_for_status()
    login("other", other)
    reviewed = cli("analysis", "verify-assets", "--plan-id", other_ref["plan_id"],
                   "--content-sha256", other_ref["content_sha256"])
    assert reviewed["entries"] == checked["entries"] and reviewed["verified_count"] == 4
    cli("logout")
    record_property("installed_supply", json.dumps({
        "library": NAME, "version": VERSION, "wheel_sha256": digest, "operators": OPERATORS,
        "plans": [ref, other_ref], "downloads": sorted(calls), "hardlinks": ["regions", RUNTIME], "runtime_sha256": SHA256,
        "verified": [r["verified_count"] for r in (before, checked, reviewed)],
        "receipt": task["receipt_id"], "recovered": recovered["receipt_id"], "repeat": repeat["receipt_id"],
        "offline_reused": len(repeat["result"]["skipped"]), "offline_downloads": repeat["result"]["network_downloads"],
    }))


@native_client
@pytest.mark.skipif(os.environ.get("OPERONSI_TEST_REMOTE_INSTALLED_LIBRARY") != "1" or not (HOST and SHA and BUNDLE),
                    reason="Set OPERONSI_TEST_REMOTE_INSTALLED_LIBRARY=1 and select a dedicated peer with a pinned bundle")
def test_remote_installed_library(tmp_path, record_property, request):
    peer = Peer()
    record_property("trial", peer.folder)
    record_property("bundle_sha256", SHA)
    peer.prefix += f'test "$(pwd -P)" = "$HOME/{BUNDLE}/{peer.folder}"; '
    peer.shell("test ! -e OperonSI && test ! -L OperonSI", label="empty temporary trial")
    record_property("install_seconds", peer.install())
    peer.prefix += 'test ! -L OperonSI; test ! -L OperonSI/workspace; unset OPERONSI_ASSET_CA_BUNDLE; '
    request.addfinalizer(lambda: peer.shell(
        "if test -f OperonSI/workspace/data/root/session.json; then OperonSI/operonsi --json logout; fi",
        label="logout"))
    _journey(peer, tmp_path, record_property, _peer_mirror)

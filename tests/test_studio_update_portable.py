"""Run the portable Studio on an isolated loopback root. See docs/protocol/identity.md."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, nullcontext
from hashlib import file_digest, sha256
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from threading import Event
import time
import zipfile

import pytest

from operonsi import analysis, github_release as gh, studio_bootstrap as boot, studio_package, version
from operonsi.accounts import Accounts
from runtime_assets import install as install_runtime
from scripts.build_portable import _archive, build_stamp, launcher, verify_build, verify_quota_calendar
from scripts.build_portable_wheel import build_wheel


ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "nt": "abbf49382911ff96f0f86340c1b4fdc220144f3aa103db846842a71acb04d46f",
    "posix": "55f58050820a222f73965952ed138dc26f21e6b7d1c17a11e5881d58ed28574e",
}
RUNTIME_RELEASE = "1.0.2"  # pinned interpreter archive, independent of the application under test
BASE, OLD, NEW = "1.0.1", "1.0.2", version.PRODUCT
OWNER = {"account": "owner", "password": "Owner-Test-12345"}

# Only the disposable listener gets synchronization points. All versions use
# real shared-workspace uploads, URL commands and queue workers.
START = r"""
import os, time
from pathlib import Path
from operonsi import entry
from operonsi.capsules import interpreter
from src.web.v0 import commands

events = Path(os.environ.pop("OPERONSI_TEST_EVENTS"))

def mark(name, value):
    with (events / name).open("a", encoding="ascii") as stream:
        print(value, file=stream)

def hold(name):
    deadline = time.monotonic() + 90
    while not (events / ("release-" + name)).exists():
        if time.monotonic() > deadline:
            raise TimeoutError(name)
        time.sleep(.01)

execute = commands.execute
def hold_profile(root, spec, *args, **kwargs):
    if spec.id == "auth.profile":
        mark("profile", os.getpid())
        hold("request")
    return execute(root, spec, *args, **kwargs)

run = interpreter._run
def hold_step(env, operator, *args, **kwargs):
    result = run(env, operator, *args, **kwargs)
    mark("steps", operator[0]["operator_id"])
    hold("queue")
    return result

commands.execute = hold_profile
interpreter._run = hold_step
raise SystemExit(entry.main())
"""


def _site(folder):
    site, = (folder / "python").glob("Lib/site-packages" if os.name == "nt" else "lib/python*/site-packages")
    return site


def _runtime(archive, folder):
    # Only the digest-pinned baseline supplies Python and third-party dependencies.
    # Never feed a historical layout to the product's portable package validator.
    original = folder.parent / "baseline"
    original.mkdir()
    with archive.open("rb") as stream:
        assert file_digest(stream, "sha256").hexdigest() == PINS[os.name]
        stream.seek(0)
        if os.name == "nt":
            with zipfile.ZipFile(stream) as bundle:
                bundle.extractall(original)
        else:
            with tarfile.open(fileobj=stream, mode="r:gz") as bundle:
                bundle.extractall(original, filter="data")
    baseline, = original.iterdir()
    old_site = _site(baseline)
    old_info, = old_site.glob(f"*_studio-{RUNTIME_RELEASE}.dist-info")
    modules = (old_info / "top_level.txt").read_text(encoding="utf-8").splitlines()
    stamp = (old_site / baseline.name.lower() / "__build__.py").read_bytes()
    assert stamp == build_stamp(version.release_stamp(RUNTIME_RELEASE))
    removed = original / "previous-packages"
    removed.mkdir()
    for name in modules:
        assert name.isidentifier()
        (old_site / name).rename(removed / name)
    old_info.rename(removed / old_info.name)
    folder.mkdir()
    (baseline / "python").rename(folder / "python")


def _application(base, folder):
    # A freshly built pure Python wheel supplies the package and its own dist-info.
    wheel = build_wheel(base / "dist", version.release_stamp(NEW))
    site = _site(folder)
    packages = ("operonsi", "operonsi_sdk", "operonsi_library_builder", "src")
    assert all(not (site / name).exists() for name in packages)
    with zipfile.ZipFile(wheel["wheel"]) as bundle:
        bundle.extractall(site)
    # The earlier Windows interpreter archive predates the gateway time-zone dependency.
    zones = "system"
    if os.name == "nt":
        from importlib.metadata import distribution

        data = distribution("tzdata")
        zones = data.version
        for path in data.files:
            if ("__pycache__" in path.parts or ".." in path.parts
                    or path.parts[0] not in {"tzdata", f"tzdata-{zones}.dist-info"}):
                continue
            destination = site.joinpath(*path.parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path.locate(), destination)
    verify_quota_calendar([str(boot.python_for(folder)), "-I", "-B", "-X", "utf8"], folder)
    info, = site.glob("*_studio-*.dist-info")
    assert info.name == f"operonsi_studio-{NEW}.dist-info"
    assert (site / "operonsi/__build__.py").read_bytes() == build_stamp(version.release_stamp(NEW))
    sources = {}
    for package in packages:
        for path in (site / package).rglob("*"):
            if path.is_file() and path.name != "__build__.py":
                relative = path.relative_to(site)
                assert path.read_bytes() == (ROOT / relative).read_bytes()
                sources[relative.as_posix()] = gh.file_digest(path)
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(ROOT / name, folder / name)
    shutil.copytree(ROOT / "THIRD_PARTY_NOTICES", folder / "THIRD_PARTY_NOTICES")
    launcher(folder, "operonsi", "-m operonsi.entry")
    launcher(folder, "studio", "-m operonsi.entry host serve --open")
    manifest = json.dumps(sources, sort_keys=True, separators=(",", ":")).encode()
    return {"wheel_sha256": wheel["sha256"], "distribution": info.name, "source_files": len(sources),
            "quota_month_boundary": "America/Los_Angeles", "tzdata": zones,
            "source_manifest_sha256": sha256(manifest).hexdigest()}


@pytest.fixture(scope="module")
def packages():
    if not os.environ.get("OPERONSI_TEST_STUDIO_ARCHIVE"):
        pytest.skip("Set OPERONSI_TEST_STUDIO_ARCHIVE to this platform's original Studio 1.0.2 archive")
    archive = Path(os.environ["OPERONSI_TEST_STUDIO_ARCHIVE"])
    assert version.PRODUCT == NEW
    with TemporaryDirectory(prefix="opu-build-") as directory:
        base = Path(directory).resolve()
        folder = base / "OperonSI"
        _runtime(archive, folder)
        sources = _application(base, folder)
        assert not (folder / "workspace").exists()
        worker = _site(folder) / "operonsi/studio_worker.py"
        filename = f"operonsi-{NEW}-portable-{studio_package.portable_suffix()}"
        good, broken = (base / name / filename for name in ("good", "broken"))
        good.parent.mkdir()
        broken.parent.mkdir()
        _archive(folder, good, os.name == "nt")
        sources["build_member"] = verify_build(good, version.release_stamp(NEW))
        # The archive is valid. Only the candidate worker fails when started.
        source = worker.read_text(encoding="utf-8")
        entry = 'if __name__ == "__main__":\n'
        assert source.count(entry) == 1
        worker.write_text(source.replace(entry, entry + "    raise SystemExit(31)\n"), encoding="utf-8")
        _archive(folder, broken, os.name == "nt")
        assert verify_build(broken, version.release_stamp(NEW)) == sources["build_member"]
        assert gh.file_digest(archive) == PINS[os.name]
        yield good, broken, sources


def _test_version(folder, previous, product):
    # Simulate an older installation in the private test directory only.
    site = _site(folder)
    for path, key, template in (
        (site / "operonsi/version.py", "PRODUCT", 'PRODUCT = "{}"'),
        (site / f"operonsi_studio-{previous}.dist-info/METADATA", "Version", "Version: {}"),
    ):
        original = path.read_bytes()
        expected = template.format(previous).encode()
        assert expected in original.splitlines(), key
        path.write_bytes(original.replace(expected, template.format(product).encode(), 1))
    (site / f"operonsi_studio-{previous}.dist-info").rename(site / f"operonsi_studio-{product}.dist-info")
    (site / "operonsi/__build__.py").write_bytes(build_stamp(version.release_stamp(product)))


def _old_installation(package, folder, intermediate=None):
    studio_package.unpack(package, folder)
    _test_version(folder, NEW, OLD)
    if intermediate:
        _archive(folder, intermediate, os.name == "nt")
        verify_build(intermediate, version.release_stamp(OLD))
        _test_version(folder, OLD, BASE)
    root = folder / "workspace"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    issued = accounts.bootstrap(OWNER["account"])
    accounts.change_password(OWNER["account"], issued["password"], OWNER["password"])
    owner = issued["account"]
    return root, analysis.Workspace(accounts.data_root, owner, root=root)


def _read(events, name):
    path = events / name
    return path.read_text(encoding="ascii").splitlines() if path.exists() else []


def _release(events, name):
    (events / ("release-" + name)).touch()


def _wait(process, function, accept, *, startup=False, timeout=75):
    until = time.monotonic() + timeout
    value = None
    while time.monotonic() < until:
        assert process.poll() is None, process.returncode
        try:
            value = function()
        except (OSError, http.client.HTTPException):
            if not startup:
                raise
        else:
            if accept(value):
                return value
        time.sleep(.035)
    pytest.fail(f"Timed out waiting for Studio, last response {value}")


class Client:
    def __init__(self, port, process, root, initial):
        self.port, self.process, self.root = port, process, root
        self.versions = {initial, OLD, NEW}
        self.token = None
        self.context = ssl.create_default_context(cafile=str(root / "data/OperonSI-Trust.cer"))

    def request(self, path, body=None, *, headers=None, timeout=10, connection=None, status=200):
        if connection is None:
            transport = closing(http.client.HTTPSConnection("127.0.0.1", self.port, context=self.context, timeout=timeout))
        else:
            transport = nullcontext(connection)
        with transport as connection:
            if headers is None:
                headers = {"Content-Type": "application/json"}
                if body is not None:
                    body = json.dumps(body)
            if self.token:
                headers["Authorization"] = "Bearer " + self.token
            connection.request("GET" if body is None else "POST", path, body, headers)
            response = connection.getresponse()
            result = json.loads(response.read())
            assert response.status == status, (path, response.status, result.get("error"))
            if path == "/ready":
                assert response.getheader("X-OperonSI-Pid") == str(self.process.pid)
                assert result["ok"] and "root" not in result
                assert result["build"] in {version.release_stamp(v) for v in self.versions}
            if path == "/api/bootstrap":
                assert result["authenticated"] is True
                product = result["product"]
                assert product["version"] in self.versions
                assert product["build"] == version.release_stamp(product["version"])
            return result

    def execute(self, command, **args):
        reply = self.request("/api/execute", {"command": command, "args": args}, timeout=100)
        assert reply["ok"], (command, reply.get("error"))
        return reply["result"]

    def until(self, function, accept):
        return _wait(self.process, function, accept)

    def transition(self, initial, transient, final, events):
        def observed(result):
            state = result["state"]
            if not events or events[-1] != state:
                events.append(state)
            assert state in transient or state == final, result
            return state == final
        if observed(initial):
            return initial
        return self.until(lambda: self.execute("studio.package", action="status"), observed)


@contextmanager
def _studio(folder, root, events, initial=OLD):
    psutil = pytest.importorskip("psutil")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {key: val for key, val in os.environ.items() if not key.startswith("OPERONSI_")}
    env.update(OPERONSI_ROOT=str(root), OPERONSI_TEST_EVENTS=str(events))
    command = [str(boot.python_for(folder)), "-I", "-B", "-X", "utf8"]
    from operonsi.lan_identity import ensure_identity
    ensure_identity(root, ["127.0.0.1"])
    process = subprocess.Popen([*command, "-c", START, "host", "serve", "--host", "127.0.0.1", "--port", str(port),
                                "--password-stdin"], cwd=folder, env=env, stdin=subprocess.PIPE)
    process.stdin.write((OWNER["account"] + "\n" + OWNER["password"] + "\n").encode())
    process.stdin.flush()
    client = Client(port, process, root, initial)
    try:
        ready = _wait(process, lambda: client.request("/ready"), lambda r: r.get("ok"), startup=True)
        assert ready["build"] == version.release_stamp(initial)
        client.token = client.request("/api/auth/login", OWNER)["token"]
        assert client.request("/api/bootstrap")["product"]["version"] == initial
        yield client, env
    finally:
        for gate in ("request", "queue"):
            _release(events, gate)
        if process.poll() is None:
            children = psutil.Process(process.pid).children(recursive=True)
            process.terminate()
            try:
                process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            for child in children:
                try:
                    if child.is_running():
                        child.kill()
                except psutil.NoSuchProcess:
                    pass
            psutil.wait_procs(children, timeout=5)


def _upload(client, package, digest, states):
    headers = {"Content-Type": "application/octet-stream", "Content-Length": str(package.stat().st_size)}
    endpoint = "/api/workspace/upload?directory=%40root%2Froot-packages&name=" + package.name
    with package.open("rb") as stream:
        uploaded = client.request(endpoint, stream, headers=headers, status=201, timeout=120)
    path = "@root/root-packages/" + package.name
    assert uploaded["path"] == path and uploaded["bytes"] == package.stat().st_size
    args = {"path": path, **({"sha256": digest} if digest else {})}
    state = client.execute("studio.package", action="import", **args)
    return client.transition(state, {"uploading", "verifying"}, "available", states)


def _traffic(client, path, ready, switching, switched, stop):
    # Keep two authenticated sockets alive across the switch. A fresh connection
    # to /ready keeps probing the listener without burning three ephemeral ports
    # per round on hosts with a small dynamic port range. No retries on any lane.
    counts = {"before": 0, "during": 0, "after": 0}
    longest = 0
    versions = []
    fresh = path == "/ready"
    transport = nullcontext() if fresh else closing(http.client.HTTPSConnection("127.0.0.1", client.port, context=client.context, timeout=10))
    with transport as connection:
        if not fresh:
            connection.connect()
            connection.auto_open = False
            original = connection.sock
        while not stop.is_set():
            phase = "after" if switched.is_set() else ("during" if switching.is_set() else "before")
            started = time.monotonic_ns()
            body = {"language": "en"} if path == "/api/preferences" else None
            data = client.request(path, body, connection=connection)
            longest = max(longest, time.monotonic_ns() - started)
            if not fresh:
                assert connection.sock is original and original.fileno() >= 0
            if body:
                assert data["preferences"]["language"] == "en"
            if path == "/api/bootstrap":
                product = data["product"]["version"]
                if not versions or versions[-1] != product:
                    versions.append(product)
            counts[phase] += 1
            ready.set()
            if counts["after"] >= 5:
                break
            stop.wait(.005)
    return {"path": path, "responses": counts, "connections": sum(counts.values()) if fresh else 1,
            "max_ms": round(longest / 1e6, 3), "versions": versions}


def _relay_profile(client, waiting, resume):
    # The worker authenticates before asking for the body. A 100 response
    # confirms the first worker has accepted the call before the next switch.
    connection = http.client.HTTPSConnection("127.0.0.1", client.port, context=client.context, timeout=100)
    try:
        body = json.dumps({"command": "auth.profile", "args": {}}).encode()
        connection.putrequest("POST", "/api/execute")
        connection.putheader("Content-Length", str(len(body)))
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Authorization", "Bearer " + client.token)
        connection.putheader("Expect", "100-continue")
        connection.endheaders()
        with connection.sock.makefile("rb") as stream:
            assert stream.readline().split()[:2] == [b"HTTP/1.1", b"100"]
            assert stream.readline() == b"\r\n"
        waiting.set()
        assert resume.wait(90)
        connection.send(body)
        response = connection.getresponse()
        reply = json.loads(response.read())
        assert response.status == 200 and reply["ok"], reply.get("error")
        return reply["result"]
    finally:
        connection.close()


def _switch(client, confirm, rollback, events, states, *, previous=OLD, target=NEW, relay=None):
    expected = previous if rollback else target
    stop, switching, switched = Event(), Event(), Event()
    endpoints = ("/ready", "/api/bootstrap", "/api/preferences")
    with ThreadPoolExecutor(max_workers=1 + len(endpoints)) as pool:
        waiting, resume = Event(), Event()
        if relay is None:
            pending = pool.submit(client.execute, "auth.profile")
        else:
            pending = pool.submit(_relay_profile, client, waiting, resume)
        try:
            if relay is None:
                client.until(lambda: _read(events, "profile"), bool)
            elif not waiting.wait(10):
                pending.result(timeout=1)
                pytest.fail("The worker never requested the POST body")
            probes = []
            for path in endpoints:
                ready = Event()
                future = pool.submit(_traffic, client, path, ready, switching, switched, stop)
                if not ready.wait(10):
                    future.result(timeout=1)
                    pytest.fail(f"No initial response for {path}")
                probes.append(future)
            assert not pending.done()
            begin = time.monotonic_ns()
            switching.set()
            start = client.execute("studio.package", action="install", confirmation=confirm)
            assert start["state"] == "switching", start
            result = client.transition(start, {"switching"}, "rolled_back" if rollback else "updated", states)
            duration = round((time.monotonic_ns() - begin) / 1e6, 3)
            assert result["installed"] == expected and result["in_place"], result
            assert client.request("/api/bootstrap")["product"]["version"] == expected
            assert client.request("/ready")["build"] == version.release_stamp(expected)
            switched.set()
            traffic = [future.result(timeout=15) for future in probes]
            for row in traffic:
                counts = row["responses"]
                assert counts["before"] > 0 and counts["during"] > 0 and counts["after"] == 5
                if row["path"] == "/api/bootstrap":
                    assert row["versions"] == ([previous] if rollback else [previous, target])
            assert not pending.done(), "The original request ended before the release signal"
            if relay is not None:
                assert relay.is_running(), "The worker exited despite an unfinished request"
        finally:
            stop.set()
            resume.set()
            _release(events, "request")
        profile = pending.result(timeout=10)
        assert profile["username"] == OWNER["account"] and profile["role"] == "admin" and profile["is_owner"]
        assert _read(events, "profile") == [str(client.process.pid)]
        if relay is not None:
            client.until(relay.is_running, lambda alive: not alive)
        return result, {"switch_ms": duration, "traffic": traffic, "inflight_completed": True}


def _start_queue(client, workspace, events):
    # The declared runtime is a separate asset, never the Studio Python.
    runtime = install_runtime(workspace.data)
    example = analysis.discover()["example"]
    graph = example["graph"]
    revision = workspace.save(json.dumps(graph))["revision"]
    capsule = workspace.build(revision, json.dumps(example["inputs"]))["capsule_id"]
    jobs = []
    for key in ("before-switch", "next-worker"):
        job = client.execute("analysis.submit", capsule=capsule, request_id=key)
        assert job["state"] == "queued"
        jobs.append(job["run_id"])
        if len(jobs) == 1:
            client.until(lambda: _read(events, "steps"), bool)
            assert client.execute("analysis.status", run=jobs[0])["state"] == "started"
    assert jobs[0] != jobs[1]
    return {"capsule": capsule, "runs": jobs, "runtime_sha256": runtime["sha256"],
            "operators": [node["operator"]["operator_id"] for node in graph["nodes"]]}


def _finish_queue(client, events, queue):
    capsule, runs = queue["capsule"], queue["runs"]
    assert client.execute("analysis.status", run=runs[0])["state"] == "started"
    assert client.execute("analysis.status", run=runs[1])["state"] == "queued"
    assert _read(events, "steps") == queue["operators"][:1]
    _release(events, "queue")
    for run in runs:
        final = client.until(lambda: client.execute("analysis.status", run=run),
                             lambda j: j["state"] not in ("queued", "started"))
        assert final["state"] == "succeeded", final
        result = client.execute("analysis.result", capsule=capsule, run=run)
        assert result["run_id"] == run
        assert [step["operator"]["operator_id"] for step in result["steps"]] == queue["operators"]
    # A duplicate submission must retrieve the original record without replay.
    same = client.execute("analysis.submit", capsule=capsule, request_id="before-switch")
    assert same["run_id"] == runs[0] and same["state"] == "succeeded"
    jobs = client.execute("analysis.jobs")["jobs"]
    assert [job["run_id"] for job in jobs] == runs
    assert _read(events, "steps") == queue["operators"]
    queue["original_worker_steps"] = _read(events, "steps")


def _active_worker(client, folder):
    import psutil

    executable = boot.python_for(boot.active(folder)).resolve()
    worker, = (child for child in psutil.Process(client.process.pid).children()
               if Path(child.exe()).resolve() == executable)
    return worker


def _install_intermediate(client, folder, intermediate, events):
    states = []
    digest = gh.file_digest(intermediate)
    ready = _upload(client, intermediate, digest, states)
    assert "verifying" in states and ready["in_place"]
    assert ready["installed"] == BASE and ready["latest"] == OLD
    assert ready["latest_build"] == version.release_stamp(OLD)
    assert ready["source"] == "shared" and ready["checksum_supplied"]
    assert ready["filename"] == intermediate.name and ready["bytes"] == intermediate.stat().st_size
    confirm = {n: ready[n] for n in ("tag", "sha256")}
    assert confirm == {"tag": "studio-v" + OLD, "sha256": digest}
    result, trace = _switch(client, confirm, False, events, states, previous=BASE, target=OLD)
    assert boot.active(folder) != folder
    worker = _active_worker(client, folder)
    return worker, {"states": states, "available": ready, "receipt": result, "pid": worker.pid, **trace}


def _issue_scoped_keys(client):
    return {kind: {scope: client.execute(kind + "-token.issue", scope=scope)
                   for scope in ("studio.package", "asset.inventory")} for kind in ("api", "mcp")}


def _check_scoped_access(client, keys, *, installed, revoke=False):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    import httpx

    origin = f"https://127.0.0.1:{client.port}"
    authorized = "studio.package"
    other = "asset.inventory"

    def bearer(key):
        return {"Authorization": "Bearer " + key}

    async def read_mcp(key):
        async with httpx.AsyncClient(headers=bearer(key), trust_env=False, verify=client.context) as http:
            async with streamable_http_client(origin + "/mcp", http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    reply = await session.call_tool("studio__package", {"action": "status"})
                    return reply.isError, json.loads(reply.content[0].text)

    with httpx.Client(base_url=origin, trust_env=False, verify=client.context) as http:
        def status(key):
            return http.post("/api/execute", headers=bearer(key),
                             json={"command": authorized, "args": {"action": "status"}})

        api, mcp = keys["api"], keys["mcp"]
        state = status(api[authorized]["key"]).raise_for_status().json()["result"]
        assert state["installed"] == installed and state["in_place"]
        assert status(api[other]["key"]).status_code == 403
        assert status(mcp[authorized]["key"]).status_code == 401
        for key in (api[authorized]["key"], api[other]["key"]):
            assert http.post("/mcp", headers=bearer(key), json={}).status_code == 401
            assert http.get("/api/studio/update", headers=bearer(key)).status_code == 403
        failed, actual = asyncio.run(read_mcp(mcp[authorized]["key"]))
        assert not failed and actual == state
        failed, denied = asyncio.run(read_mcp(mcp[other]["key"]))
        assert failed and denied["error"]["code"] == "scope_denied"
        if revoke:
            for kind in keys:
                client.execute(kind + "-token.revoke", key_id=keys[kind][authorized]["key_id"])
            assert status(api[authorized]["key"]).status_code == 401
            assert http.post("/mcp", headers=bearer(mcp[authorized]["key"]), json={}).status_code == 401


def _gateway_identity(client):
    url = f"https://127.0.0.1:{client.port}"
    status = client.request("/api/status")
    assert status["listeners"] == {"studio": {"host": "127.0.0.1", "port": client.port, "scheme": "https", "url": url}}
    capability = client.request("/api/mcp-service")["capability"]
    assert capability["mode"] == "personal" and capability["endpoint"] == url + "/mcp"
    with closing(http.client.HTTPSConnection("127.0.0.1", client.port, context=client.context, timeout=5)) as mcp:
        mcp.request("POST", "/mcp", b"{}")
        assert mcp.getresponse().status == 401
    return status["listeners"], capability


@pytest.mark.parametrize("mode", ["switch", "startup-rollback", "no-checksum", "changed-source", "consecutive"])
def test_portable_switch_and_rollback(mode, packages, record_property):
    good, broken, sources = packages
    rollback = mode == "startup-rollback"
    package = broken if rollback else good
    digest = gh.file_digest(package)
    expected = OLD if rollback else NEW
    with TemporaryDirectory(prefix="opu-run-") as directory:
        base = Path(directory).resolve()
        events = base / "events"
        events.mkdir(mode=0o700)
        folder = base / "OperonSI"
        intermediate = None
        if mode == "consecutive":
            intermediate = base / f"operonsi-{OLD}-portable-{studio_package.portable_suffix()}"
        root, workspace = _old_installation(good, folder, intermediate)
        sentinel = root / "untouched.txt"
        sentinel.write_bytes(os.urandom(128))
        before = gh.file_digest(sentinel)
        initial = BASE if intermediate else OLD
        with _studio(folder, root, events, initial) as (client, env):
            identity = _gateway_identity(client)
            if mode == "switch":
                keys = _issue_scoped_keys(client)
                _check_scoped_access(client, keys, installed=OLD)
            relay = first = None
            if intermediate:
                relay, first = _install_intermediate(client, folder, intermediate, events)
            selected = boot.active(folder)
            states = []
            checksum = None if mode == "no-checksum" else digest
            ready = _upload(client, package, checksum, states)
            assert "verifying" in states and ready["in_place"], ready
            assert ready["installed"] == OLD and ready["latest"] == NEW
            assert ready["latest_build"] == version.release_stamp(NEW)
            assert ready["filename"] == package.name and ready["bytes"] == package.stat().st_size
            assert ready["source"] == "shared" and ready["origin"] == "@root/root-packages/" + package.name
            assert ready["checksum_supplied"] is (checksum is not None)
            confirm = {n: ready[n] for n in ("tag", "sha256")}
            assert confirm == {"tag": "studio-v" + NEW, "sha256": digest}
            assert boot.active(folder) == selected
            if mode == "changed-source":
                shared = root / "data/root-workspace/root-packages" / package.name
                assert gh.file_digest(shared) == digest
                shared.write_bytes(b"withdrawn")
                start = client.execute("studio.package", action="install", confirmation=confirm)
                failed = client.transition(start, {"switching"}, "digest_mismatch", states)
                assert failed["installed"] == OLD and boot.active(folder) == selected
                assert _gateway_identity(client) == identity and gh.file_digest(sentinel) == before
                return
            queue = _start_queue(client, workspace, events) if mode == "switch" else None
            result, trace = _switch(client, confirm, rollback, events, states, relay=relay)
            assert (boot.active(folder) == selected) is rollback
            assert _gateway_identity(client) == identity
            if first:
                second = _active_worker(client, folder)
                assert second.pid != first["pid"]
                trace.update(first_switch=first, worker_pid=second.pid, first_worker_retired=True)
            if queue:
                _check_scoped_access(client, keys, installed=NEW, revoke=True)
                _finish_queue(client, events, queue)
                trace.update(scoped_api_and_mcp=True, revoked_both=True)
            if not rollback:
                again = client.execute("studio.package", action="import", path=ready["origin"], sha256=digest)
                assert again["state"] == "current"
                assert again["installed"] == again["latest"] == NEW
            assert client.request("/api/preferences")["preferences"]["language"] == "en"
            executable = folder / ("operonsi.cmd" if os.name == "nt" else "operonsi")
            cli = subprocess.check_output([str(executable), "--version"], env=env, cwd=folder, timeout=20)
            assert f"OperonSI {expected}" in cli.decode()
            assert gh.file_digest(sentinel) == before
            record_property("portable_update", json.dumps({
                "original": PINS[os.name], "os": sys.platform, "fixture_sha256": digest, **sources,
                "mode": mode, "states": states, "available": ready, "receipt": result,
                "pid": client.process.pid, "port": client.port, "session_preserved": True,
                "listeners": identity[0], "mcp_preserved": True, **trace,
                "queue": queue, "workspace_sha256": before, "cli": cli.decode().strip()}))

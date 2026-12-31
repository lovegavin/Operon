"""Two local OperonSI roots connected through OpenSSH and the real Codex MCP client."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from xml.etree import ElementTree

import httpx
import pytest

from operonsi import analysis, analysis_files, analysis_queue
from operonsi.accounts import Accounts
from operonsi.capsules import interpreter
from operonsi.receipts import ReceiptStore
from operonsi.root_state import root_fingerprint
from test_codex_mcp_live import _codex, _payload, native_client
from test_studio_ssh_live import HOST, ROOT, _public, ssh_peer


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux OpenSSH client fixture")
VERBS = "files inspect save build list submit status cancel export".split()
PRIVATE = "synthetic-note-kept-at-destination-6291"
CSV = f'\ufeff地区,净额,备注\r\n"南,区",9,{PRIVATE}\r\n北,-2,\r\n北,,\r\n北,6,\r\n'.encode()
PATH = "11 月/明细.CSV"
OTHER = "12 月/明细.CSV"


def _checked(value):
    encoded = json.dumps(value)
    if any(text in encoded for text in (PRIVATE, "operator.py", "credential_ref", "rses1_")):
        pytest.fail("Unpublished input or source crossed the SSH boundary", pytrace=False)
    return _public(value)


def enable_workspace(peer):
    """Opt this temporary SSH peer into the nine destination-local methods."""
    def check(method, params, response=None):
        expected = root_fingerprint(peer.root)
        assert expected
        assert method in {"workspace." + verb for verb in VERBS}
        assert set(params) == {"remote_session", "expected_account", "expected_root_id", "arguments"}
        assert params["expected_root_id"] == expected
        assert params["expected_account"] in {"worker", "reviewer"}
        assert isinstance(params["arguments"], dict)
        _checked(params["arguments"])
        if method == "workspace.submit":
            args = params["arguments"]
            assert "retain_forms" not in args or args["retain_forms"] is True
        if method == "workspace.export":
            assert set(params["arguments"]) == {"capsule", "run"}
        if response is not None:
            reply = _checked(json.loads(response))
            if "result" in reply:
                result = reply["result"]
                assert set(result) == {"root_id", "account", "data"}
                assert result["root_id"] == expected and result["account"] == params["expected_account"]
                assert '"axis_info":' not in json.dumps(result["data"])

    peer.workspace = check
    return analysis.Workspace(peer.accounts.data_root, peer.accounts._peer_account("worker"))


def _environment():
    return {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_") and k != "PYTHONPATH"}


@contextmanager
def serve_root(root, cwd, *, entry=None, env=None, on_start=None):
    """Use the real HTTP service, including its automatic queue worker."""
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    if entry is None:
        entry = [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root)]
    command = [*entry, "host", "serve", "--port", str(port)]
    with subprocess.Popen(command, cwd=cwd, env=_environment() if env is None else env,
                          stdin=subprocess.DEVNULL) as server:
        try:
            with httpx.Client(base_url=f"http://{HOST}:{port}", trust_env=False, timeout=15) as client:
                deadline = time.monotonic() + 15
                while True:
                    assert server.poll() is None and time.monotonic() < deadline
                    try:
                        ready = client.get("/ready").raise_for_status().json()
                    except httpx.ConnectError:
                        time.sleep(.05)
                        continue
                    assert ready["ok"] and Path(ready["root"]) == root
                    break
                if on_start:
                    on_start(server)
                yield client
        finally:
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
                pytest.fail("Temporary OperonSI service did not shut down")


def _save_on_peer(peer, path, data):
    """Prepare the file as its owner on the destination, outside the SSH link."""
    base = [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(peer.root), "--json"]

    def local(*args, stdin=b""):
        command = subprocess.run([*base, *args], input=stdin, cwd=ROOT, env=_environment(),
                                 capture_output=True, timeout=20)
        assert command.returncode == 0, command.stderr
        return json.loads(command.stdout)

    assert local("login", "--user", "worker", "--password-stdin", stdin=b"Worker-Test-12345\n")["logged_in"]
    try:
        assert local("analysis", "import-csv", "--path", path, "--csv-stdin", stdin=data) == _meta(path, data)
        assert local("analysis", "inspect", "--path", path) == _meta(path, data)
    finally:
        local("logout")


@pytest.fixture
def linked(ssh_peer, tmp_path):
    peer = ssh_peer
    workspace = enable_workspace(peer)
    source = analysis_files.directory(workspace) / PATH
    _save_on_peer(peer, PATH, CSV)
    assert source.read_bytes() == CSV

    # The initiating installation has no operator library and cannot build this graph locally.
    root = tmp_path / "initiator root"
    cwd = tmp_path / "initiator install"
    for package in ("operonsi", "operonsi_sdk", "src"):
        shutil.copytree(ROOT / package, cwd / package, ignore=shutil.ignore_patterns("__pycache__"))
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="Owner-Test-12345")
    accounts.create("alice", "agent", password="Alice-Test-12345")
    base = [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root), "--json"]

    def cli(*args, stdin="", error=None):
        process = subprocess.run([*base, *args], input=stdin, cwd=cwd, env=_environment(),
                                 capture_output=True, encoding="utf-8", timeout=20)
        if error:
            assert process.returncode != 0
            assert _checked(json.loads(process.stderr))["error"]["code"] == error
            return
        assert process.returncode == 0, process.stderr
        return _checked(json.loads(process.stdout))

    assert cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")["logged_in"]
    profile = cli("remote", "add", "--channel", "ssh", "--name", "lab", "--ssh-user", "tester", "--ssh-host", HOST)
    assert profile["root_id"] == root_fingerprint(peer.root)
    cli("logout")
    assert cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")["logged_in"]
    assert cli("analysis", "discover")["operators"] == []
    cli("remote", "login", "lab", "--username", "worker", "--password-stdin", stdin="Worker-Test-12345\n")
    profile = cli("remote", "show", "lab")
    assert profile["root_id"] == root_fingerprint(peer.root) and profile["account"] == "worker"
    confirmed = dict(target="lab", expected_root_id=profile["root_id"], expected_account="worker")

    def call(action, *args, account="worker", error=None):
        return cli("workspace", action, "--target", "lab", "--expected-root-id", profile["root_id"],
                   "--expected-account", account, *args, error=error)

    yield SimpleNamespace(root=root, cwd=cwd, workspace=workspace, source=source,
                          peer=peer, confirmed=confirmed, cli=cli, call=call)

    assert not (root / "data/incoming").exists()
    assert not list((root / "data").rglob("plan.json"))
    for file in (root / "data").rglob("*"):
        if file.is_file() and PRIVATE.encode() in file.read_bytes():
            pytest.fail("A private source row was copied to the initiator", pytrace=False)


def _wait(status, job, state):
    deadline = time.monotonic() + 30
    while True:
        observed = status(job["run_id"])
        if observed["state"] not in {"queued", "started"}:
            assert observed == {**job, "state": state}
            return observed
        assert time.monotonic() < deadline, observed
        time.sleep(.1)


def _submission_receipt(linked, job):
    receipts = _checked(ReceiptStore(linked.root / "data").list("workspace"))
    receipt, = [row for row in receipts if row["command"] == "workspace.submit" and row["state"] == "succeeded"]
    assert receipt["target"] == "lab" and receipt["executor"]["account"] == "alice"
    assert receipt["workspace"] == {"account": "worker", "root_id": root_fingerprint(linked.peer.root), **job}
    assert receipt["run_id"] == job["run_id"]


def _verify_bundle(workspace, job, bundle):
    capsule, run = job["capsule_id"], job["run_id"]
    record = workspace.result(capsule, run)
    persisted = workspace.capsules / capsule / "runs" / (run + ".json")
    assert json.loads(persisted.read_bytes())["record"] == record
    assert record["status"] == "succeeded"
    assert record["result"].keys() == {"chart", "report"}
    local = workspace.export(capsule, run)
    assert local["groups_source"] == "grouped.groups"
    source, port = local["groups_source"].split(".")
    grouped, = [step for step in record["steps"] if step["id"] == source]
    assert record.get("retain_forms") is job.get("retain_forms")
    if job.get("retain_forms"):
        assert grouped["outputs"].keys() == {"groups", "form"}
        assert grouped["port_sha256"]["form"] == analysis._digest(grouped["outputs"]["form"])
    else:
        assert grouped["outputs"].keys() == {"groups"}
    groups = grouped["outputs"][port]
    assert grouped["port_sha256"][port] == analysis._digest(groups)
    assert bundle == dict(local, group_log={"groups": groups, "sha256": grouped["port_sha256"][port]})
    files = bundle["files"]
    assert set(files) == {"chart.svg", "report.txt"}
    assert record["file_sha256"] == {"chart": files["chart.svg"]["sha256"], "report": files["report.txt"]["sha256"]}
    for artifact in files.values():
        content = artifact["content"].encode()
        assert len(content) == artifact["bytes"]
        assert hashlib.sha256(content).hexdigest() == artifact["sha256"]
    assert groups == [
        {"group": "北", "count": 2, "sum": 4, "mean": 2},
        {"group": "南,区", "count": 1, "sum": 9, "mean": 9},
    ]
    assert {"北: 2", "南,区: 9"} <= set(ElementTree.fromstring(files["chart.svg"]["content"]).itertext())
    assert "共 2 组，3 个有效值" in files["report.txt"]["content"]
    assert not list((workspace.base / "cache").iterdir())


def _meta(path, data):
    return {"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _json(value):
    return json.dumps(value, ensure_ascii=False)


def test_ssh_cli_audit_returns_verified_status_while_the_worker_runs(linked, monkeypatch, record_property):
    peer, workspace, call = linked.peer, linked.workspace, linked.call
    graph = analysis._group_graph("地区", "净额")
    selected = call("inspect", "--path", PATH)
    revision = call("save", "--graph", _json(graph), "--create-only")["revision"]
    capsule = call("build", "--revision", revision, "--files", _json({"csv": selected}))["capsule_id"]
    args = ("--capsule", capsule, "--request-id", "audit")
    queued = call("submit", *args, "--retain-forms")
    _submission_receipt(linked, queued)
    assert queued["state"] == "queued" and queued["retain_forms"] is True
    run = queued["run_id"]
    sent = peer.calls.count("workspace.submit")
    observed = []
    execute = interpreter._run

    def inspect_status(*args, **kwargs):
        observed.append(call("status", "--run", run))
        if len(observed) == 2:
            assert call("list")["jobs"] == [dict(queued, state="started")]
        return execute(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(interpreter, "_run", inspect_status)
        assert analysis_queue.work_once(peer.accounts)
    assert observed == [
        dict(queued, state="started", progress=dict(completed=i, total=len(graph["nodes"]), current=i + 1,
                                                    operator=node["operator"], reused=0))
        for i, node in enumerate(graph["nodes"])
    ]
    done = call("status", "--run", run)
    assert done == dict(queued, state="succeeded")
    assert peer.calls.count("workspace.submit") == sent == 1 and not analysis_queue.work_once(peer.accounts)
    bundle = call("export", "--capsule", capsule, "--run", run)
    _verify_bundle(workspace, done, bundle)
    record_property("ssh_progress", json.dumps(dict(status=[queued, *observed, done], submissions=sent,
                                                     files={k: v["sha256"] for k, v in bundle["files"].items()})))


def test_ssh_cli_binds_multiple_files_and_keeps_jobs_separate_across_account_changes(linked):
    peer, workspace, cli, call = linked.peer, linked.workspace, linked.cli, linked.call
    other = analysis_files.directory(workspace) / OTHER
    _save_on_peer(peer, OTHER, CSV.replace(b",9,", b",19,"))
    graph = analysis._group_graph("地区", "净额")
    graph["inputs"]["costs"] = {"type": "text", "file": "costs.csv"}
    graph["nodes"].append({**graph["nodes"][0], "id": "costs", "inputs": {"csv": "input.costs"}})
    assert call("files") == {"directories": ["11 月", "12 月"], "files": []}
    selected = {key: call("inspect", "--path", name) for key, name in [("csv", PATH), ("costs", OTHER)]}
    assert selected == {"csv": _meta(PATH, CSV), "costs": _meta(OTHER, other.read_bytes())}
    saved = call("save", "--graph", _json(graph), "--create-only")
    revision = saved["revision"]
    call("build", "--revision", revision, "--files", _json({"csv": selected["csv"]}), error="invalid_inputs")
    built = call("build", "--revision", revision, "--files", _json(selected))
    capsule = built["capsule_id"]
    assert workspace._verified(capsule)[1] == {"csv": CSV.decode(), "costs": other.read_bytes().decode()}
    plan = workspace.capsules / capsule / "plan.json"
    frozen = plan.read_bytes(), plan.stat().st_mtime_ns

    def submit(request, cap=capsule, **kwargs):
        return call("submit", "--capsule", cap, "--request-id", request, **kwargs)

    first = submit("cancel")
    _submission_receipt(linked, first)
    run = first["run_id"]
    assert first["state"] == "queued"
    cli("remote", "login", "lab", "--username", "reviewer", "--password-stdin", stdin="Reviewer-Test-12345\n")
    before = list(peer.calls)
    call("cancel", "--run", run, error="remote_target_changed")
    assert peer.calls == before
    assert call("list", account="reviewer") == {"graphs": [], "capsules": [], "jobs": []}
    assert call("files", account="reviewer") == {"directories": [], "files": []}
    for action in ("cancel", "status"):
        call(action, "--run", run, account="reviewer", error="not_found")
    call("export", "--run", run, "--capsule", capsule, account="reviewer", error="not_found")
    cli("remote", "use", "lab", "--account", "worker")
    assert call("status", "--run", run) == first
    cancelled = call("cancel", "--run", run)
    assert cancelled == submit("cancel") == {**first, "state": "cancelled"}
    call("export", "--run", run, "--capsule", capsule, error="cancelled")

    linked.source.write_bytes(CSV.replace(b",9,", b"," + PRIVATE.encode() + b","))
    selected["csv"] = call("inspect", "--path", PATH)
    bad = call("build", "--revision", revision, "--files", _json(selected))["capsule_id"]
    linked.source.unlink()
    other.unlink()
    broken = submit("failure", bad)
    queued = submit("success")
    submit("success", bad, error="request_conflict")
    with serve_root(peer.root, ROOT):
        def status(run_id):
            return call("status", "--run", run_id)

        failed = _wait(status, broken, "failed")
        done = _wait(status, queued, "succeeded")
    call("export", "--capsule", bad, "--run", failed["run_id"], error="step_failed")
    bundle = call("export", "--capsule", capsule, "--run", done["run_id"])
    _verify_bundle(workspace, done, bundle)
    costs, = [step for step in workspace.result(capsule, done["run_id"])["steps"] if step["id"] == "costs"]
    assert costs["outputs"]["groups"][1]["sum"] == 19
    assert costs["port_sha256"]["groups"] != bundle["group_log"]["sha256"]
    from test_cli_output_files import verify_saved

    out = linked.cwd / "取回 结果"
    args = ("--capsule", capsule, "--run", done["run_id"], "--output-dir", out.name)
    saved = call("export", *args)
    verify_saved(saved, out, bundle)
    assert {p.name for p in out.iterdir()} == {"chart.svg", "report.txt"}
    assert call("export", *args) == saved
    assert not list(peer.root.rglob(out.name))
    assert (plan.read_bytes(), plan.stat().st_mtime_ns) == frozen
    assert submit("success") == done
    assert sorted(call("list")["jobs"], key=lambda item: item["state"]) == [cancelled, failed, done]
    assert {name for name in peer.calls if name.startswith("workspace.")} == {"workspace." + v for v in VERBS}


@pytest.fixture
def service(linked):
    with serve_root(linked.root, linked.cwd) as client:
        login = client.post("/api/auth/login", json={"account": "owner", "password": "Owner-Test-12345"})
        client.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]

        def manage(verb, **args):
            command = {"command": "mcp-token." + verb, "args": args}
            payload = client.post("/api/execute", json=command).raise_for_status().json()
            assert payload["ok"]
            return payload["result"]

        def select(verbs):
            scope = ",".join("workspace." + v for v in verbs)
            issued = manage("issue", account="alice", scope=scope, expires="1d")
            assert issued["scope"] == scope
            config = issued["mcp_config"]["mcpServers"]["operonsi"]
            assert config["type"] == "http" and config["url"] == client.get("/api/status").raise_for_status().json()["listeners"]["mcp"]["url"]
            key_id = issued["key_id"]
            selected = client.post("/api/mcp-service", json={"key_id": key_id}).raise_for_status().json()
            assert selected["capability"]["effective_key_id"] == key_id
            return config, key_id

        def revoke(config, key_id):
            manage("revoke", key_id=key_id)
            assert client.post("/mcp", headers=config["headers"], json={}).status_code == 401

        yield SimpleNamespace(select=select, revoke=revoke)


def _via(call, confirmed):
    def invoke(verb, *, error=None, **args):
        reply = _checked(call(verb, **{**confirmed, **args}))
        if error:
            assert reply["isError"]
            assert json.loads(reply["content"][0]["text"])["error"]["code"] == error
            return
        return _payload(reply)
    return invoke


@native_client
def test_codex_ssh_from_empty_install_freezes_input_then_recovers_read_only(linked, service, tmp_path):
    peer, workspace = linked.peer, linked.workspace
    config, key = service.select(VERBS)
    with _codex(config, tmp_path / "author", family="workspace") as (tools, call):
        assert set(tools) == {"workspace__" + v for v in VERBS}
        for tool in tools.values():
            assert set(linked.confirmed) <= set(tool["inputSchema"]["required"])
        schema = tools["workspace__submit"]["inputSchema"]
        assert schema["properties"]["retain_forms"]["type"] == "boolean" and "retain_forms" not in schema["required"]
        assert all("retain_forms" not in tool["inputSchema"]["properties"] for name, tool in tools.items()
                   if name != "workspace__submit")
        act = _via(call, linked.confirmed)
        before = list(peer.calls)
        act("list", expected_root_id=root_fingerprint(linked.root), error="remote_target_changed")
        act("files", expected_account="reviewer", error="remote_target_changed")
        act("inspect", path="../other.csv", error="invalid_argument")
        assert peer.calls == before

        assert act("files") == {"directories": ["11 月"], "files": []}
        assert act("files", path="11 月") == {"directories": [], "files": [{"path": PATH, "bytes": len(CSV)}]}
        selected = act("inspect", path=PATH)
        assert selected == _meta(PATH, CSV)
        graph = analysis._group_graph("地区", "净额")
        saved = act("save", graph=_json(graph), create_only=True)
        revision = saved["revision"]
        act("save", graph=_json(graph), create_only=True, error="revision_conflict")
        changed = act("save", graph=_json({**graph, "name": "改版"}), base_revision=revision)
        assert changed["revision"] != revision
        act("save", graph=_json(graph), base_revision=revision, error="revision_conflict")
        before = list(peer.calls)
        act("save", graph=_json({**graph, "name": CSV.decode()}), error="invalid_graph")
        denied = _checked(call("build", **linked.confirmed, revision=revision,
                               files={"csv": {**selected, "content": CSV.decode()}}))
        assert denied["isError"]
        assert peer.calls == before
        linked.source.write_bytes(CSV.replace(b",9,", b",8,"))
        act("build", revision=revision, files={"csv": selected}, error="input_changed")
        assert act("list")["capsules"] == []
        linked.source.write_bytes(CSV)
        checked = act("inspect", path=PATH)
        built = act("build", revision=revision, files={"csv": checked})
        capsule = built["capsule_id"]
        assert built["revision"] == revision and workspace._verified(capsule)[1] == {"csv": CSV.decode()}
        linked.source.unlink()
        queued = act("submit", capsule=capsule, request_id="one")
        _submission_receipt(linked, queued)
        run = queued["run_id"]
        assert "retain_forms" not in queued and queued["state"] == "queued" and act("status", run=run) == queued
        assert act("submit", capsule=capsule, request_id="one", retain_forms=False) == queued
        act("submit", capsule=capsule, request_id="one", retain_forms=True, error="request_conflict")
        act("export", capsule=capsule, run=run, error="not_found")
        extra = act("submit", capsule=capsule, request_id="two", retain_forms=True)
        assert extra["retain_forms"] is True
        cancelled = act("cancel", run=extra["run_id"])
        assert cancelled == {**extra, "state": "cancelled"}
        receipts = _checked(ReceiptStore(linked.root / "data").list("workspace"))
        receipt, = [row for row in receipts if row["command"] == "workspace.cancel"]
        assert receipt["workspace"] == {"account": "worker", "root_id": root_fingerprint(peer.root), **cancelled}
    assert linked.call("status", "--run", run) == queued
    readonly, read_key = service.select(["list", "status", "export"])
    service.revoke(config, key)
    with serve_root(peer.root, ROOT), _codex(readonly, tmp_path / "reconnect", family="workspace") as (tools, call):
        assert set(tools) == {"workspace__list", "workspace__status", "workspace__export"}
        act = _via(call, linked.confirmed)
        done = _wait(lambda value: act("status", run=value), queued, "succeeded")
        history = act("list")
        assert sorted(history["jobs"], key=lambda item: item["state"]) == [cancelled, done]
        assert {g["revision"] for g in history["graphs"] if g["current"]} == {changed["revision"]}
        assert history["capsules"] == [{"capsule_id": capsule, "revision": revision,
                                        "runs": sorted([run, extra["run_id"]])}]
        before = list(peer.calls)
        act("submit", capsule=capsule, request_id="denied", error="scope_denied")
        assert peer.calls == before
        bundle = act("export", capsule=capsule, run=run)
        _verify_bundle(workspace, done, bundle)
        assert linked.call("export", "--capsule", capsule, "--run", run) == bundle
        service.revoke(readonly, read_key)
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("list", **linked.confirmed)
    assert {name for name in peer.calls if name.startswith("workspace.")} == {"workspace." + v for v in VERBS}


WINDOWS_CHECK = """
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, sys.argv[1])
import test_codex_mcp_live as client
client.CODEX = sys.argv[2]
config, confirmed, path, graph, job = json.load(sys.stdin)
with tempfile.TemporaryDirectory() as temp:
    with client._codex(config, Path(temp), family="workspace") as (tools, call):
        def invoke(verb, **kwargs):
            return client._payload(call(verb, **confirmed, **kwargs))

        if not job:
            assert set(tools) == {"workspace__" + v for v in ("files", "inspect", "save", "build", "submit")}
            assert invoke("files", path=path.split("/")[0])["files"][0]["path"] == path
            selected = invoke("inspect", path=path)
            revision = invoke("save", graph=graph, create_only=True)["revision"]
            capsule = invoke("build", revision=revision, files={"csv": selected})["capsule_id"]
            print(json.dumps([selected, invoke("submit", capsule=capsule, request_id="from-win", retain_forms=True)]))
        else:
            assert set(tools) == {"workspace__list", "workspace__status", "workspace__export"}
            assert invoke("list")["jobs"] == [job]
            assert invoke("status", run=job["run_id"]) == job
            print(json.dumps(invoke("export", capsule=job["capsule_id"], run=job["run_id"])))
"""


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_WINDOWS_PYTHON") or not os.getenv("OPERONSI_TEST_WINDOWS_CODEX"),
                    reason="Set OPERONSI_TEST_WINDOWS_PYTHON and OPERONSI_TEST_WINDOWS_CODEX from WSL")
def test_windows_codex_submits_over_wsl_ssh_then_reopens_with_explicit_read_scope(linked, service, record_property):
    tests = subprocess.check_output(["wslpath", "-w", str(ROOT / "tests")], text=True).strip()
    graph = _json(analysis._group_graph("地区", "净额"))

    def windows(config, job=None):
        payload = json.dumps([config, linked.confirmed, PATH, graph, job])
        process = subprocess.run([os.environ["OPERONSI_TEST_WINDOWS_PYTHON"], "-B", "-c", WINDOWS_CHECK,
                                  tests, os.environ["OPERONSI_TEST_WINDOWS_CODEX"]], input=payload,
                                 capture_output=True, encoding="utf-8", errors="replace", timeout=100)
        if process.returncode:
            pytest.fail("Windows Codex workspace operation failed: " + process.stderr[-400:], pytrace=False)
        return _checked(json.loads(process.stdout))

    config, key = service.select(["files", "inspect", "save", "build", "submit"])
    selected, queued = windows(config)
    _submission_receipt(linked, queued)
    assert selected == _meta(PATH, CSV) and queued["state"] == "queued" and queued["retain_forms"] is True
    args = ("--capsule", queued["capsule_id"], "--request-id", "from-win")
    linked.call("submit", *args, error="request_conflict")
    assert linked.call("submit", *args, "--retain-forms") == queued
    linked.source.unlink()
    service.revoke(config, key)
    with serve_root(linked.peer.root, ROOT):
        done = _wait(lambda run: linked.call("status", "--run", run), queued, "succeeded")
    # The wildcard alone must not grant any workspace tools, including submit.
    readonly, new_key = service.select(["*", "list", "status", "export"])
    bundle = windows(readonly, done)
    _verify_bundle(linked.workspace, done, bundle)
    grouped = linked.workspace.result(done["capsule_id"], done["run_id"])["steps"][0]
    record_property("windows_ssh", json.dumps(dict(
        capsule=done["capsule_id"], run=done["run_id"], groups=bundle["group_log"]["sha256"],
        retain_forms=done["retain_forms"], retained_form_sha256=grouped["port_sha256"]["form"],
        result_sha256=bundle["result_sha256"], files={k: v["sha256"] for k, v in bundle["files"].items()})))
    assert bundle == linked.call("export", "--run", done["run_id"], "--capsule", done["capsule_id"])
    service.revoke(readonly, new_key)


@native_client
def test_codex_retries_after_cli_changes_account_during_ssh_response(linked, service, tmp_path):
    peer, cli = linked.peer, linked.cli
    cli("remote", "login", "lab", "--username", "reviewer", "--password-stdin", stdin="Reviewer-Test-12345\n")
    cli("remote", "use", "lab", "--account", "worker")
    config, key = service.select(["list", "inspect", "save", "build", "submit", "cancel"])
    with _codex(config, tmp_path / "handoff", family="workspace") as (_, call):
        act = _via(call, linked.confirmed)
        files = {"csv": act("inspect", path=PATH)}
        revision = act("save", graph=_json(analysis._group_graph("地区", "净额")))["revision"]
        capsule = act("build", revision=revision, files=files)["capsule_id"]
        check = peer.workspace
        accepted = []

        def switch(method, params, response=None):
            check(method, params, response)
            if method == "workspace.submit" and response is not None:
                accepted.append(json.loads(response)["result"]["data"])
                cli("remote", "use", "lab", "--account", "reviewer")

        peer.workspace = switch
        try:
            # The queue has accepted the job, but SSH has not sent its response yet.
            act("submit", capsule=capsule, request_id="retry", retain_forms=True, error="remote_target_changed")
        finally:
            peer.workspace = check
        receipts = _checked(ReceiptStore(linked.root / "data").list("workspace"))
        rejected, = [row for row in receipts if row["command"] == "workspace.submit"]
        assert rejected["state"] == "failed" and rejected["error"]["code"] == "remote_target_changed"
        assert "workspace" not in rejected and "run_id" not in rejected
        assert act("list", expected_account="reviewer") == {"graphs": [], "capsules": [], "jobs": []}
        cli("remote", "use", "lab", "--account", "worker")
        act("submit", capsule=capsule, request_id="retry", error="request_conflict")
        recovered = act("submit", capsule=capsule, request_id="retry", retain_forms=True)
        assert recovered["state"] == "queued" and recovered["retain_forms"] is True
        assert accepted == [recovered] == act("list")["jobs"]
        _submission_receipt(linked, recovered)
        peer.accounts.disable("worker")
        peer.accounts.enable("worker")
        act("cancel", run=recovered["run_id"], error="remote_session_invalid")
        cli("remote", "login", "lab", "--username", "worker", "--password-stdin", stdin="Worker-Test-12345\n")
        assert act("list")["jobs"] == [recovered]
        assert act("cancel", run=recovered["run_id"]) == {**recovered, "state": "cancelled"}
    service.revoke(config, key)

"""Opt-in installation test for a private, operator-provided Linux test host."""

from contextlib import contextmanager
import hashlib
import json
import os
import re
import shlex
import socket
import subprocess
import time

import httpx
import pytest

from test_codex_asset_plan_live import _approved_task, _detail
from test_codex_mcp_live import _codex, _payload, native_client


HOST = os.environ.get("OPERON_TEST_SSH_ALIAS")
BUNDLE = os.environ.get("OPERON_TEST_SSH_BUNDLE")
SHA = os.environ.get("OPERON_TEST_SSH_SHA256")
SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "ForwardAgent=no", "-o", "UpdateHostKeys=no", "-o", "ConnectTimeout=10",
       "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3"]


class Peer:
    def __init__(self):
        assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", HOST)
        assert re.fullmatch(r"operon-check-[A-Za-z0-9_-]+", BUNDLE)
        assert re.fullmatch("[a-f0-9]{64}", SHA)
        self.prefix = f'set -eu; umask 077; cd "$HOME/{BUNDLE}"; '
        self.prefix += 'unset OPERON_ROOT OPERON_DATA OPERON_SECRETS OPERON_TOKEN OPERON_TICKET OPERON_MCP_TOKEN; '
        # Allocate a new installation on each run. Never launch an existing user root.
        self.folder = self.shell("mktemp -d trial-XXXXXXXXXX").stdout.strip()
        assert re.fullmatch("trial-[a-zA-Z0-9]{10}", self.folder)
        self.prefix += "cd " + self.folder + "; "

    def shell(self, command, stdin="", label="setup"):
        result = subprocess.run([*SSH, "-o", "ClearAllForwardings=yes", HOST, self.prefix + command],
                                input=stdin.encode("utf-8"), capture_output=True, timeout=90)
        result.stderr = result.stderr.decode("utf-8", "replace")
        result.stdout = result.stdout.decode("utf-8", "replace")
        if result.returncode:
            code = re.search(r'"code":\s*"([a-z_]+)"', result.stdout + result.stderr)
            reason = code.group(1) if code else "unknown"
            pytest.fail(f"SSH {label} failed with status {result.returncode} ({reason})", pytrace=False)
        return result

    def install(self):
        started = time.monotonic()
        archive = "../operon-1.0.0-portable-linux-x86_64.tar.gz"
        wheel = "operon_table_library-1.0.0-py3-none-any.whl"
        manifest = self.shell("cat ../SHA256SUMS").stdout.splitlines()
        checks = [f"{SHA}  {archive}"]
        for name in (wheel, "m49-regions.csv"):
            digest, = [line.split()[0] for line in manifest if line.endswith("  " + name)]
            assert re.fullmatch("[0-9a-f]{64}", digest)
            checks.append(f"{digest}  ../{name}")
        self.shell(f"sha256sum --status -c - && tar -xzf {archive} && test -x Operon/operon",
                   "\n".join(checks) + "\n", label="artifact digests and extraction")
        return round(time.monotonic() - started, 2)

    def cli(self, *args, stdin="", ticket=None):
        prefix = ""
        if ticket:
            prefix = "IFS= read -r OPERON_TICKET; export OPERON_TICKET; "
            stdin = ticket + "\n" + stdin
        result = self.shell(prefix + shlex.join(["Operon/operon", "--json", *args]),
                            stdin, label=" ".join(args[:2]))
        if args[:2] in (("account", "bootstrap"), ("account", "create")):
            return next(line.split(": ", 1)[1] for line in result.stderr.splitlines()
                        if line.startswith("one-time password for "))
        return json.loads(result.stdout)

    @contextmanager
    def gateway(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        forward = f"127.0.0.1:{port}:127.0.0.1:{port}"
        command = (self.prefix + f"Operon/operon host serve --host 127.0.0.1 --port {port} </dev/null & "
                   "pid=$!; trap 'kill $pid 2>/dev/null || true; wait $pid || true' EXIT; "
                   "read -r -t 420 stop || true")
        with subprocess.Popen([*SSH, "-L", forward, HOST, command], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8") as proc:
            try:
                url = f"http://127.0.0.1:{port}"
                with httpx.Client(base_url=url, timeout=25, trust_env=False) as web:
                    deadline = time.monotonic() + 45
                    while time.monotonic() < deadline and proc.poll() is None:
                        try:
                            ready = web.get("/ready").raise_for_status().json()
                            if ready["ok"] and ready["root"].endswith("/" + self.folder + "/Operon/workspace"):
                                root = ready["root"]
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(.2)
                    else:
                        pytest.fail("Fresh peer did not become ready via OpenSSH", pytrace=False)
                    yield web, root
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=10)
                    pytest.fail("Peer did not stop after closing the tunnel", pytrace=False)


def _login(web, account, password):
    reply = web.post("/api/auth/login", json={"account": account, "password": password})
    web.headers["Authorization"] = "Bearer " + reply.raise_for_status().json()["token"]


@native_client
@pytest.mark.skipif(not (HOST and BUNDLE and SHA), reason="Explicit dedicated peer and portable build required")
def test_codex_installed_peer_full_library(tmp_path, record_property, request):
    started = time.monotonic()
    peer = Peer()
    record_property("trial", peer.folder)
    record_property("bundle_sha256", SHA)
    record_property("install_seconds", peer.install())
    cli = peer.cli
    cli("account", "bootstrap-token")
    owner = cli("account", "bootstrap", "--user", "owner", "--token-file")
    cli("login", "--user", "owner", "--password-stdin", stdin=owner + "\n")
    request.addfinalizer(lambda: peer.shell(
        "if test -f Operon/workspace/data/root/session.json; then Operon/operon --json logout; fi",
        label="logout",
    ))
    assert cli("analysis", "discover")["operators"] == []
    peer.shell("Operon/tables install ../operon_table_library-1.0.0-py3-none-any.whl", label="install tables")
    passwords = {}
    for account, role in (("supplier", "admin"), ("analyst", "agent")):
        ticket = cli("elevated", "issue", "--purpose", "account.create", "--password-stdin", stdin=owner + "\n")
        passwords[account] = cli("account", "create", account, "--role", role, ticket=ticket["token"])
    with peer.gateway() as (web, root):
        _login(web, "owner", owner)
        issued = cli("mcp-token", "issue", "--account", "analyst", "--scope", "analysis.*,asset.resolve,asset.list")
        config = issued["mcp_config"]["mcpServers"]["operon"]
        try:
            assert config["url"] == str(web.base_url.join("/mcp"))
            web.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
            connected = time.monotonic()
            with _codex(config, tmp_path / "跨机分析") as (tools, call):
                assert "asset__resolve" in tools and "library_installer__deploy_assets" not in tools
                catalog = _payload(call("discover"))
                record_property("mcp_seconds", round(time.monotonic() - connected, 2))
                assert catalog == cli("analysis", "discover")
                names = sorted(item["name"] for item in catalog["operators"])
                assert len(names) == 4 and catalog["table_library"]["state"] == "ready"
                files = {f["id"]: f for op in catalog["operators"] for f in op["assets"]}
                example = _payload(call("discover", name="table.m49_region"))["example"]
                revision = _payload(call("save", graph=json.dumps(example["graph"])))["revision"]
                capsule = _payload(call("build", revision=revision, inputs=json.dumps(example["inputs"])))["capsule_id"]
                failure = call("run", capsule=capsule, request_id="before-supply")
                assert failure["isError"]
                error = json.loads(failure["content"][0]["text"])["error"]
                assert error["code"] == "environment_failed" and error["details"]["failed_step"] is None
            with _codex(config, tmp_path / "全库提取", family="asset") as (_, invoke):
                plan = _detail(invoke("resolve", library="tables", operators=",".join(names), save=True), root)["plan"]
                assert sorted(plan["operators"]) == names
                assert files == {item["id"]: item for item in plan["source"]["files"]}
                entry, = plan["entries"]
                assert entry["id"] == "m49_regions" and entry["size"] == 68
            with httpx.Client(base_url=web.base_url, timeout=30, trust_env=False) as admin:
                _login(admin, "analyst", passwords["analyst"])
                submission = {"command": "library-installer.deploy-assets", "args": {"plan": plan["plan_id"]}}
                assert admin.post("/api/tasks", json=submission).status_code == 403
                admin.post("/api/auth/logout", json={}).raise_for_status()
                _login(admin, "supplier", passwords["supplier"])
                visible, = admin.get("/api/asset-plans").raise_for_status().json()["plans"]
                assert visible["owner"] == "analyst" and visible["plan_id"] == plan["plan_id"]
                material = admin.post("/api/plans", json={"document": plan}).raise_for_status().json()
                path = material["path"]
                assert material["account"] == "supplier" and path.startswith(root + "/")
                source = "Operon/workspace/data/workspaces/supplier/m49-regions.csv"
                peer.shell("mkdir -p Operon/workspace/data/workspaces/supplier; "
                           f"cp -n ../m49-regions.csv {source}", label="supply declared file")
                task = _approved_task(admin, path, passwords["supplier"])
                installed, = task["result"]["installed"]
                assert not task["result"]["skipped"] and installed["sha256"] == entry["sha256"]
                target = "Operon/workspace/data/assets/blobs/" + entry["sha256"]
                assert re.fullmatch("[0-9a-f]{64}", entry["sha256"])
                observed = peer.shell(f"test {source} -ef {target}; sha256sum {target}", label="compare links")
                assert observed.stdout.split()[0] == entry["sha256"]
                repeat = _approved_task(admin, path, passwords["supplier"])
                assert not repeat["result"]["installed"] and len(repeat["result"]["skipped"]) == 1
                admin.post("/api/auth/logout", json={}).raise_for_status()
            peer.shell("Operon/tables remove", label="remove independent library")
            with _codex(config, tmp_path / "供给后复核") as (_, call):
                assert not _payload(call("discover"))["operators"]
                failed_again = call("run", capsule=capsule, request_id="before-supply")
                assert failed_again["isError"] and json.loads(failed_again["content"][0]["text"])["error"] == error
                result = _payload(call("run", capsule=capsule, request_id="after-supply"))
                assert result["revision"] == revision and len(result["steps"]) == 4
                assert all(step["status"] == "succeeded" for step in result["steps"])
                assert [(item["group"], item["sum"]) for item in result["result"]["groups"]] == [
                    ("Africa", 4), ("Asia", 4)]
                run = result["run_id"]
                assert _payload(call("run", capsule=capsule, request_id="after-supply")) == result
                rerun = _payload(call("run", capsule=capsule, request_id="rerun"))
                assert rerun["run_id"] != run and rerun["result"] == result["result"]
                bundle = _payload(call("export", capsule=capsule, run=run))
                assert set(bundle["files"]) == {"groups.json", "chart.svg", "report.txt"}
                for name, item in bundle["files"].items():
                    file = tmp_path / name
                    file.write_bytes(item["content"].encode())
                    assert file.stat().st_size == item["bytes"]
                    assert hashlib.sha256(file.read_bytes()).hexdigest() == item["sha256"]
        finally:
            cli("mcp-token", "revoke", issued["key_id"])
            assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
            web.post("/api/auth/logout", json={}).raise_for_status()
    cli("logout")
    cli("login", "--user", "analyst", "--password-stdin", stdin=passwords["analyst"] + "\n")
    try:
        assert cli("analysis", "result", "--capsule", capsule, "--run", run) == result
        assert cli("analysis", "export", "--capsule", capsule, "--run", run) == bundle
    finally:
        cli("logout")
    record_property("peer_run", json.dumps({"seconds": round(time.monotonic() - started, 2),
        "operators": names, "assets": sorted(files), "sha256": observed.stdout.split()[0],
        "plan": plan["plan_id"], "receipt": task["receipt_id"], "capsule": capsule,
        "failed": error["details"]["run_id"], "run": run, "rerun": rerun["run_id"],
        "files": {k: v["sha256"] for k, v in bundle["files"].items()}}))

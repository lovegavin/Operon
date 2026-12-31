"""Opt-in installation test for a private, operator-provided Linux test host."""

from contextlib import ExitStack, contextmanager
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

from test_codex_asset_plan_live import _approved_task, _check_saved_references, _detail, _supplier_deployments
from test_codex_mcp_live import _codex, _payload, native_client
from test_iris_table_capsule import TABLE_RELEASE


HOST = os.environ.get("OPERONSI_TEST_SSH_ALIAS")
BUNDLE = os.environ.get("OPERONSI_TEST_SSH_BUNDLE")
SHA = os.environ.get("OPERONSI_TEST_SSH_SHA256")
TABLE_WHEEL = f"operonsi_table_library-{TABLE_RELEASE}-py3-none-any.whl"
SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "ForwardAgent=no", "-o", "UpdateHostKeys=no", "-o", "ConnectTimeout=10",
       "-o", "ConnectionAttempts=3", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3"]


def _parse_sums(text):
    entries = {}
    for line in text.splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._+-]*)", line)
        if not match or match[2] in entries:
            raise ValueError("Invalid or duplicate release checksum")
        entries[match[2]] = match[1]
    if not entries:
        raise ValueError("Empty release checksums")
    return entries


def _linux_portable(manifest, digest):
    """Find a unique Linux package with the independently pinned archive digest."""
    matches = [name for name, recorded in manifest.items()
               if recorded == digest and re.fullmatch(r"operonsi-[0-9]+\.[0-9]+\.[0-9]+-portable-linux-x86_64\.tar\.gz", name)]
    if len(matches) != 1:
        raise ValueError("Expected one pinned OperonSI Linux portable archive")
    return matches[0]


def _release_sums(folder):
    # Public release attachments use .txt. Offline builds can also have the original name.
    published, local = folder / "SHA256SUMS.txt", folder / "SHA256SUMS"
    if not published.exists():
        return _parse_sums(local.read_text(encoding="ascii"))
    entries = _parse_sums(published.read_text(encoding="ascii"))
    if local.exists() and _parse_sums(local.read_text(encoding="ascii")) != entries:
        raise ValueError("Conflicting release checksums")
    return entries


def test_release_checksums_match_downloads_and_reject_ambiguity(tmp_path):
    public, local = tmp_path / "SHA256SUMS.txt", tmp_path / "SHA256SUMS"
    entry = "a" * 64 + "  " + TABLE_WHEEL + "\n"
    with pytest.raises(FileNotFoundError):
        _release_sums(tmp_path)
    for name in (local, public):
        name.write_bytes(entry.encode())
        assert _release_sums(tmp_path) == {TABLE_WHEEL: "a" * 64}
        name.unlink()
    public.write_bytes(entry.encode())
    local.write_bytes(entry.replace("\n", "\r\n").encode())
    assert _release_sums(tmp_path) == {TABLE_WHEEL: "a" * 64}
    local.write_bytes(("b" + entry[1:]).encode())
    with pytest.raises(ValueError, match="Conflicting"):
        _release_sums(tmp_path)
    for invalid in (entry * 2, "", entry[1:], entry.replace(TABLE_WHEEL, "../" + TABLE_WHEEL)):
        public.write_bytes(invalid.encode())
        with pytest.raises(ValueError):
            _release_sums(tmp_path)


def test_peer_archive_selection_uses_its_exact_release_checksum():
    earlier = "operonsi-1.0.0-portable-linux-x86_64.tar.gz"
    current = "operonsi-1.0.1-portable-linux-x86_64.tar.gz"
    pin = "b" * 64
    files = {earlier: "a" * 64, current: pin, current.replace("linux", "windows"): pin, TABLE_WHEEL: pin}
    assert _linux_portable(files, pin) == current
    assert _linux_portable(files, "a" * 64) == earlier
    for manifest in ({}, {earlier: "a" * 64}, {"../" + current: pin}, {current.replace("linux", "windows"): pin},
                     {current: pin, earlier: pin}):
        with pytest.raises(ValueError, match="one pinned"):
            _linux_portable(manifest, pin)


class Peer:
    def __init__(self):
        assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", HOST)
        assert re.fullmatch(r"operonsi-check-[A-Za-z0-9_-]+", BUNDLE)
        assert re.fullmatch("[a-f0-9]{64}", SHA)
        self.prefix = f'set -eu; umask 077; cd "$HOME/{BUNDLE}"; '
        self.prefix += 'unset OPERONSI_ROOT OPERONSI_DATA OPERONSI_SECRETS OPERONSI_TOKEN OPERONSI_TICKET OPERONSI_MCP_TOKEN; '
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
            if result.returncode == 255:
                reason = next((s for s in ("timed out", "Connection reset", "Connection closed", "refused",
                                           "Host key verification failed", "Permission denied", "Could not resolve")
                               if s.casefold() in result.stderr.casefold()), "SSH transport")
            pytest.fail(f"SSH {label} failed with status {result.returncode} ({reason})", pytrace=False)
        return result

    def install(self):
        started = time.monotonic()
        manifest = _parse_sums(self.shell(
            "if test -f ../SHA256SUMS.txt; then "
            "if test -f ../SHA256SUMS; then cmp ../SHA256SUMS.txt ../SHA256SUMS; fi; "
            "cat ../SHA256SUMS.txt; else cat ../SHA256SUMS; fi"
        ).stdout)
        archive = "../" + _linux_portable(manifest, SHA)
        checks = [f"{SHA}  {archive}"]
        for name in (TABLE_WHEEL, "m49-regions.csv"):
            checks.append(f"{manifest[name]}  ../{name}")
        self.shell(f"sha256sum --status -c - && tar -xzf {archive} && test -x OperonSI/operonsi",
                   "\n".join(checks) + "\n", label="artifact digests and extraction")
        return round(time.monotonic() - started, 2)

    def cli(self, *args, stdin="", ticket=None):
        prefix = ""
        if ticket:
            prefix = "IFS= read -r OPERONSI_TICKET; export OPERONSI_TICKET; "
            stdin = ticket + "\n" + stdin
        result = self.shell(prefix + shlex.join(["OperonSI/operonsi", "--json", *args]),
                            stdin, label=" ".join(args[:2]))
        if args[:2] in (("account", "bootstrap"), ("account", "create")):
            return next(line.split(": ", 1)[1] for line in result.stderr.splitlines()
                        if line.startswith("one-time password for "))
        return json.loads(result.stdout)

    @contextmanager
    def gateway(self, *, ca=None, accept_free_capsules=False):
        import ssl

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        forward = f"127.0.0.1:{port}:127.0.0.1:{port}"
        url = f"{'https' if ca else 'http'}://127.0.0.1:{port}"
        tls = (" --tls-cert OperonSI/workspace/data/tls/server.pem --tls-key OperonSI/workspace/data/tls/server.key"
               f" --public-url {url}") if ca else ""
        if accept_free_capsules:
            assert ca
            tls += " --accept-free-capsules"
        command = (self.prefix + f"OperonSI/operonsi host serve --host 127.0.0.1 --port {port}{tls} </dev/null & "
                   "pid=$!; trap 'kill $pid 2>/dev/null || true; wait $pid || true' EXIT; "
                   "read -r -t 420 stop || true")
        with subprocess.Popen([*SSH, "-L", forward, HOST, command], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8") as proc:
            try:
                verify = ssl.create_default_context(cafile=str(ca)) if ca else True
                with httpx.Client(base_url=url, timeout=25, trust_env=False, verify=verify) as web:
                    deadline = time.monotonic() + 45
                    while time.monotonic() < deadline and proc.poll() is None:
                        try:
                            ready = web.get("/ready").raise_for_status().json()
                            if ca and ready["ok"]:
                                assert "root" not in ready
                                root = None
                                break
                            if ready["ok"] and ready["root"].endswith("/" + self.folder + "/OperonSI/workspace"):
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


@contextmanager
def _submission_tunnel(peer, web):
    """A dedicated OpenSSH connection for the disposable Codex client only."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    forward = f"127.0.0.1:{port}:127.0.0.1:{web.base_url.port}"
    url = f"http://127.0.0.1:{port}"
    # In this private installation hold the worker lease and receipt lock until
    # the client disconnects. Bound their lifetime even on loss of the test host.
    command = (peer.prefix + "cd OperonSI/workspace/data; mkdir -p analysis-queue; "
               "exec 8>>analysis-queue/worker.lock; flock -x -w 10 8; "
               "exec 9>>receipts/index.lock; flock -x -w 10 9; "
               "echo locked; read -r -t 45 done || true")
    with subprocess.Popen([*SSH, "-L", forward, HOST, command], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as tunnel:
        try:
            assert tunnel.stdout.readline().strip() == b"locked"
            ready = httpx.get(url + "/ready", trust_env=False, timeout=10).raise_for_status().json()
            assert ready["root"].endswith("/" + peer.folder + "/OperonSI/workspace")
            yield tunnel, url + "/mcp"
        finally:
            if tunnel.poll() is None:
                tunnel.terminate()
            tunnel.wait(timeout=10)


def _verify_tunnel_loss(peer, web, config, tmp_path, capsule, bundle, record_property):
    from concurrent.futures import ThreadPoolExecutor
    from test_codex_lost_response_live import _DISCONNECTS

    cli = peer.cli
    assert cli("analysis", "jobs") == {"jobs": []}
    args = dict(capsule=capsule, request_id="lost-over-ssh")
    with _submission_tunnel(peer, web) as (tunnel, url):
        with _codex({**config, "url": url}, tmp_path / "提交中掉线") as (tools, call):
            assert set(tools) == {"analysis__submit", "analysis__jobs", "analysis__export"}
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(call, "submit", **args)
                deadline = time.monotonic() + 25
                try:
                    while True:
                        jobs = cli("analysis", "jobs")["jobs"]
                        if jobs:
                            break
                        assert not pending.done() and time.monotonic() < deadline
                    accepted, = jobs
                    assert accepted["capsule_id"] == capsule and accepted["state"] == "queued"
                    assert not pending.done() and tunnel.poll() is None
                finally:
                    tunnel.terminate()
                    tunnel.wait(timeout=10)
                with pytest.raises(RuntimeError) as failure:
                    pending.result(timeout=15)
                reason = next((s for s in _DISCONNECTS if s in str(failure.value).lower()), None)
                assert reason
    run = accepted["run_id"]
    assert run != bundle["run_id"]
    deadline = time.monotonic() + 55
    while True:
        rows = [r for r in cli("receipt", "ls")["receipts"] if r["command"] == "analysis.submit"]
        state = cli("analysis", "status", "--run", run)
        if rows and state["state"] == "succeeded":
            break
        assert time.monotonic() < deadline and state["state"] in ("queued", "started", "succeeded")
    receipt, = rows
    assert receipt["state"] == "succeeded" and state == {**accepted, "state": "succeeded"}
    with _codex(config, tmp_path / "隧道重连") as (_, call):
        assert _payload(call("jobs")) == {"jobs": [state]}
        assert _payload(call("submit", **args)) == state
        assert _payload(call("jobs")) == {"jobs": [state]}
        recovered = _payload(call("export", capsule=capsule, run=run))
    assert recovered == {**bundle, "run_id": run}
    assert cli("analysis", "export", "--capsule", capsule, "--run", run) == recovered
    assert cli("analysis", "jobs") == {"jobs": [state]}
    record_property("tunnel_loss", json.dumps({"before": accepted, "client_error": reason,
                    "receipt": receipt["receipt_id"], "after": state,
                    "files": {k: v["sha256"] for k, v in recovered["files"].items()}}))


def _exercise_downloads():
    """Run with the installed Python on the dedicated peer. Only synthetic CSV data."""
    import hashlib
    import json
    import os
    import ssl
    import subprocess
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from pathlib import Path

    from operonsi.assets.plan import finalize_plan
    from operonsi.root_maintenance import tls_rotate

    def sha(raw):
        return hashlib.sha256(raw).hexdigest()

    entries = {"/us/rates.csv": b"USD", "/copy/rates.csv": b"USD",
               "/cn/rates.csv": b"CNY", "/fees.csv": b"2.00"}
    served = dict(entries)
    calls = []
    evidence = []
    folder = Path("sources").resolve()
    folder.mkdir(mode=0o700)
    tls_rotate(folder)
    tls = folder / "tls"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tls / "server.pem", tls / "server.key")

    class Source(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in served:
                self.send_error(404)
                return
            calls.append(self.path)
            body = served[self.path]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    def entry(key, routes, platform="any", version="1"):
        sources = [{"kind": "https", "url": base + route, "size": len(entries[route]),
                    "sha256": sha(entries[route])} for route in routes]
        return {"id": key, "version": version, "platform": platform, "kind": "resource",
                "unpack": "none", "sources": sources}

    def make_plan(name, rows):
        path = folder / (name + ".json")
        doc = finalize_plan({"schema": "asset-plan", "entries": rows,
                             "source": {"type": "library", "name": "summary"}})
        path.write_text(json.dumps(doc))
        return path, folder / name

    def fetch(path, dest, *options, success=True):
        reply = subprocess.run(["OperonSI/operonsi", "--json", "library-installer", "fetch-assets",
                                "--plan", str(path), "--dest", str(dest), *options], timeout=30,
                               env={**os.environ, "OPERONSI_ASSET_CA_BUNDLE": str(tls / "ca.pem")},
                               capture_output=True)
        assert (reply.returncode == 0) == success
        data = json.loads(reply.stdout)
        assert data["verified"] == data["done"] == success
        return data

    def download(name, files, *, success=True):
        path, dest = make_plan(name, [entry(key, routes) for key, routes in files.items()])
        return dest, fetch(path, dest, success=success)

    with ThreadingHTTPServer(("127.0.0.1", 0), Source) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        base = f"https://127.0.0.1:{server.server_port}"
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for index, (route, body) in enumerate(entries.items()):
                calls.clear()
                dest, report = download(f"cold{index}", {"only": [route]})
                assert calls == [route] and report["fetched"] == 1
                raw = (dest / "only" / Path(route).name).read_bytes()
                assert raw == body
                evidence.append({"path": route, "sha256": sha(raw), "bytes": len(raw)})
            served["/us/rates.csv"] = b"bad"
            dest, report = download("wrong", {"only": ["/us/rates.csv"]}, success=False)
            assert report["failed"] == 1 and not (dest / "only/rates.csv").exists()
            calls.clear()
            dest, report = download("all", {"west": ["/us/rates.csv", "/copy/rates.csv"],
                                            "east": ["/cn/rates.csv", "/fees.csv"]})
            assert sorted(calls) == sorted(entries) and report["fetched"] == 3
            assert (dest / "west/rates.csv").read_bytes() == b"USD"
            assert (dest / "east/rates.csv").read_bytes() == b"CNY"
            assert (dest / "east/fees.csv").read_bytes() == b"2.00"
            proof = {"files": evidence, "transfers": report["transfers"], "plan": report["plan_id"]}

            calls.clear()
            rows, prices = [], []
            for platform, version in [("win-x64", "1"), ("win-x64", "2"), ("linux-x64", "1"),
                                      ("darwin-arm64", "1"), ("any", "1")]:
                route = f"/{platform}/{version}/prices.csv"
                body = (platform + "," + version).encode()
                entries[route] = served[route] = body
                rows.append(entry("rates", [route], platform, version))
                prices.append({"platform": platform, "version": version, "route": route,
                               "sha256": sha(body), "bytes": len(body)})
            path, dest = make_plan("prices", rows)
            first = fetch(path, dest, "--max-entries", "1")
            assert len(calls) == first["fetched"] == first["files_total"] == 1
            all_prices = fetch(path, dest, "--only", "rates")
            assert all_prices["plan_id"] == first["plan_id"]
            assert all_prices["fetched"] == 4 and all_prices["skipped"] == 1
            assert sorted(calls) == sorted(row["route"] for row in prices)
            proof["prices"] = {"files": prices, "plan": first["plan_id"], "first": calls[0],
                               "fetched": [first["fetched"], all_prices["fetched"]]}
            print(json.dumps(proof))
        finally:
            server.shutdown()
            worker.join(timeout=10)


def _check_platform_links(peer, prices, approve, record_property):
    def key(row):
        return row["platform"], row["version"]

    expected = {key(row): row["sha256"] for row in prices["files"]}
    total = sum(row["bytes"] for row in prices["files"])
    assert len(set(expected.values())) == 5
    args = ("--plan", "sources/prices.json", "--dest", "sources/prices")
    status = peer.cli("library-installer", "fetch-status", *args)
    assert status["files_expected"] == status["files_verified"] == 5
    assert status["bytes_done"] == status["bytes_declared"] == total
    checked = peer.cli("library-installer", "verify-assets", *args)
    assert checked["verified"] and checked["files_total"] == 5
    assert {key(row): row["observed_sha256"] for row in checked["results"]} == expected
    sources = {key(row): row["target"] for row in checked["results"]}
    assert len(set(sources.values())) == 5
    result = approve("prices")
    assert len(result["installed"]) == 5 and not result["skipped"] and not result["unverified"]
    assert result["bytes_installed"] == total and result["network_downloads"] == 0
    for row in result["installed"]:
        assert row["id"] == "rates"
        source = shlex.quote(sources[key(row)])
        target = shlex.quote(row["path"])
        actual = peer.shell(f"test {target} -ef {source}; sha256sum {target}", label="linked platform asset")
        assert actual.stdout.split()[0] == expected[key(row)]
    repeat = approve("prices")
    assert result["plan_id"] == repeat["plan_id"] == prices["plan"]
    assert not repeat["installed"] and not repeat["network_downloads"] and len(repeat["skipped"]) == 5
    assert {key(row): row["path"] for row in result["installed"]} == {
        key(row): row["path"] for row in repeat["skipped"]}
    assert {key(row) for row in repeat["skipped"]} == set(expected)
    prices.update(linked=len(result["installed"]), reused=len(repeat["skipped"]), bytes=total)
    record_property("remote_platform_assets", json.dumps(prices))


def _check_downloads(peer, passwords, record_property):
    import inspect

    cli = peer.cli
    cli("login", "--user", "supplier", "--password-stdin", stdin=passwords["supplier"] + "\n")
    try:
        code = inspect.getsource(_exercise_downloads) + "\n_exercise_downloads()\n"
        raw = peer.shell("OperonSI/python/bin/python3 -I -B -", stdin=code, label="remote HTTPS transfers")
        proof = json.loads(raw.stdout)
        assert len(proof["files"]) == 4
        west, = [t for t in proof["transfers"] if t["entry"] == "west"]
        assert [row["status"] for row in west["attempts"]] == ["failed", "downloaded"]
        plan = ("--plan", "sources/all.json")
        files = (*plan, "--dest", "sources/all")
        status = cli("library-installer", "fetch-status", *files)
        assert status["files_verified"] == status["files_expected"] == 3
        assert status["bytes_declared"] == status["bytes_done"] == 10
        assert cli("library-installer", "verify-assets", *files)["verified"]

        def approve(name="all"):
            ticket = cli("elevated", "issue", "--purpose", "library-installer.deploy-assets",
                         "--password-stdin", stdin=passwords["supplier"] + "\n")
            return cli("library-installer", "deploy-assets", "--plan", f"sources/{name}.json",
                       "--fetched-dir", f"sources/{name}", "--mode", "link", ticket=ticket["token"])

        result = approve()
        assert result["plan_id"] == proof["plan"] and not result["unverified"]
        assert result["network_downloads"] == 0 and result["bytes_installed"] == 10
        assert sorted(item["id"] for item in result["installed"]) == ["east", "west"]
        for item in result["installed"]:
            target = shlex.quote(item["path"])
            for name in (["rates.csv", "fees.csv"] if item["id"] == "east" else ["rates.csv"]):
                source = "sources/all/" + item["id"] + "/" + name
                peer.shell(f"if test -d {target}; then test {target}/{name} -ef {source}; "
                           f"else test {target} -ef {source}; fi", label="linked download")
        repeat = approve()
        assert len(repeat["skipped"]) == 2 and not repeat["installed"]
        proof.update(linked=3, reused=2, bytes=status["bytes_done"])
        _check_platform_links(peer, proof.pop("prices"), approve, record_property)
        record_property("remote_https", json.dumps(proof))
    finally:
        cli("logout")


def _prepare_file(peer, web, admin, entry, via, directory, record_property):
    from pathlib import Path
    from test_codex_queue_live import _select

    download = os.environ.get("OPERONSI_TEST_REFERENCE_FILE")
    reference = Path(download) if download else Path(__file__).parents[1] / "assets/tables/m49-regions.csv"
    with reference.open("rb") as stream:
        raw = stream.read(69)
    assert len(raw) == entry["size"] == 68
    assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
    assert entry["sources"] == [{"kind": "local", "mode": "hardlink", "path": "m49-regions.csv"}]
    expected = {"path": "m49-regions.csv", "sha256": entry["sha256"], "bytes": len(raw)}
    args = {"path": expected["path"], "sha256": expected["sha256"], "csv": raw.decode()}
    command = "analysis.stage-file"
    body = {"command": command, "args": args}
    if via == "codex":
        config, key = _select(peer.cli, web, command, account="supplier")
        try:
            with _codex(config, directory) as (tools, call):
                assert set(tools) == {"analysis__stage_file"}
                result = _payload(call("stage_file", **args))
        finally:
            peer.cli("mcp-token", "revoke", key)
            assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
    else:
        result = admin.post("/api/execute", json=body).raise_for_status().json()["result"]
    assert result == dict(expected, created=True)
    check = ("test ! -e OperonSI/workspace/data/assets/store.json; "
             "test ! -e OperonSI/workspace/data/assets/blobs/" + entry["sha256"] + "; "
             "source=OperonSI/workspace/data/workspaces/supplier/m49-regions.csv; "
             "test ! -L $source; test ! $source -ef ../m49-regions.csv; cmp $source ../m49-regions.csv; "
             "stat -c '%d %i %a %s %y' $source")
    before = peer.shell(check, label="stage before approval").stdout
    repeat = admin.post("/api/execute", json=body).raise_for_status().json()["result"]
    assert repeat == dict(expected, created=False)
    assert peer.shell(check, label="reused staging").stdout == before
    record_property("staged_source", json.dumps({**expected, "via": via, "downloaded": bool(download),
                    "verified_before_deploy": True, "independent": True, "unchanged": True}))


def _deploy_from_codex(peer, web, admin, password, path, plan, source, target, directory, record_property):
    from test_codex_queue_live import _select

    entry, = plan["entries"]
    size = entry["size"]
    command = "library-installer.deploy-assets"
    config, key = _select(peer.cli, web, command, account="supplier")
    index = "OperonSI/workspace/data/assets/store.json"
    absent = f"test ! -e {target}; test ! -L {target}; test ! -e {index}"
    meta = f"stat -c '%d %i %a %s %y' {source}"
    try:
        with _supplier_deployments(config, directory, admin, password, path, plan) as actions:
            issue, deploy, receipts = actions
            dry = deploy(issue(), **{"dry-run": True})
            assert dry["dry_run"] and not dry["installed"] and dry["entries"][0]["sha256"] == entry["sha256"]
            deploy(issue(), error="asset_over_budget", **{"budget-bytes": size - 1})
            initial = peer.shell(
                f"{absent}; {meta}; mkdir -p OperonSI/workspace/data/assets/blobs; cp -n {source} {target}; "
                f"test ! {source} -ef {target}; cmp {source} {target}", label="independent same-content file")
            denied = issue()
            deploy(denied, error="asset_link_mismatch")
            peer.shell(f"test ! -e {index}; test ! {source} -ef {target}; cmp {source} {target}; "
                       f"test ! -e prior.csv; mv -n {target} prior.csv; {absent}", label="retain unregistered file")
            deploy(denied, error="ticket_consumed")
            peer.shell(absent, label="unspent storage after refusal")
            approved = issue()
            result = deploy(approved, **{"budget-bytes": size})
            assert result["bytes_installed"] == size and not result["skipped"]
            check = (f"test ! -L {target}; test {source} -ef {target}; cmp prior.csv {target}; "
                     f"test ! prior.csv -ef {target}; sha256sum {index}; stat -c '%i %s %y' {index}")
            before = peer.shell(check, label="new registered link").stdout
            deploy(approved, error="ticket_consumed")
            repeat = deploy(issue(), **{"budget-bytes": 0})
            assert not repeat["installed"] and repeat["bytes_skipped"] == size
            assert peer.shell(check, label="unchanged index").stdout == before
            assert peer.shell(meta, label="unchanged source").stdout == initial.stdout
        observed = {row["receipt_id"]: row for row in peer.cli("receipt", "ls")["receipts"]
                    if row["command"] == command}
        assert set(observed) == {row["receipt_id"] for row in receipts}
        for item in receipts:
            actual = observed[item["receipt_id"]]
            assert actual["sha256"] == item["sha256"] and actual["state"] == item["state"]
            assert (actual.get("error") or {}).get("code") == item["error"]
        record_property("supplier", json.dumps({
            "receipts": receipts, "plan": plan["plan_id"], "source_unchanged": True, "samefile": True,
            "installed": result["bytes_installed"], "reused": repeat["bytes_skipped"],
            "index_sha256": before.split()[0], "sha256": entry["sha256"],
        }))
        return result, receipts[4]["receipt_id"]
    finally:
        peer.cli("mcp-token", "revoke", key)
        assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401


@native_client
@pytest.mark.skipif(not (HOST and BUNDLE and SHA), reason="Explicit dedicated peer and portable build required")
@pytest.mark.parametrize("supply", ["http", "codex"])
def test_codex_installed_peer_full_library(tmp_path, record_property, request, supply):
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
        "if test -f OperonSI/workspace/data/root/session.json; then OperonSI/operonsi --json logout; fi",
        label="logout",
    ))
    assert cli("analysis", "discover")["operators"] == []
    peer.shell("OperonSI/tables install ../" + TABLE_WHEEL, label="install tables")
    passwords = {}
    for account, role in (("supplier", "admin"), ("analyst", "agent")):
        ticket = cli("elevated", "issue", "--purpose", "account.create", "--password-stdin", stdin=owner + "\n")
        passwords[account] = cli("account", "create", account, "--role", role, ticket=ticket["token"])
    with peer.gateway() as (web, root):
        _login(web, "owner", owner)
        issued = cli("mcp-token", "issue", "--account", "analyst", "--scope", "analysis.*,analysis.verify-assets,asset.resolve,asset.list")
        config = issued["mcp_config"]["mcpServers"]["operonsi"]
        try:
            assert config["url"] == web.get("/api/status").raise_for_status().json()["listeners"]["mcp"]["url"]
            web.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
            connected = time.monotonic()
            with _codex(config, tmp_path / "跨机分析") as (tools, call):
                assert "asset__resolve" in tools and "library_installer__deploy_assets" not in tools
                assert not {"analysis__submit", "analysis__stage_file", "analysis__link"}.intersection(tools)
                catalog = _payload(call("discover"))
                record_property("mcp_seconds", round(time.monotonic() - connected, 2))
                assert catalog == cli("analysis", "discover")
                names = sorted(item["operator_id"] for item in catalog["operators"])
                assert len(names) == 4 and catalog["table_library"]["state"] == "ready"
                files = {f["id"]: f for op in catalog["operators"] for f in op["assets"]}
                example = _payload(call("discover", library_id="tables", library_version=TABLE_RELEASE,
                                        operator_id="table.m49_region"))["example"]
                revision = _payload(call("save", graph=json.dumps(example["graph"])))["revision"]
                capsule = _payload(call("build", revision=revision, inputs=json.dumps(example["inputs"])))["capsule_id"]
                failure = call("run", capsule=capsule, request_id="before-supply")
                assert failure["isError"]
                error = json.loads(failure["content"][0]["text"])["error"]
                assert error["code"] == "environment_failed" and error["details"]["failed_step"] is None
            with _codex(config, tmp_path / "全库提取", family="asset") as (_, invoke):
                plan = _detail(invoke("resolve", library="tables", version=TABLE_RELEASE,
                                      operators=",".join(names), save=True), root)["plan"]
                assert sorted(plan["operators"]) == [f"tables@{TABLE_RELEASE}:" + n for n in names]
                assert files == {item["id"]: item for item in plan["source"]["files"]}
                entry, = plan["entries"]
                assert entry["id"] == "m49_regions" and entry["size"] == 68
                keys, = _detail(invoke("list"), root)["verification_refs"]
                assert keys["plan_id"] == plan["plan_id"]
            with _codex(config, tmp_path / "远端查缺") as (tools, call):
                assert "analysis__verify_assets" in tools
                before = _payload(call("verify_assets", **keys))
                assert before["verified_count"] == 0 and before["entries"][0]["state"] == "missing"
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
                source = "OperonSI/workspace/data/workspaces/supplier/m49-regions.csv"
                _prepare_file(peer, web, admin, entry, supply, tmp_path / "独立文件准备", record_property)
                assert re.fullmatch("[0-9a-f]{64}", entry["sha256"])
                query = {"command": "analysis.verify-assets", "args": keys}
                assert admin.post("/api/execute", json=query).raise_for_status().json()["result"] == before
                target = "OperonSI/workspace/data/assets/blobs/" + entry["sha256"]
                if supply == "codex":
                    supplied, receipt = _deploy_from_codex(
                        peer, web, admin, passwords["supplier"], path, plan, source, target,
                        tmp_path / "管理员部署", record_property)
                    selection = web.post("/api/mcp-service", json={"key_id": issued["key_id"]})
                    assert selection.raise_for_status().json()["capability"]["effective_key_id"] == issued["key_id"]
                else:
                    task = _approved_task(admin, path, passwords["supplier"])
                    supplied, receipt = task["result"], task["receipt_id"]
                installed, = supplied["installed"]
                assert not supplied["skipped"] and installed["sha256"] == entry["sha256"]
                assert installed["mode"] == "hardlink" and supplied["network_downloads"] == 0
                observed = peer.shell(f"test {source} -ef {target}; sha256sum {target}", label="compare links")
                assert observed.stdout.split()[0] == entry["sha256"]
                repeat = _approved_task(admin, path, passwords["supplier"])
                assert not repeat["result"]["installed"] and len(repeat["result"]["skipped"]) == 1
                assert repeat["receipt_id"] != receipt
                assert repeat["result"]["skipped"][0]["sha256"] == entry["sha256"]
                checked = admin.post("/api/execute", json=query).raise_for_status().json()["result"]
                assert checked["verified_count"] == 1 and checked["entries"][0]["bytes"] == 68
                assert checked["entries"][0]["sha256"] == entry["sha256"]
                admin.post("/api/auth/logout", json={}).raise_for_status()
            from test_codex_queue_live import _select

            review, access = _select(cli, web, "asset.list,asset.remove", account="supplier")
            try:
                held = _check_saved_references(review, tmp_path / "保留引用", root, entry["sha256"], 2)
                assert peer.shell(f"test {source} -ef {target}; sha256sum {target}",
                                  label="preserved referenced file").stdout == observed.stdout
                record_property("held_by_plan_and_capsule", json.dumps(held))
            finally:
                cli("mcp-token", "revoke", access)
                assert web.post("/mcp", headers=review["headers"], json={}).status_code == 401
            selection = web.post("/api/mcp-service", json={"key_id": issued["key_id"]})
            assert selection.raise_for_status().json()["capability"]["effective_key_id"] == issued["key_id"]
            with _codex(config, tmp_path / "原用户查看", family="asset") as (tools, invoke):
                assert "asset__remove" not in tools
                reports = _detail(invoke("list"), root)
                assert not reports.get("plans_incomplete") and reports["verification_refs"] == [keys]
                stored, = reports["store"]
                assert stored["sha256"] == entry["sha256"] and stored["blob_present"]
                assert "ref_count" not in stored and "origin_note" not in stored
            peer.shell("OperonSI/tables remove", label="remove independent library")
            with _codex(config, tmp_path / "供给后复核") as (_, call):
                assert not _payload(call("discover"))["operators"]
                assert _payload(call("verify_assets", **keys)) == checked
                verified, = _payload(call("assets", capsule=capsule))["files"]
                assert verified["verified"] and verified["selector"]["sha256"] == entry["sha256"]
                failed_again = call("run", capsule=capsule, request_id="before-supply")
                assert failed_again["isError"] and json.loads(failed_again["content"][0]["text"])["error"] == error
                result = _payload(call("run", capsule=capsule, request_id="after-supply"))
                assert result["revision"] == revision and result["result"].keys() == {"chart", "report"}
                assert [s["id"] for s in result["steps"]] == ["regions", "chart", "summary"]
                assert all(step["status"] == "succeeded" for step in result["steps"])
                assert result["steps"][0]["outputs"] == {"groups": [
                    {"group": "Africa", "count": 2, "sum": 4, "mean": 2},
                    {"group": "Asia", "count": 1, "sum": 4, "mean": 4},
                ]}
                run = result["run_id"]
                assert _payload(call("run", capsule=capsule, request_id="after-supply")) == result
                rerun = _payload(call("run", capsule=capsule, request_id="rerun"))
                assert rerun["run_id"] != run and rerun["result"] == result["result"]
                assert rerun["steps"] == result["steps"] and rerun["result_sha256"] == result["result_sha256"]
                bundle = _payload(call("export", capsule=capsule, run=run))
                assert bundle["groups_source"] == "regions.groups" and bundle["files"].keys() == {"chart.svg", "report.txt"}
                assert bundle["files"]["chart.svg"]["content"] == result["result"]["chart"]
                assert bundle["files"]["report.txt"]["content"] == result["result"]["report"]
                for name, item in bundle["files"].items():
                    file = tmp_path / name
                    file.write_bytes(item["content"].encode())
                    assert file.stat().st_size == item["bytes"]
                    assert hashlib.sha256(file.read_bytes()).hexdigest() == item["sha256"]
            scoped, key = _select(cli, web, "analysis.submit,analysis.jobs,analysis.export", account="analyst")
            try:
                cli("logout")
                cli("login", "--user", "analyst", "--password-stdin", stdin=passwords["analyst"] + "\n")
                try:
                    _verify_tunnel_loss(peer, web, scoped, tmp_path, capsule, bundle, record_property)
                finally:
                    cli("logout")
                    cli("login", "--user", "owner", "--password-stdin", stdin=owner + "\n")
            finally:
                cli("mcp-token", "revoke", key)
                assert web.post("/mcp", headers=scoped["headers"], json={}).status_code == 401
        finally:
            cli("mcp-token", "revoke", issued["key_id"])
            assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
            web.post("/api/auth/logout", json={}).raise_for_status()
    cli("logout")
    cli("login", "--user", "analyst", "--password-stdin", stdin=passwords["analyst"] + "\n")
    try:
        assert cli("analysis", "verify-assets", "--plan-id", keys["plan_id"],
                   "--content-sha256", keys["content_sha256"]) == checked
        record_property("peer_verified", json.dumps([before, checked]))
        assert cli("analysis", "result", "--capsule", capsule, "--run", run) == result
        assert cli("analysis", "export", "--capsule", capsule, "--run", run) == bundle
    finally:
        cli("logout")
    record_property("peer_run", json.dumps({"seconds": round(time.monotonic() - started, 2),
        "operators": names, "assets": sorted(files), "sha256": observed.stdout.split()[0],
        "plan": plan["plan_id"], "receipt": receipt, "capsule": capsule, "supply": supply,
        "repeat_receipt": repeat["receipt_id"],
        "failed": error["details"]["run_id"], "run": run, "rerun": rerun["run_id"],
        "files": {k: v["sha256"] for k, v in bundle["files"].items()}}))
    _check_downloads(peer, passwords, record_property)


@contextmanager
def _browser(web, tmp_path, browser, *, loopback_cert=None):
    from pathlib import Path
    import shutil

    node = shutil.which("node") or Path.home() / ".local/node/bin/node"
    assert Path(node).is_file(), "Node.js with WebSocket is required for live Studio checks"
    driver = Path(__file__).with_name("studio_restart_live.mjs")
    profile = tmp_path / "browser"
    downloads = tmp_path / "Downloads"
    downloads.mkdir(parents=True)
    prefs = profile / "Default/Preferences"
    prefs.parent.mkdir(parents=True)
    prefs.write_text(json.dumps({
        "download": {"default_directory": str(downloads), "prompt_for_download": False},
        "profile": {"default_content_setting_values": {"automatic_downloads": 1}},
    }), encoding="utf-8")
    url = str(web.base_url.join("/"))
    trust = []
    if loopback_cert is not None:
        from base64 import b64encode
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        assert web.base_url.scheme == "https" and web.base_url.host == "127.0.0.1"
        key = x509.load_pem_x509_certificate(loopback_cert.read_bytes()).public_key()
        spki = key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
        trust = ["--ignore-certificate-errors-spki-list=" + b64encode(hashlib.sha256(spki).digest()).decode("ascii")]

    def studio(phase, **values):
        inputs = {"phase": phase, "url": url, "profile": str(profile), **values}
        result = subprocess.run([node, driver], cwd=tmp_path, input=json.dumps(inputs).encode(),
                                capture_output=True, timeout=240)
        if result.returncode:
            reason = next((row for row in result.stderr.decode("utf-8", "replace").splitlines()
                           if row.startswith("Error: ")), "Browser driver failed")
            for key in ("password", "remotePassword"):
                if values.get(key):
                    reason = reason.replace(values[key], "[redacted]")
            pytest.fail(reason[:130], pytrace=False)
        return json.loads(result.stdout)

    # This temporary browser only visits the local Studio root. Background component
    # downloads can otherwise appear alongside the files being checked.
    with subprocess.Popen([browser, "--headless", "--no-first-run", "--disable-background-networking",
                           "--disable-component-update", "--no-proxy-server",
                           "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                           "--remote-debugging-port=0", f"--user-data-dir={profile}", *trust, url],
                          cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as chrome:
        try:
            yield studio
        finally:
            chrome.terminate()


def _check_peer_signouts(peer, root, count, record_property):
    # The peer only reports counts, never its private sign-in index.
    command = """import json, pathlib
data = pathlib.Path("OperonSI/workspace/data")
records = json.loads((data / "remote_sessions.json").read_bytes())["sessions"].values()
print(json.dumps({"issued":len(records), "revoked":sum(bool(s["revoked_at"]) for s in records),
                  "cli_signed_out":not (data / "root/session.json").exists()}))
"""
    check = peer.shell("OperonSI/python/bin/python3 -I -B -", stdin=command, label="remote logout counts")
    proof = json.loads(check.stdout)
    assert proof == {"issued": count, "revoked": count, "cli_signed_out": True}
    assert not list((root / "secrets/remote-sessions").glob("*.json"))
    record_property("peer_signout", json.dumps(proof))


def _verify_downloads(studio, tmp_path, selected, capsule, run, bundle):
    from test_studio_analysis_live import wait_for_downloads

    if "groups_source" in bundle:
        assert bundle["groups_source"] == "grouped.groups"
        names = ("chart.svg", "report.txt")
    else:
        names = ("groups.json", "chart.svg", "report.txt")
    assert bundle["files"].keys() == set(names)
    assert selected == {"rows": [["北", "2", "4", "2"], ["南,区", "1", "9", "9"]],
                        "capsule": capsule, "run": run}
    files = wait_for_downloads(tmp_path, names=names)
    hashes = {}
    for name, item in bundle["files"].items():
        raw = (files / name).read_bytes()
        assert raw == item["content"].encode("utf-8")
        hashes[name] = hashlib.sha256(raw).hexdigest()
        assert hashes[name] == item["sha256"]
    assert studio("signout") == {"signedOut": True}
    return {**selected, "files": hashes, "signed_out": True}


def _studio_history(peer, tmp_path, browser, password, capsule, run, bundle):
    with peer.gateway() as (web, _), _browser(web, tmp_path, browser) as studio:
        selected = studio("pickup", password=password, account="worker", capsule=capsule, run=run)
        return _verify_downloads(studio, tmp_path, selected, capsule, run, bundle)


class Initiator:
    """An empty source or independently unpacked root with CLI-created test accounts."""

    def __init__(self, tmp_path, record_property):
        from pathlib import Path
        import shutil
        import sys
        import tarfile
        import zipfile

        from operonsi import analysis
        from test_workspace_ssh_live import _environment

        self.env = _environment()
        self.cwd = Path(analysis.__file__).resolve().parents[1]
        self.root = tmp_path / "发起 工作空间"
        self.host = self.cli = [sys.executable, "-B", "-X", "utf8", "-m", "operonsi.entry", "--root", str(self.root)]
        archive = os.environ.get("OPERONSI_TEST_INITIATOR_ARCHIVE")
        expected = os.environ.get("OPERONSI_TEST_INITIATOR_SHA256")
        self.proof = {"platform": sys.platform, "mode": "source"}
        if archive or expected:
            if not archive or not re.fullmatch("[a-f0-9]{64}", expected or ""):
                raise ValueError("Provide the local portable archive and SHA256 together")
            started = time.monotonic()
            destination = tmp_path / "全新 发起端"
            with Path(archive).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError("Local portable archive digest mismatch")
                stream.seek(0)
                destination.mkdir()
                if os.name == "nt":
                    with zipfile.ZipFile(stream) as bundle:
                        bundle.extractall(destination)
                else:
                    with tarfile.open(fileobj=stream, mode="r:gz") as bundle:
                        bundle.extractall(destination, filter="data")
            installation = destination / "OperonSI"
            self.root = installation / "workspace"
            self.cwd = tmp_path / "外部 启动"
            self.cwd.mkdir()
            python = installation / ("python/python.exe" if os.name == "nt" else "python/bin/python3")
            launcher = installation / ("operonsi.cmd" if os.name == "nt" else "operonsi")
            assert python.is_file() and launcher.is_file() and not (self.root / "data").exists()
            self.cli = [launcher]
            self.host = [python, "-I", "-B", "-X", "utf8", "-m", "operonsi.entry", "--root", str(self.root)]
            # Keep the OS OpenSSH client and its configured alias. No host Python or checkout.
            ssh = shutil.which("ssh")
            assert ssh
            if os.name == "nt":
                self.env["PATH"] = os.pathsep.join([str(Path(os.environ["SystemRoot"]) / "System32"),
                                                     str(Path(ssh).parent)])
            else:
                tools = tmp_path / "bin"
                tools.mkdir()
                for name in ("dirname", "ssh"):
                    (tools / name).symlink_to(shutil.which(name))
                self.env["PATH"] = str(tools)
            for name in ("PYTHONHOME", "VIRTUAL_ENV", "PYTHONPATH"):
                self.env.pop(name, None)
            assert all(shutil.which(name, path=self.env["PATH"]) is None for name in ("python", "python3", "pip"))
            self.proof.update(mode="portable", archive_sha256=expected, install_seconds=round(time.monotonic() - started, 2),
                              host_python_on_path=False)
        if os.name == "nt":
            import ctypes

            self.proof["admin"] = bool(ctypes.windll.shell32.IsUserAnAdmin())
        self.call("account", "bootstrap-token")
        self.owner = self.call("account", "bootstrap", "--user", "owner", "--token-file")
        self.login("owner", self.owner)
        try:
            if archive:
                listing = self.call("analysis", "discover")
                assert listing["operators"] == [] and listing["table_library"]["state"] == "absent"
                self.proof["local_operators"] = 0
            grant = self.call("elevated", "issue", "--purpose", "account.create",
                              "--password-stdin", stdin=self.owner + "\n")
            self.analyst = self.call("account", "create", "alice", "--role", "agent", ticket=grant["token"])
        finally:
            self.call("logout")
        record_property("initiator", json.dumps(self.proof))

    def call(self, *args, stdin="", ticket=None):
        from test_workspace_ssh_live import _checked

        env = dict(self.env)
        if ticket:
            env["OPERONSI_TICKET"] = ticket
        result = subprocess.run([*self.cli, "--json", *args], cwd=self.cwd, env=env, timeout=60,
                                input=stdin.encode(), capture_output=True)
        if result.returncode:
            code = re.search(rb'"code":\s*"([a-z_]+)"', result.stderr)
            pytest.fail(f"Local {args[:2]} failed: {code.group(1) if code else result.returncode}", pytrace=False)
        if args[:2] in (("account", "bootstrap"), ("account", "create")):
            return next(line.split(": ", 1)[1] for line in result.stderr.decode("utf-8").splitlines()
                        if line.startswith("one-time password for "))
        data = json.loads(result.stdout)
        if args[:2] in (("account", "bootstrap-token"), ("elevated", "issue")):
            return data
        return _checked(data)

    def login(self, account, password):
        result = self.call("login", "--user", account, "--password-stdin", stdin=password + "\n")
        assert result["logged_in"] and result["username"] == account

    def serve(self, *, on_start=None):
        from test_workspace_ssh_live import serve_root

        return serve_root(self.root, self.cwd, entry=self.host, env=self.env, on_start=on_start)


@pytest.mark.parametrize("missing", ["archive", "digest", "mismatch"])
def test_local_package_checks_precede_installation_and_remote_access(tmp_path, monkeypatch, missing):
    archive = tmp_path / "unverified.zip"
    archive.write_bytes(b"invalid package")
    for name, value in [("ARCHIVE", str(archive)), ("SHA256", "0" * 64)]:
        key = "OPERONSI_TEST_INITIATOR_" + name
        if (missing == "archive" and name == "ARCHIVE") or (missing == "digest" and name == "SHA256"):
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unexpected process"))
    with pytest.raises(ValueError, match="Local portable archive|Provide the local portable"):
        _workspace_pair(tmp_path, None, None)
    assert list(tmp_path.iterdir()) == [archive]


def test_initiator_accounts_and_reopened_gateway(tmp_path, record_property):
    initiator = Initiator(tmp_path, record_property)
    initiator.login("alice", initiator.analyst)
    assert initiator.call("analysis", "list") == {"graphs": [], "capsules": []}
    initiator.call("logout")
    for user, password in (("owner", initiator.owner), ("alice", initiator.analyst)):
        with initiator.serve() as web:
            _login(web, user, password)
            info = web.get("/api/bootstrap").raise_for_status().json()
            assert info["authenticated"] is True
            web.post("/api/auth/logout", json={}).raise_for_status()
    assert not (initiator.root / "data/root/session.json").exists()


def _installed_peer(request, record_property):
    peer = Peer()
    record_property("trial", peer.folder)
    record_property("bundle_sha256", SHA)
    record_property("install_seconds", peer.install())
    peer.cli("account", "bootstrap-token")
    owner = peer.cli("account", "bootstrap", "--user", "owner", "--token-file")
    peer.cli("login", "--user", "owner", "--password-stdin", stdin=owner + "\n")
    request.addfinalizer(lambda: peer.shell(
        "if test -f OperonSI/workspace/data/root/session.json; then OperonSI/operonsi --json logout; fi",
        label="logout",
    ))

    def ticket(purpose):
        return peer.cli("elevated", "issue", "--purpose", purpose, "--password-stdin", stdin=owner + "\n")["token"]

    password = peer.cli("account", "create", "worker", "--role", "agent", ticket=ticket("account.create"))
    return peer, password, ticket


def _workspace_pair(tmp_path, request, record_property, *, grant_worker=False):
    from test_workspace_ssh_live import CSV, PATH, _meta

    initiator = Initiator(tmp_path, record_property)
    peer, password, ticket = _installed_peer(request, record_property)
    if grant_worker:
        result = peer.cli("account", "grant-compute", "worker", ticket=ticket("account.grant-compute:worker"))
        assert result["compute_granted"] is True
    peer.cli("logout")
    peer.shell("OperonSI/tables install ../" + TABLE_WHEEL, label="install tables")
    remote = peer.shell("cd OperonSI/workspace && pwd -P").stdout.strip()
    assert remote.endswith("/" + peer.folder + "/OperonSI/workspace")
    peer.cli("login", "--user", "worker", "--password-stdin", stdin=password + "\n")
    assert peer.cli("analysis", "import-csv", "--path", PATH, "--csv-stdin", stdin=CSV.decode()) == _meta(PATH, CSV)
    peer.cli("logout")

    return peer, password, remote, initiator


def _interrupting_entry(peer):
    """A one-shot SSH test entry beside an untouched disposable installation."""
    # Pass stdin directly to the installed launcher. No login or request is
    # inspected. Arm only after sign-in. End this command on an actual queued
    # answer, before OpenSSH has sent the reply to the calling root.
    entry = r"""#!/bin/sh
set -eu
umask 077
here="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)"
test "$#" = 3 && test "$1" = --root && test "$2" = "$here" && test "$3" = __remote-exec || exit 2
cd "$here"
root="$(cd ../OperonSI/workspace && pwd -P)"
set -- "$root/bin/operonsi" --root "$root" __remote-exec
if ! test -d armed || test -e interrupted; then
    exec "$@"
fi
"$@" | ../OperonSI/python/bin/python3 -I -B -c '
import json, signal, sys
raw = sys.stdin.buffer.read()
reply = json.loads(raw)
job = reply.get("result", {}).get("data", {})
if reply.get("ok") is True and job.get("state") == "queued":
    with open("interrupted", "x") as proof:
        json.dump({k: job[k] for k in ("capsule_id", "run_id", "state")}, proof)
    signal.raise_signal(signal.SIGTERM)
    sys.exit(1)
sys.stdout.buffer.write(raw)
'
"""
    result = peer.shell("mkdir interrupt && mkdir interrupt/bin && "
                        "cat >interrupt/bin/operonsi && chmod 700 interrupt/bin/operonsi && "
                        "cd interrupt && pwd -P", stdin=entry, label="prepare SSH test entry")
    path = result.stdout.strip()
    assert path.endswith("/" + peer.folder + "/interrupt")
    return path


def _queue_after_command_loss(peer, password, root, tools_for, capsule, before):
    from operonsi.receipts import ReceiptStore
    from test_workspace_ssh_live import _checked

    peer.shell("mkdir interrupt/armed", label="arm one command")
    with tools_for(["submit"], "单次 SSH 中断") as act:
        act("submit", target="interrupt", capsule=capsule, request_id="rerun", error="remote_unreachable")
    accepted = _checked(json.loads(peer.shell("cat interrupt/interrupted", label="interrupted command").stdout))
    assert accepted["state"] == "queued" and accepted["capsule_id"] == capsule
    assert accepted["run_id"] not in {row["run_id"] for row in before}
    peer.cli("login", "--user", "worker", "--password-stdin", stdin=password + "\n")
    try:
        assert peer.cli("analysis", "jobs")["jobs"] == [*before, accepted]
    finally:
        peer.cli("logout")
    receipts = _checked(ReceiptStore(root / "data").list("workspace"))
    failed, = [r for r in receipts if r["target"] == "interrupt" and r["command"] == "workspace.submit"]
    assert failed["state"] == "failed" and failed["error"]["code"] == "remote_unreachable"
    assert "run_id" not in failed and "workspace" not in failed
    with tools_for(["submit", "list"], "单次 SSH 恢复") as act:
        assert act("list")["jobs"] == [*before, accepted]
        for target in ("interrupt", "lab"):
            assert act("submit", target=target, capsule=capsule, request_id="rerun") == accepted
        assert act("list")["jobs"] == [*before, accepted]
    receipts = _checked(ReceiptStore(root / "data").list("workspace"))
    recovered = [r for r in receipts if r.get("run_id") == accepted["run_id"] and r["command"] == "workspace.submit"]
    assert sorted(r["target"] for r in recovered) == ["interrupt", "lab"]
    assert all(r["state"] == "succeeded" and r["workspace"]["state"] == "queued" for r in recovered)
    return {"failed_receipt": failed["receipt_id"], "error": failed["error"]["code"],
            "before_retry": accepted, "recovered_receipts": [r["receipt_id"] for r in recovered]}


@native_client
@pytest.mark.skipif(not (HOST and BUNDLE and SHA), reason="Explicit dedicated peer and portable build required")
def test_codex_ssh_installed_workspace(tmp_path, record_property, request):
    from operonsi import analysis
    from operonsi.receipts import ReceiptStore
    from test_codex_lost_response_live import _DISCONNECTS, _drop_first_reply
    from test_workspace_ssh_live import (CSV, PATH, PRIVATE, VERBS, _checked, _json, _meta, _via, _wait)

    started = time.monotonic()
    peer, password, remote, initiator = _workspace_pair(tmp_path, request, record_property)
    root, local = initiator.root, initiator.call
    initiator.login("owner", initiator.owner)
    profile = local("remote", "add", "--channel", "ssh", "--name", "lab", "--ssh-host", HOST,
                    "--remote-root", remote)
    interrupted_profile = local("remote", "add", "--channel", "ssh", "--name", "interrupt", "--ssh-host", HOST,
                                "--remote-root", _interrupting_entry(peer))
    assert interrupted_profile["root_id"] == profile["root_id"]
    local("logout")
    initiator.login("alice", initiator.analyst)
    local("remote", "login", "lab", "--username", "worker", "--password-stdin", stdin=password + "\n")
    local("remote", "login", "interrupt", "--username", "worker", "--password-stdin", stdin=password + "\n")
    shown = local("remote", "show", "lab")
    assert shown["root_id"] == profile["root_id"] and shown["account"] == "worker"
    confirmed = dict(target="lab", expected_root_id=profile["root_id"], expected_account="worker")

    def workspace(action, *args):
        return local("workspace", action, "--target", "lab", "--expected-root-id", profile["root_id"],
                     "--expected-account", "worker", *args)

    @contextmanager
    def tools_for(verbs, session, *, drop=None):
        with initiator.serve() as web:
            _login(web, "owner", initiator.owner)
            args = {"account": "alice", "scope": ",".join("workspace." + v for v in verbs), "expires": "1d"}
            issued = web.post("/api/execute", json={"command": "mcp-token.issue", "args": args})
            issued = issued.raise_for_status().json()["result"]
            config = issued["mcp_config"]["mcpServers"]["operonsi"]
            key = {"key_id": issued["key_id"]}
            try:
                web.post("/api/mcp-service", json=key).raise_for_status()
                with ExitStack() as clients:
                    endpoint = config
                    if drop:
                        endpoint, calls, committed = clients.enter_context(
                            _drop_first_reply(config, root, drop, "submit", family="workspace"))
                    tools, call = clients.enter_context(_codex(endpoint, tmp_path / session, family="workspace"))
                    assert set(tools) == {"workspace__" + verb for verb in verbs}
                    yield _via(call, confirmed)
                if drop:
                    assert len(calls) == 1
                    receipt, = [row for row in _checked(committed) if row["receipt_id"] not in seen]
                    seen.add(receipt["receipt_id"])
                    assert receipt["workspace"] == {"account": "worker", "root_id": profile["root_id"],
                                                    "capsule_id": capsule, "run_id": receipt["run_id"],
                                                    "state": "queued"}
                    interrupted.append({"phase": drop, "posts": len(calls), "receipt": receipt["receipt_id"],
                                        "run_id": receipt["run_id"]})
            finally:
                reply = web.post("/api/execute", json={"command": "mcp-token.revoke", "args": key})
                assert reply.raise_for_status().json()["ok"]
                assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
                web.post("/api/auth/logout", json={}).raise_for_status()

    first_connect = time.monotonic()
    with tools_for(VERBS, "编图") as act:
        record_property("initiator_mcp_seconds", round(time.monotonic() - first_connect, 2))
        act("files", expected_account="other", error="remote_target_changed")
        assert act("files", path="11 月") == {"directories": [], "files": [{"path": PATH, "bytes": len(CSV)}]}
        meta = act("inspect", path=PATH)
        assert meta == _meta(PATH, CSV)
        graph = _json(analysis._group_graph("地区", "净额"))
        revision = act("save", graph=graph, create_only=True)["revision"]
        act("save", graph=graph, create_only=True, error="revision_conflict")
        built = act("build", revision=revision, files={"csv": meta})
        capsule = built["capsule_id"]

    # Drop real MCP replies on the initiating host. The remote worker remains offline.
    seen = set()
    interrupted = []
    for phase, key in (("headers", "work"), ("body", "discard")):
        with tools_for(["submit"], "断线-" + phase, drop=phase) as act:
            with pytest.raises(RuntimeError, match="(?i)" + "|".join(_DISCONNECTS)) as failure:
                act("submit", capsule=capsule, request_id=key)
        interrupted[-1]["client_error"] = next(s for s in _DISCONNECTS if s in str(failure.value).lower())
    peer.cli("login", "--user", "worker", "--password-stdin", stdin=password + "\n")
    try:
        jobs = peer.cli("analysis", "jobs")["jobs"]
    finally:
        peer.cli("logout")
    assert jobs == [{"capsule_id": capsule, "state": "queued", "run_id": row["run_id"]} for row in interrupted]
    queued, extra = jobs
    run = queued["run_id"]
    assert run != extra["run_id"]
    record_property("ssh_disconnected", json.dumps(interrupted))
    with tools_for(["list", "submit", "cancel"], "提交恢复") as act:
        assert act("list")["jobs"] == jobs
        assert act("submit", capsule=capsule, request_id="work") == queued
        assert act("submit", capsule=capsule, request_id="discard") == extra
        assert act("list")["jobs"] == jobs
        cancelled = act("cancel", run=extra["run_id"])
        assert cancelled == {**extra, "state": "cancelled"}
    assert workspace("status", "--run", run) == queued
    receipts = _checked(ReceiptStore(root / "data").list("workspace"))
    assert any(r["command"] == "workspace.submit" and r["run_id"] == run
               and r["executor"]["account"] == "alice" and r["workspace"]["account"] == "worker"
               for r in receipts)
    peer.shell("OperonSI/tables remove", label="remove independent library")
    with peer.gateway(), tools_for(["list", "status", "export"], "只读重连") as act:
        done = _wait(lambda value: act("status", run=value), queued, "succeeded")
        act("submit", capsule=capsule, request_id="denied", error="scope_denied")
        history = act("list")
        assert sorted(history["jobs"], key=lambda item: item["state"]) == [cancelled, done]
        bundle = act("export", capsule=capsule, run=run)
    assert workspace("export", "--capsule", capsule, "--run", run) == bundle
    assert workspace("submit", "--capsule", capsule, "--request-id", "work") == done
    loss = _queue_after_command_loss(peer, password, root, tools_for, capsule, [done, cancelled])
    with peer.gateway(), tools_for(["submit", "list", "status", "export"], "明确重跑") as act:
        new_job = act("submit", capsule=capsule, request_id="rerun")
        rerun = new_job["run_id"]
        assert rerun == loss["before_retry"]["run_id"] and rerun not in {run, extra["run_id"]}
        again = _wait(lambda value: act("status", run=value), new_job, "succeeded")
        assert act("submit", capsule=capsule, request_id="rerun") == again
        assert act("export", capsule=capsule, run=rerun) == {**bundle, "run_id": rerun}
        assert act("list")["jobs"] == [done, cancelled, again]
    peer.cli("login", "--user", "worker", "--password-stdin", stdin=password + "\n")
    flags = ("--capsule", capsule, "--run", run)
    local_export = peer.cli("analysis", "export", *flags)
    assert local_export["groups_source"] == "grouped.groups"
    actual = peer.cli("analysis", "result", *flags)
    assert actual["status"] == "succeeded" and actual["revision"] == revision
    assert actual["result"].keys() == {"chart", "report"}
    grouped = actual["steps"][0]
    assert grouped["id"] == "grouped" and grouped["outputs"].keys() == {"groups"}
    assert bundle == dict(local_export, group_log={"groups": grouped["outputs"]["groups"],
                                                  "sha256": grouped["port_sha256"]["groups"]})
    assert peer.cli("analysis", "result", "--capsule", capsule, "--run", rerun) == {**actual, "run_id": rerun}
    assert peer.cli("analysis", "jobs") == {"jobs": [done, cancelled, again]}
    assert peer.cli("analysis", "export", "--capsule", capsule, "--run", rerun) == {**local_export, "run_id": rerun}
    peer.cli("logout")
    assert again == {**loss["before_retry"], "state": "succeeded"}
    record_property("ssh_command_loss", json.dumps({**loss, "after": again}))
    assert set(bundle["files"]) == {"chart.svg", "report.txt"}
    assert bundle["group_log"]["groups"] == [
        {"group": "北", "count": 2, "sum": 4, "mean": 2},
        {"group": "南,区", "count": 1, "sum": 9, "mean": 9}]
    from test_analysis_queue import snapshot
    from test_cli_output_files import resume_delivery

    folder = tmp_path / "远程 交付" / "北与南"
    args = ("workspace", "export", "--target", "lab", "--expected-root-id", profile["root_id"],
            "--expected-account", "worker", *flags, "--output-dir", str(folder))
    summary, recovered = resume_delivery(initiator, tmp_path / "paused", folder, "chart.svg", args, bundle)
    hashes = recovered["files"]
    record_property("ssh_cli_resume", json.dumps(recovered))
    stamps = snapshot(folder)
    assert workspace("export", *flags, "--output-dir", str(folder)) == summary
    assert snapshot(folder) == stamps
    record_property("ssh_cli_saved", json.dumps({"run": run, "files": hashes, "repeat_unchanged": True}))
    assert not list((root / "data").rglob("plan.json"))
    assert not (root / "data/incoming").exists()
    for path in (root / "data").rglob("*"):
        if path.is_file() and PRIVATE.encode() in path.read_bytes():
            pytest.fail("Remote source data found at the initiator", pytrace=False)
    for index, target in enumerate(("interrupt", "lab")):
        info = local("remote", "show", target)
        assert info["root_id"] == profile["root_id"] and info["account"] == "worker"
        signed_out = local("remote", "logout", target, "--expected-root-id", info["root_id"],
                           "--expected-account", "worker", "--expected-expires-at", info["session_expires_at"])
        assert signed_out == {"name": target, "account": "worker", "root_id": profile["root_id"],
                              "local_removed": True, "remote_revoked": True}
        assert not local("remote", "show", target)["accounts"]
        if index == 0:
            assert workspace("status", "--run", run) == done
    _check_peer_signouts(peer, root, 2, record_property)
    local("logout")
    assert not (root / "data/root/session.json").exists()
    browser = os.environ.get("OPERONSI_TEST_SSH_BROWSER")
    if browser:
        pickup = _studio_history(peer, tmp_path, browser, password, capsule, run, bundle)
        record_property("ssh_studio", json.dumps(pickup))
    record_property("ssh_workspace", json.dumps({
        "seconds": round(time.monotonic() - started, 2), "methods": VERBS, "capsule": capsule, "revision": revision,
        "run": run, "rerun": rerun, "cancelled": extra["run_id"], "files": {k: v["sha256"] for k, v in bundle["files"].items()}}))


@pytest.mark.skipif(not (HOST and BUNDLE and SHA and os.getenv("OPERONSI_TEST_SSH_BROWSER")),
                    reason="Explicit peer, portable build and desktop browser required")
def test_studio_ssh_installed_workspace(tmp_path, record_property, request):
    from operonsi.root_state import root_fingerprint
    from test_workspace_ssh_live import CSV, PATH, PRIVATE, _meta

    started = time.monotonic()
    peer, password, remote, initiator = _workspace_pair(tmp_path, request, record_property, grant_worker=True)
    root = initiator.root
    browser = os.environ["OPERONSI_TEST_SSH_BROWSER"]
    initiator.login("owner", initiator.owner)
    try:
        profile = initiator.call("remote", "add", "--channel", "ssh", "--name", "lab",
                                 "--ssh-host", HOST, "--remote-root", remote)
    finally:
        initiator.call("logout")
    with initiator.serve() as web:
        with _browser(web, tmp_path / "owner", browser) as studio:
            assert studio("connect", account="owner", password=initiator.owner,
                          executor=profile["root_id"]) == {"verified": True}
            assert studio("signout") == {"signedOut": True}
        with _browser(web, tmp_path / "analyst", browser) as studio:
            saved = studio("access", password=initiator.analyst, remotePassword=password)
            assert saved["local"] == f"Current workspace · {root_fingerprint(root)} · alice"
            assert saved["peer"] == profile["root_id"] != root_fingerprint(root)
            assert studio("signout") == {"signedOut": True}

    # A fresh browser and initiating service must find the same actor's sign-in.
    with initiator.serve() as web, _browser(web, tmp_path / "reconnected", browser) as studio:
        assert studio("recheck", password=initiator.analyst) == {**saved, "remoteSignedOut": True}
        assert studio("signout") == {"signedOut": True}

    peer.cli("login", "--user", "worker", "--password-stdin", stdin=password + "\n")
    try:
        listing = peer.cli("analysis", "list")
        assert listing == {"graphs": [], "capsules": []}
        assert peer.cli("analysis", "jobs") == {"jobs": []}
        assert peer.cli("analysis", "inspect", "--path", PATH) == _meta(PATH, CSV)
    finally:
        peer.cli("logout")
    _check_peer_signouts(peer, root, 1, record_property)
    assert not list((root / "data").rglob("plan.json")) and not (root / "data/incoming").exists()
    for path in (root / "data").rglob("*"):
        if path.is_file() and PRIVATE.encode() in path.read_bytes():
            pytest.fail("Remote CSV marker found in initiating data", pytrace=False)
    record_property("initiating_studio", json.dumps({
        "seconds": round(time.monotonic() - started, 2), **saved, "peer_history": listing,
        "remote_signed_out": True, "local_draft_unchanged": True}))


@contextmanager
def _installed_https(tmp_path, record_property, request, *, receive=False):
    from test_codex_sync_recovery_live import _tables

    source = Initiator(tmp_path, record_property)
    assert source.proof["mode"] == "portable"
    _tables(source, "install")
    peer, password, ticket = _installed_peer(request, record_property)
    peer.cli("root", "tls", "rotate", ticket=ticket("root.tls"))
    ca = tmp_path / "peer-ca.pem"
    ca.write_text(peer.shell("cat OperonSI/workspace/data/tls/ca.pem").stdout, encoding="ascii")
    expected, = [row for row in peer.cli("root", "targets")["targets"] if row["local"]]
    local = source.call
    with peer.gateway(ca=ca, accept_free_capsules=receive) as (web, _), ExitStack() as cleanup:
        cleanup.callback(peer.cli, "logout")
        source.login("owner", source.owner)
        cleanup.callback(local, "logout")
        origin = str(web.base_url).rstrip("/")
        profile = local("remote", "add", "--name", "lab", "--channel", "https", "--target", origin)
        assert not profile["identity_verified"] and profile["service_address"] == origin + "/"
        source.env["SSL_CERT_FILE"] = str(ca)
        verified = local("remote", "connect", "lab")
        pin = verified["root_id"]
        assert pin == expected["root_id"] and pin
        assert verified["identity_verified"] and not verified["logged_in"] and not verified["selectable"]
        local("logout")
        source.login("alice", source.analyst)
        profile = local("remote", "show", "lab")
        assert profile["state"] == "sign_in_required" and not profile["accounts"]
        signed = local("remote", "login", "lab", "--username", "worker", "--expected-root-id", pin,
                       "--expected-service-address", profile["service_address"], "--password-stdin",
                       stdin=password + "\n")
        assert signed["account"] == "worker" and signed["compute_granted"] is signed["analysis_submission"] is False
        identity = ("--expected-root-id", pin, "--expected-account", "worker")

        def sign_out():
            ended = local("remote", "logout", "lab", *identity, "--expected-expires-at", signed["expires_at"])
            assert ended["remote_revoked"] and ended["local_removed"]
            assert not local("remote", "show", "lab")["accounts"]

        cleanup.callback(sign_out)
        yield source, peer, ticket, pin, identity
    assert web.is_closed and not (source.root / "data/root/session.json").exists()
    _check_peer_signouts(peer, source.root, 1, record_property)


def _freeze_example(source, csv):
    example = source.call("analysis", "discover")["example"]["graph"]
    rev = source.call("analysis", "save", "--graph-stdin", stdin=json.dumps(example))["revision"]
    cap = source.call("analysis", "build", "--revision", rev, "--csv-stdin", stdin=csv)["capsule_id"]
    plan, = (source.root / "data/analysis").glob(f"*/capsules/{cap}/plan.json")
    return rev, cap, plan


@pytest.mark.skipif(not (HOST and BUNDLE and SHA and os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE")),
                    reason="Dedicated peer and portable archives required")
def test_https_compute_access_from_installed_root(tmp_path, record_property, request):
    with _installed_https(tmp_path, record_property, request) as (source, peer, ticket, pin, identity):
        local = source.call
        rev, cap, plan = _freeze_example(source, "group,value\nlocal-only,5\n")
        digest = hashlib.sha256(plan.read_bytes()).hexdigest()
        grants = []
        for granted in (False, True, False):
            if grants:
                command = "grant-compute" if granted else "revoke-compute"
                change = peer.cli("account", command, "worker", ticket=ticket(f"account.{command}:worker"))
                assert change["compute_granted"] is granted
            check = local("remote", "check", "lab")
            review = local("analysis", "review", "--target", "lab", "--capsule", cap, *identity)
            assert check["root_id"] == pin and check["account"] == "worker" and check["signed_in"]
            assert check["compute_granted"] is review["compute_granted"] is granted
            assert check["plan_sent"] is review["sent"] is review["analysis_submission"] is False
            assert review["quota"] is review["cost"] is None
            assert review["capsule_id"] == cap and review["revision"] == rev
            assert not local("remote", "show", "lab")["selectable"]
            grants.append(granted)
        assert local("analysis", "list")["capsules"][0]["runs"] == []
        assert hashlib.sha256(plan.read_bytes()).hexdigest() == digest
    peer.shell("test ! -e OperonSI/workspace/data/incoming && test ! -e OperonSI/workspace/data/analysis",
               label="no remote capsule or project")
    record_property("https_installed", json.dumps({
        "transport": "HTTPS through dedicated loopback SSH port forward", "root": pin, "grants": grants,
        "capsule": cap, "revision": rev, "plan_sha256": digest, "plan_sent": False,
        "peer_analysis": False, "incoming": False, "local_runs": 0, "revoked": True,
    }))


def _incoming_proof(peer):
    command = """import hashlib, json, pathlib
data = pathlib.Path("OperonSI/workspace/data")
assert not (data / "analysis").exists()
assert not any(p.is_file() for p in (data / "workspaces").rglob("*"))
base, = (data / "incoming").iterdir()
job, = (base / "jobs").iterdir()
capsule, = (base / "capsules").iterdir()
record, = (capsule / "runs").glob("*.json")
request = job / "request.json"
row = json.loads(request.read_bytes())["request"]
target = row["target"]
grant = data / "accounts/compute-grants" / hashlib.sha256(target["account"].encode()).hexdigest()
assert base.name == target["binding"] == grant.read_text().partition(":")[0]
assert job.name == record.stem == row["run_id"] and capsule.name == row["capsule_id"]
assert json.loads((job / "claim.json").read_bytes()) == {"action":"execute"}
assert not list((base / "cache").iterdir())
def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()
print(json.dumps(dict(account=target["account"], root_id=target["root_id"], run_id=job.name,
                      capsule_id=capsule.name, request_sha256=digest(request),
                      plan_sha256=digest(capsule / "plan.json"), record_sha256=digest(record))))
"""
    return json.loads(peer.shell("OperonSI/python/bin/python3 -I -B -", stdin=command, label="incoming digests").stdout)


@pytest.mark.skipif(not (HOST and BUNDLE and SHA and os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE")),
                    reason="Dedicated peer and portable archives required")
def test_https_compute_delegation_from_installed_root(tmp_path, record_property, request):
    with _installed_https(tmp_path, record_property, request, receive=True) as (source, peer, ticket, pin, identity):
        local = source.call
        listing = peer.cli("analysis", "discover")
        assert not listing["operators"] and listing["table_library"]["state"] == "absent"
        assert peer.cli("account", "grant-compute", "worker",
                        ticket=ticket("account.grant-compute:worker"))["compute_granted"]
        limits = peer.cli("account", "set-compute-limits", "worker", "--max-plan-bytes", "4194304",
                          "--max-runs", "1", "--max-running", "1", "--step-budget", "3",
                          ticket=ticket("account.set-compute-limits:worker:4194304:1:1:3"))["limits"]
        rev, cap, plan = _freeze_example(source, "group,value\n北,3\n南,9\n北,5\n")
        digest = hashlib.sha256(plan.read_bytes()).hexdigest()
        target = ("--target", "lab", *identity)
        review = local("analysis", "review", "--capsule", cap, *target)
        selected = {"name": "lab", "root_id": pin, "account": "worker"}
        assert review["target"] == selected and review["revision"] == rev and review["capsule_id"] == cap
        assert review["analysis_submission"] and not review["sent"] and review["cost"] == 0
        assert review["steps"] == 3 and review["quota"]["limits"] == limits
        assert not any(review["quota"]["usage"].values()) and re.fullmatch("[a-f0-9]{64}", review["confirmation"])
        peer.shell("test ! -e OperonSI/workspace/data/incoming", label="review sent no plan")
        submit = ("analysis", "delegate", "--capsule", cap, *target, "--confirmation", review["confirmation"],
                  "--request-id", "installed-https")
        first = local(*submit)
        run = first["run_id"]
        assert first == dict(target=selected, capsule_id=cap, run_id=run, state="queued")
        assert local("analysis", "list")["capsules"][0]["runs"] == []
        collect = ("analysis", "collect", "--run", run, *target)
        deadline = time.monotonic() + 90
        while not (done := local(*collect))["collected"]:
            assert done["state"] in ("queued", "started") and time.monotonic() < deadline
            time.sleep(.3)
        assert done == dict(first, state="succeeded", collected=True)
        assert local(*submit) == dict(first, state="succeeded") and local(*collect) == done
        check = local("remote", "check", "lab")
        usage = check["quota"]["usage"]
        assert not check["analysis_submission"] and check["quota"]["limits"] == limits and check["cost"] == 0
        assert usage["accepted_runs"] == 1 and usage["recorded_steps"] == 3
        assert usage["stored_plan_bytes"] == review["plan_bytes"] == plan.stat().st_size
        assert local("analysis", "list")["capsules"][0]["runs"] == [run]
        ids = ("--capsule", cap, "--run", run)
        result = local("analysis", "result", *ids)
        record = plan.parent / "runs" / (run + ".json")
        assert json.loads(record.read_bytes())["record"] == result
        assert result["status"] == "succeeded" and result["revision"] == rev
        assert sorted(s["operator"]["operator_id"] for s in result["steps"]) == ["chart.bar", "report.summary", "table.group"]
        assert result["result"].keys() == {"chart", "report"}
        assert result["steps"][0]["outputs"] == {"groups": [
            {"group": "北", "count": 2, "sum": 8, "mean": 4},
            {"group": "南", "count": 1, "sum": 9, "mean": 9},
        ]}
        folder = tmp_path / "导出"
        bundle = local("analysis", "export", *ids, "--output-dir", str(folder))
        assert bundle["result_sha256"] == result["result_sha256"]
        assert bundle["groups_source"] == "grouped.groups" and bundle["files"].keys() == {"report.txt", "chart.svg"}
        for name, item in bundle["files"].items():
            raw = (folder / name).read_bytes()
            assert len(raw) == item["bytes"] and hashlib.sha256(raw).hexdigest() == item["sha256"]
        assert {p.name for p in folder.iterdir()} == set(bundle["files"])
        assert (folder / "report.txt").read_bytes() == result["result"]["report"].encode()
        assert (folder / "chart.svg").read_bytes() == result["result"]["chart"].encode()
        assert hashlib.sha256(plan.read_bytes()).hexdigest() == digest
        outgoing = plan.parents[2] / "outgoing" / (run + ".json")
        proof = _incoming_proof(peer)
        assert proof == dict(root_id=pin, account="worker", capsule_id=cap, run_id=run, plan_sha256=digest,
                             request_sha256=hashlib.sha256(outgoing.read_bytes()).hexdigest(),
                             record_sha256=hashlib.sha256(record.read_bytes()).hexdigest())
        assert peer.cli("analysis", "discover") == listing
    record_property("https_installed_delegation", json.dumps({
        **proof, "revision": rev, "platform": source.proof["platform"], "transport": "HTTPS via SSH loopback",
        "quota": check["quota"], "cost": check["cost"], "result_sha256": result["result_sha256"],
        "exports": bundle["files"], "peer_operators": 0, "peer_authoring": False, "peer_workspace_files": 0,
        "initial": first["state"], "collected": done["state"], "same_run_retry": True, "signed_out": True,
        "review_sent": review["sent"], "binding_matches_grant": True, "connection_closed": True,
    }))

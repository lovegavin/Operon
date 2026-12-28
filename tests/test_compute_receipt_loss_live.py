"""Recover a delegated docs/protocol/capsule-run.md run after its first TLS reply is lost."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import threading
import time

import httpx
import pytest

from operon.accounts import Accounts
from runtime_assets import install
from operon.capsules import interpreter
from operon.root_maintenance import tls_rotate
from operon.root_remote import RemoteAdapter
from operon.root_state import root_fingerprint
from test_compute_transfer_live import _collect, _limits, _sha, service


SOURCE = Path(__file__).resolve().parents[1]


@contextmanager
def _lose_receipt(origin, data, phase):
    """Forward to the temporary TLS peer. Interrupt the first submission or its receipt."""
    assert origin.startswith("https://127.0.0.1:")
    tls = data / "tls"
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(tls / "server.pem", tls / "server.key")
    verify = ssl.create_default_context(cafile=str(tls / "ca.pem"))
    dropped = []

    class Relay(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            assert self.path in ("/api/compute/access", "/api/compute/run")
            content = self.rfile.read(int(self.headers["Content-Length"]))
            body = json.loads(content)
            lose = not dropped and body["method"] == "submit"
            if lose and phase == "before":
                dropped.append(body["request"]["run_id"])
                return
            response = peer.post(self.path, content=content, headers={"Content-Type": "application/json"})
            if lose:
                request = body["request"]
                job = data / "incoming" / request["target"]["binding"] / "jobs" / request["run_id"]
                assert json.loads((job / "request.json").read_bytes())["request"] == request
                assert response.json() == {"ok": True, "result": dict(request, state="queued")}
                dropped.append(request["run_id"])
                if phase == "disconnect":
                    return
            self.send_response(response.status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content[:3] if lose else response.content)

    with httpx.Client(base_url=origin, verify=verify, trust_env=False, timeout=20) as peer:
        with ThreadingHTTPServer(("127.0.0.1", 0), Relay) as relay:
            relay.socket = server.wrap_socket(relay.socket, server_side=True)
            thread = threading.Thread(target=relay.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"https://127.0.0.1:{relay.server_port}", dropped
            finally:
                relay.shutdown()
                thread.join(5)


@contextmanager
def _source(base, env, tls):
    """Start a new host process and sign the originating user in through HTTPS."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"https://127.0.0.1:{port}"
    serve = [*base, "host", "serve", "--port", str(port), "--public-url", origin,
             "--tls-cert", str(tls / "server.pem"), "--tls-key", str(tls / "server.key")]
    verify = ssl.create_default_context(cafile=str(tls / "ca.pem"))
    with subprocess.Popen(serve, cwd=SOURCE, env=env) as process:
        try:
            with httpx.Client(base_url=origin, verify=verify, trust_env=False, timeout=30) as client:
                deadline = time.monotonic() + 20
                while True:
                    assert process.poll() is None and time.monotonic() < deadline
                    try:
                        login = client.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
                        break
                    except httpx.ConnectError:
                        time.sleep(.05)
                client.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]

                def execute(verb, *, error=None, **args):
                    request = {"command": "analysis." + verb, "args": args}
                    reply = client.post("/api/execute", json=request).raise_for_status().json()
                    assert reply["ok"] is (error is None)
                    if error:
                        assert reply["result"] is None and reply["error"]["code"] == error
                        return {field: reply["error"][field] for field in ("code", "message")}
                    return reply["result"]

                yield execute, process.pid
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                pytest.fail("Source service did not stop")


@pytest.mark.parametrize("phase, error", [
    ("before", "remote_unreachable"), ("disconnect", "remote_unreachable"), ("truncate", "remote_protocol_error")])
def test_recover_first_delegation_receipt_after_source_restart(
        tmp_path, service, phase, error, monkeypatch, record_property):
    peer, pin, wire = service
    install(peer.data_root)
    origin = RemoteAdapter(tmp_path, tmp_path / "data").get("lab")["verified_address"]
    peer.set_compute_grant("worker", pin, granted=True, actor="chief")
    _limits(peer, pin, runs=1, steps=3)
    incoming = peer.data_root / "incoming" / peer.compute_binding("worker", pin)
    local = Accounts(tmp_path / "data", tmp_path / "secrets")
    local.create("owner", "owner", password="Owner-Test-12345")
    local.create("alice", "agent", password="Alice-Test-12345")
    tls_rotate(local.data_root)
    base = [sys.executable, "-B", "-m", "operon.entry", "--root", str(tmp_path)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERON_")}

    def cli(*args, stdin=""):
        proc = subprocess.run([*base, "--json", *args], cwd=SOURCE, env=env, capture_output=True,
                              input=stdin.encode(), timeout=30)
        if proc.returncode:
            pytest.fail(f"{args[:2]} failed with exit code {proc.returncode}", pytrace=False)
        return json.loads(proc.stdout)

    original = interpreter._run
    executed = []
    started = threading.Event()

    def count_steps(*args):
        started.set()
        executed.append(args[1][0]["operator_id"])
        return original(*args)

    monkeypatch.setattr(interpreter, "_run", count_steps)
    with _lose_receipt(origin, peer.data_root, phase) as (address, dropped):
        cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
        cli("remote", "add", "--name", "worker", "--target", address)
        assert cli("remote", "connect", "worker")["root_id"] == pin
        cli("logout")
        cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
        signed = cli("remote", "login", "worker", "--username", "worker", "--password-stdin",
                     "--expected-root-id", pin, "--expected-service-address", address + "/", stdin="Worker-Test-12345\n")
        assert signed["analysis_submission"]
        source = root_fingerprint(tmp_path)
        assert source and source != pin
        graph = cli("analysis", "discover")["example"]["graph"]
        rev = cli("analysis", "save", "--graph-stdin", stdin=json.dumps(graph))["revision"]
        capsule = cli("analysis", "build", "--revision", rev, "--csv-stdin",
                      stdin="group,value\n杭州,19\n杭州,25\n")["capsule_id"]
        plan, = (local.data_root / "analysis").glob(f"*/capsules/{capsule}/plan.json")
        frozen = plan.read_bytes()
        dest = dict(target="worker", expected_root_id=pin, expected_account="worker")
        with _source(base, env, local.data_root / "tls") as (send, first_pid):
            reviewed = send("review", capsule=capsule, **dest)
            assert reviewed["analysis_submission"] and not reviewed["sent"]
            args = dict(dest, capsule=capsule, request_id="lost-first", confirmation=reviewed["confirmation"])
            failure = send("delegate", error=error, **args)
            assert len(dropped) == 1 and not list((plan.parent / "runs").glob("*.json"))
        if phase != "before":
            assert started.wait(20)

        # Discover the run from public commands alone, while the first source process is gone.
        review = cli("analysis", "review", "--capsule", capsule, "--target", "worker",
                     "--expected-root-id", pin, "--expected-account", "worker")
        run, = review["pending_runs"]
        assert dropped == [run] and review["analysis_submission"] is (phase == "before")
        outgoing = plan.parents[2] / "outgoing" / (run + ".json")
        request = outgoing.read_bytes()
        missing = usage_before_retry = None
        assert not list((plan.parent / "runs").glob("*.json"))
        with _source(base, env, local.data_root / "tls") as (resume, second_pid):
            assert root_fingerprint(tmp_path) == source
            after_restart = resume("review", capsule=capsule, **dest)
            assert after_restart["pending_runs"] == [run]
            if phase == "before":
                missing = resume("collect", run=run, error="not_found", **dest)
                assert "same pending run ID" in missing["message"]
                assert [op for op, _ in wire if op in ("submit", "status", "fetch")] == ["status"]
                assert not started.is_set() and not (incoming / "jobs" / run).exists()
                checked = resume("review", capsule=capsule, **dest)
                usage_before_retry = checked["quota"]["usage"]
                assert checked["pending_runs"] == [run] and not any(usage_before_retry.values())
                assert checked["confirmation"] == args["confirmation"]
                args = dict(dest, capsule=capsule, run=run, confirmation=checked["confirmation"])
                assert outgoing.read_bytes() == request and not list((plan.parent / "runs").glob("*.json"))
            before_retry = len(wire)
            retry = resume("delegate", **args)
            retry_ops = [op for op, _ in wire[before_retry:] if op in ("submit", "status", "fetch")]
            assert retry_ops == (["status", "submit"] if phase == "before" else ["status"])
            assert retry["run_id"] == run and retry["capsule_id"] == capsule
            states = ("queued",) if phase == "before" else ("started", "succeeded")
            assert retry["state"] in states
            result = _collect(resume, dest, run)
            assert result["state"] == "succeeded" and result["capsule_id"] == capsule
            final = resume("review", capsule=capsule, **dest)
            assert "pending_runs" not in final
            assert final["quota"]["usage"] == dict(stored_plan_bytes=len(frozen), accepted_runs=1,
                running=0, queued=0, reserved_steps=0, recorded_steps=3, interrupted_steps=0)
        record = cli("analysis", "result", "--capsule", capsule, "--run", run)
        assert record["steps"][0]["outputs"]["groups"] == [{"group": "杭州", "count": 2, "sum": 44, "mean": 22}]

    assert executed == [step["operator"]["operator_id"] for step in record["steps"]]
    assert len(executed) == 3 and all(step["status"] == "succeeded" for step in record["steps"])
    assert [digest for method, digest in wire if method == "submit"] == [_sha(frozen)]
    actions = [method for method, _ in wire if method in ("submit", "status", "fetch", "cancel")]
    assert actions.count("fetch") == 1 and actions[-1] == "fetch"
    assert [path.name for path in (incoming / "jobs").iterdir()] == [run]
    assert request == outgoing.read_bytes() == (incoming / "jobs" / run / "request.json").read_bytes()
    replica = incoming / "capsules" / capsule
    assert plan.read_bytes() == frozen == (replica / "plan.json").read_bytes()
    local_record, = (plan.parent / "runs").glob("*.json")
    remote_record, = (replica / "runs").glob("*.json")
    assert local_record.name == remote_record.name == run + ".json"
    assert local_record.read_bytes() == remote_record.read_bytes()
    cache_removed = not list((incoming / "cache").glob("*"))
    assert cache_removed
    record_property("receipt_loss", json.dumps(dict(
        phase=phase, error=failure["code"], source=source, peer=pin, revision=rev, capsule=capsule,
        first_collect=missing, retry_actions=retry_ops, request_sha256=_sha(request),
        usage_before_retry=usage_before_retry,
        source_processes=[first_pid, second_pid], pending_cli=review["pending_runs"],
        pending_https=after_restart["pending_runs"], pending_final=final.get("pending_runs", []),
        dropped=dropped, recovered=run, retry=retry["state"], collected=result["state"], actions=actions,
        cache_removed=cache_removed, peer_plan_sha256=_sha((replica / "plan.json").read_bytes()),
        peer_run_sha256=_sha(remote_record.read_bytes()),
        usage=final["quota"]["usage"], operators=executed, plan_sha256=_sha(frozen),
        run_sha256=_sha(local_record.read_bytes()), result_sha256=record["result_sha256"])))

"""Native Codex handoff and recovery of one docs/protocol/capsule-run.md record over TLS."""

from contextlib import ExitStack
import hashlib
import json
import socket
import time

import pytest

from operonsi.accounts import Accounts
from operonsi.analysis import _encode
from operonsi.root_state import root_fingerprint
from operonsi.serve import create_gateway
from test_analysis_http_mcp import gateway
from test_codex_https_access_live import peer
from test_codex_mcp_live import CSV, _codex, _payload, _read_groups, native_client
from test_studio_analysis_live import _serve_studio


SCOPE = ("remote.check,analysis.discover,analysis.save,analysis.build,analysis.preview,"
         "analysis.review,analysis.delegate,analysis.collect,analysis.result")


def _ask(call, verb, *, error=None, **args):
    reply = call(verb, **args)
    if any(key in json.dumps(reply) for key in ("rses1_", "credential_ref", "Worker-Test", "session_token")):
        pytest.fail("Private sign-in data in a Codex reply", pytrace=False)
    if error:
        assert reply["isError"] and json.loads(reply["content"][0]["text"])["error"]["code"] == error
        return
    return _payload(reply)


@native_client
@pytest.mark.parametrize("gateway", [(SCOPE, True)], indirect=True)
def test_codex_delegates_one_plan_and_collects_after_reconnecting(
        gateway, peer, tmp_path, tmp_path_factory, monkeypatch, record_property):
    config, _, cli, _ = gateway
    assert config["url"].startswith("https://127.0.0.1:")
    accounts = Accounts(peer / "data", peer / "secrets")
    accounts.create("chief", "owner")
    accounts.create("worker", password="Worker-Test-12345")
    app = create_gateway(peer)
    methods, plans = [], []

    @app.middleware("http")
    async def observe(request, call_next):
        assert request.method == "POST" and request.url.scheme == "https" and not request.url.query
        assert not {"authorization", "cookie"}.intersection(request.headers)
        body = await request.json()
        if request.url.path == "/api/compute/access":
            assert body.keys() == {"method", "params", "root_id"}
            assert body["params"].keys() == {
                "root.info": set(), "auth.login": {"account", "password"}, "compute.access": {"remote_session"},
                "auth.logout": {"remote_session", "expected_account", "expected_root_id", "expected_expires_at"},
            }[body["method"]]
        else:
            assert request.url.path == "/api/compute/run"
            method = body["method"]
            methods.append(method)
            fields = {"method", "request", "remote_session"}
            if method == "submit":
                fields.add("plan")
                plans.append(hashlib.sha256(_encode(body["plan"])).hexdigest())
            assert body.keys() == fields
        return await call_next(request)

    tls = peer / "data/tls"
    clients = tmp_path_factory.mktemp("clients")
    with socket.socket() as sock, ExitStack() as live:
        sock.bind(("127.0.0.1", 0))
        origin = f"https://127.0.0.1:{sock.getsockname()[1]}"
        live.enter_context(_serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"),
                                         ssl_keyfile=str(tls / "server.key")))
        cli("remote", "add", "--name", "lab", "--target", origin)
        pin = cli("remote", "connect", "lab")["root_id"]
        assert pin == root_fingerprint(peer) != root_fingerprint(tmp_path)
        binding = accounts.compute_binding("worker", pin)
        cli("logout")
        cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
        signed = cli("remote", "login", "lab", "--username", "worker", "--expected-root-id", pin,
                     "--expected-service-address", origin + "/", "--password-stdin", stdin="Worker-Test-12345\n")
        assert signed["analysis_submission"] and "quota" not in signed
        target = dict(target="lab", expected_root_id=pin, expected_account="worker")
        identity = dict(name="lab", root_id=pin, account="worker")
        monkeypatch.delenv("SSL_CERT_FILE")
        monkeypatch.setenv("CODEX_CA_CERTIFICATE", str(tmp_path / "data/tls/ca.pem"))
        with _codex(config, clients / "委托") as (tools, call):
            assert set(tools) == {name.replace(".", "__") for name in SCOPE.split(",")}
            graph = _ask(call, "discover")["example"]["graph"]
            node = next(n for n in graph["nodes"] if n["operator"]["operator_id"] == "table.group")
            node["params"] = {"group": "门店", "value": "实收"}
            rev = _ask(call, "save", graph=json.dumps(graph, ensure_ascii=False))["revision"]
            cap = _ask(call, "build", revision=rev, inputs=json.dumps({"csv": CSV}))["capsule_id"]
            plan, = (tmp_path / "data/analysis").glob(f"*/capsules/{cap}/plan.json")
            digest = hashlib.sha256(plan.read_bytes()).hexdigest()
            preview = _ask(call, "preview", capsule=cap)
            assert preview["revision"] == rev and not preview["sent"] and preview["target"] is None
            review = _ask(call, "review", capsule=cap, **target)
            assert review["target"] == identity and review["analysis_submission"] and not review["sent"]
            assert review["steps"] == 3 and "quota" not in review
            assert review["plan_bytes"] == preview["plan_bytes"] == plan.stat().st_size
            approved = dict(target, capsule=cap, request_id="transfer-1", confirmation=review["confirmation"])
            _ask(call, "delegate", **dict(approved, confirmation="0" * 64), error="confirmation_required")
            assert not methods and not (peer / "data/incoming").exists()
            receipt = _ask(call, "delegate", **approved)
            run = receipt["run_id"]
            selected = dict(target=identity, capsule_id=cap, run_id=run)
            assert receipt == dict(selected, state="queued") and plans == [digest]
            assert not (plan.parent / "runs" / (run + ".json")).exists()

        states = []
        with _codex(config, clients / "查收") as (tools, call):
            assert set(tools) == {name.replace(".", "__") for name in SCOPE.split(",")}
            resumed = _ask(call, "review", capsule=cap, **target)
            assert resumed["pending_runs"] == [run] and not resumed["analysis_submission"]
            assert not resumed["sent"] and "confirmation" not in resumed
            run, = resumed["pending_runs"]
            deadline = time.monotonic() + 30
            while True:
                received = _ask(call, "collect", run=run, **target)
                states.append(received["state"])
                if received["collected"]:
                    break
                assert received["state"] in ("queued", "started") and time.monotonic() < deadline
                time.sleep(.1)
            assert received == dict(selected, state="succeeded", collected=True)
            assert "pending_runs" not in _ask(call, "review", capsule=cap, **target)
            result = _ask(call, "result", capsule=cap, run=run)
            assert _read_groups(result) == {"capsule": cap, "run": run} and result["revision"] == rev
            retry = _ask(call, "delegate", **approved)
            assert retry == dict(selected, state="succeeded")
            assert _ask(call, "collect", run=run, **target) == received
            assert len(result["steps"]) == 3
            assert plans == [digest] and methods.count("fetch") == 2 and methods.count("submit") == 1
            assert _ask(call, "result", capsule=cap, run=run) == result
        ended = cli("remote", "logout", "lab", "--expected-root-id", pin, "--expected-account", "worker",
                    "--expected-expires-at", signed["expires_at"])
        assert ended["remote_revoked"] and ended["local_removed"]

    incoming = peer / "data/incoming" / binding
    remote = incoming / "capsules" / cap
    assert hashlib.sha256(plan.read_bytes()).hexdigest() == digest
    assert plan.read_bytes() == (remote / "plan.json").read_bytes()
    local_record, = (plan.parent / "runs").glob("*.json")
    peer_record, = (remote / "runs").glob("*.json")
    assert local_record.name == peer_record.name == run + ".json"
    assert local_record.read_bytes() == peer_record.read_bytes()
    assert not (incoming / "cache" / run).exists() and not (peer / "data/analysis").exists()
    steps = [{k: step[k] for k in ("id", "operator", "status", "source_sha256", "metadata_sha256",
                                   "outputs_sha256", "port_sha256")}
             for step in result["steps"]]
    record_property("codex_compute_transfer", json.dumps(dict(
        scope=SCOPE, root=root_fingerprint(tmp_path), peer=pin, capsule=cap, revision=rev, run=run,
        plan_sha256=digest, record_sha256=hashlib.sha256(local_record.read_bytes()).hexdigest(),
        result_sha256=result["result_sha256"], reviewed_steps=review["steps"], sent_during_review=review["sent"],
        submitted=receipt["state"], collected=states, retry=retry["state"], methods=methods,
        recovered=resumed["pending_runs"], steps=steps, revoked=ended["remote_revoked"])))

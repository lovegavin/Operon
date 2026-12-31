"""Read an existing HTTPS sign-in through the installed Codex MCP client."""

from contextlib import ExitStack, contextmanager
import hashlib
import json
import socket

import pytest

from operonsi.accounts import Accounts
from operonsi.root_maintenance import tls_rotate
from operonsi.root_state import root_fingerprint
from src.web.v0 import create_app
from test_analysis_http_mcp import gateway
from test_codex_mcp_live import _codex, _payload, native_client
from test_studio_analysis_live import _serve_studio


SCOPE = "root.targets,remote.check,analysis.review"


@pytest.fixture(autouse=True)
def peer(tmp_path_factory, monkeypatch):
    # The gateway fixture snapshots the CLI and service environments at startup.
    root = tmp_path_factory.mktemp("compute")
    tls_rotate(root / "data")
    monkeypatch.setenv("SSL_CERT_FILE", str(root / "data/tls/ca.pem"))
    return root


@contextmanager
def _readers(config, clients, ca):
    with ExitStack() as stack:
        actions = {}
        with pytest.MonkeyPatch.context() as env:
            env.delenv("SSL_CERT_FILE")
            env.setenv("CODEX_CA_CERTIFICATE", str(ca))
            for command in SCOPE.split(","):
                family, verb = command.split(".")
                tools, call = stack.enter_context(_codex(config, clients / family, family=family))
                assert set(tools) == {name.replace(".", "__") for name in SCOPE.split(",")}
                actions[verb] = call

        def query(verb, *, error=None, **args):
            reply = actions[verb](verb, **args)
            if any(value in json.dumps(reply) for value in ("rses1_", "credential_ref", "Worker-Test", "local-only")):
                pytest.fail("Private sign-in or input data in Codex reply", pytrace=False)
            if error:
                assert reply["isError"] and json.loads(reply["content"][0]["text"])["error"]["code"] == error
            else:
                return _payload(reply)

        yield query


@native_client
@pytest.mark.parametrize("gateway", [(SCOPE, True)], indirect=True)
def test_codex_reviews_only_local_capsule_during_https_grant_changes(
        gateway, peer, tmp_path, tmp_path_factory, record_property):
    config, _, cli, _ = gateway
    assert config["url"].startswith("https://127.0.0.1:")
    remote = Accounts(peer / "data", peer / "secrets")
    remote.create("chief", "owner")
    remote.create("worker", "agent", password="Worker-Test-12345")
    app = create_app(peer)
    calls = []

    @app.middleware("http")
    async def observe(request, call_next):
        assert request.method == "POST" and request.url.path == "/api/compute/access"
        assert not request.url.query and not {"authorization", "cookie"}.intersection(request.headers)
        body = await request.json()
        assert set(body) == {"method", "params", "root_id"}
        assert body["root_id"] == ("" if body["method"] == "root.info" else root_fingerprint(peer))
        calls.append((body["method"], sorted(body["params"])))
        return await call_next(request)

    states = []

    def target(state, verified, account=""):
        local, row = ask("targets")["targets"]
        assert local["local"] and local["account"] == "alice" and "analysis_history" not in local
        assert row["target"] == "lab" and row["channel"] == "https" and row["service_address"] == origin + "/"
        assert row["state"] == state and row["identity_verified"] is verified
        assert row["root_id"] == (root_fingerprint(peer) if verified else "")
        assert row["logged_in"] is bool(account) and row["account"] == account
        assert row["selectable"] is row["ok"] is row["analysis_submission"] is False
        states.append(state)
        return row

    tls = peer / "data/tls"
    clients = tmp_path_factory.mktemp("readers")
    with socket.socket() as sock, ExitStack() as live:
        sock.bind(("127.0.0.1", 0))
        origin = f"https://127.0.0.1:{sock.getsockname()[1]}"
        live.enter_context(_serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"),
                                         ssl_keyfile=str(tls / "server.key")))
        cli("remote", "add", "--name", "lab", "--channel", "https", "--target", origin)
        ask = live.enter_context(_readers(config, clients, tmp_path / "data/tls/ca.pem"))
        target("unverified", False)
        ask("check", name="lab", error="remote_unverified")
        assert calls == []
        root_id = cli("remote", "connect", "lab")["root_id"]
        assert root_id == root_fingerprint(peer) != root_fingerprint(tmp_path)
        selection = target("sign_in_required", True)
        ask("check", name="lab", error="remote_login_required")
        assert calls == [("root.info", [])]

        cli("logout")
        cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
        signed = cli("remote", "login", "lab", "--username", "worker", "--expected-root-id", root_id,
                     "--expected-service-address", selection["service_address"], "--password-stdin",
                     stdin="Worker-Test-12345\n")
        assert signed["compute_granted"] is signed["analysis_submission"] is False
        graph = cli("analysis", "discover")["example"]["graph"]
        revision = cli("analysis", "save", "--graph-stdin", stdin=json.dumps(graph))["revision"]
        capsule = cli("analysis", "build", "--revision", revision, "--csv-stdin",
                      stdin="group,value\nlocal-only,5\n")["capsule_id"]
        preview = cli("analysis", "preview", "--capsule", capsule)
        assert preview["sent"] is False and preview["revision"] == revision and preview["cost"] is None
        plan, = (tmp_path / "data/analysis").glob(f"*/capsules/{capsule}/plan.json")
        before = hashlib.sha256(plan.read_bytes()).hexdigest()
        identity = dict(name="lab", root_id=root_id, account="worker")
        args = dict(capsule=capsule, target="lab", expected_root_id=root_id, expected_account="worker")
        grants = []
        for granted in (False, True, False):
            remote.set_compute_grant("worker", root_id, granted=granted, actor="chief")
            row = target("saved", True, "worker")
            assert row["session_expires_at"] == signed["expires_at"]
            check = ask("check", name="lab")
            assert check == dict(identity, signed_in=True, compute_granted=granted, analysis_submission=False,
                                 plan_sent=False, quota=None, cost=None, next_action=None)
            review = ask("review", **args)
            assert review == dict(preview, target=identity, signed_in=True, compute_granted=granted,
                                  analysis_submission=False, quota=None)
            grants.append(review["compute_granted"])

        ended = cli("remote", "logout", "lab", "--expected-root-id", root_id, "--expected-account", "worker",
                    "--expected-expires-at", signed["expires_at"])
        assert ended == dict(identity, local_removed=True, remote_revoked=True)
        assert not target("sign_in_required", True)["accounts"]
        ask("check", name="lab", error="remote_login_required")
        ask("review", **args, error="remote_target_changed")

    probe = ("root.info", [])
    assert calls == [probe, probe, ("auth.login", ["account", "password"])] + [
        probe, ("compute.access", ["remote_session"])] * 6 + [
        probe, ("auth.logout", ["expected_account", "expected_expires_at", "expected_root_id", "remote_session"])]
    session, = remote._load_remote_sessions()["sessions"].values()
    assert session["revoked_at"] and not list((tmp_path / "secrets/remote-sessions").glob("*.json"))
    assert not (peer / "data/incoming").exists() and not list((peer / "data").rglob("plan.json"))
    local, = cli("analysis", "list")["capsules"]
    assert local["capsule_id"] == capsule and local["runs"] == []
    assert hashlib.sha256(plan.read_bytes()).hexdigest() == before
    record_property("codex_https_access", json.dumps(dict(
        scope=SCOPE, peer=root_id, calls=calls, states=states, compute_granted=grants,
        capsule=capsule, revision=revision, plan_sha256=before, sent=review["sent"], runs=local["runs"],
        analysis_submission=review["analysis_submission"], revoked=ended["remote_revoked"])))

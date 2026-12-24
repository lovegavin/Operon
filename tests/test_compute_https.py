"""HTTPS authentication of a compute root never opens a remote workspace."""

import json

from fastapi.testclient import TestClient
import pytest

from operon.accounts import Accounts
from src.web.v0 import create_app
from test_analysis_http_mcp import gateway


def test_compute_endpoint_requires_https_and_only_handles_account_checks(tmp_path):
    app = create_app(tmp_path)
    info = {"method": "root.info", "params": {}, "root_id": ""}
    path = "/api/compute/access"
    with TestClient(app) as plain:
        assert plain.post(path, json=info).status_code == 403
    with TestClient(app, base_url="https://localhost") as client:
        for invalid in ({"method": "workspace.files"}, {"method": "analysis.submit"},
                        {"method": "account.grant-compute"}, {"method": "task.progress"},
                        {"params": {"csv": "ignored"}}, {"account": "someone"}, {"params": []}):
            assert client.post(path, json={**info, **invalid}).json() == {
                "ok": False, "error": {"code": "invalid_request"}}
        for raw in ('{"method":"root.info","method":"auth.login"}', '[]', ' ' * 16385):
            assert client.post(path, content=raw, headers={"Content-Type": "application/json"}).status_code == 400


@pytest.mark.parametrize("gateway", [("@analysis", True)], indirect=True)
def test_peer_sign_in_has_separate_permissions_and_no_studio_session(gateway, tmp_path, record_property):
    _, admin, _, _ = gateway
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    admin.headers.pop("Authorization")

    def peer(method, root_id, **params):
        reply = admin.post("/api/compute/access", json={"method": method, "params": params, "root_id": root_id})
        assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
        return reply.json()

    info = peer("root.info", "")["result"]
    root_id = info["root_id"]
    credentials = {"account": "alice", "password": "Alice-Test-12345"}
    assert peer("auth.login", "different", **credentials)["error"]["code"] == "remote_target_changed"
    session = peer("auth.login", root_id, **credentials)["result"]
    assert session.keys() == {"root_id", "account", "session_token", "compute_granted", "analysis_submission", "expires_at"}
    assert session["compute_granted"] is session["analysis_submission"] is False
    assert session["account"] == "alice" and session["root_id"] == root_id
    token = session["session_token"]
    assert admin.get("/api/catalog", headers={"Authorization": "Bearer " + token}).status_code == 401
    grants = []
    for state in (False, True, False):
        accounts.set_compute_grant("alice", root_id, granted=state, actor="owner")
        access = peer("compute.access", root_id, remote_session=token)["result"]
        assert access == {"root_id": root_id, "account": "alice", "compute_granted": state, "analysis_submission": False}
        grants.append(access["compute_granted"])
    end = dict(remote_session=token, expected_root_id=root_id, expected_expires_at=session["expires_at"])
    assert peer("auth.logout", root_id, expected_account="owner", **end)["error"]["code"] == "remote_target_changed"
    assert peer("auth.logout", root_id, expected_account="alice", **end)["result"]["revoked"]
    assert peer("compute.access", root_id, remote_session=token)["error"]["code"] == "remote_session_revoked"
    record_property("https_peer", json.dumps({"root": root_id, "grants": grants, "revoked": True,
                                              "studio_session": False, "analysis_submission": False}))


@pytest.mark.parametrize("gateway", [("@analysis", True)], indirect=True)
def test_cli_https_login_then_http_review_and_logout(gateway, tmp_path, tmp_path_factory, monkeypatch, record_property):
    from test_root_cli import invoke
    from operon import root_cli
    from operon.root_state import root_fingerprint

    remote, _, _, _ = gateway
    origin = remote["url"].removesuffix("/mcp")
    source = tmp_path_factory.mktemp("local-project")
    Accounts(source / "data", source / "secrets").create("localuser", "owner", password="Local-Test-12345")

    def cli(*args, stdin=None):
        result = invoke(source, ["--json", *args], stdin)
        assert result.code == 0, result.err
        assert "rses1_" not in result.out and "Test-12345" not in result.out
        return json.loads(result.out)

    cli("login", "--user", "localuser", "--password-stdin", stdin="Local-Test-12345\n")
    saved = cli("remote", "add", "--name", "lab", "--channel", "https", "--target", origin)
    assert saved["next_action"] == "remote.connect" and not saved["selectable"]
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    untrusted = invoke(source, ["remote", "connect", "lab"])
    assert untrusted.code == 5 and "remote_unreachable" in untrusted.err
    assert cli("remote", "show", "lab") == saved
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "data" / "tls" / "ca.pem"))
    connected = cli("remote", "connect", "lab")
    pin = root_fingerprint(tmp_path)
    assert connected["root_id"] == pin and connected["identity_verified"] and not connected["logged_in"]
    assert connected["next_action"] == "remote.login" and not connected["selectable"]
    login = ["remote", "login", "lab", "--username", "alice", "--password-stdin"]
    with monkeypatch.context() as before:
        before.setattr(root_cli.RootApp, "_read_password_line", lambda *a, **kw: pytest.fail("wrong destination"))
        for root_id, target in [(pin, "https://other.invalid/"), ("root:" + "0" * 32, origin + "/")]:
            stale = invoke(source, [*login, "--expected-root-id", root_id, "--expected-service-address", target])
            assert stale.code == 4 and "remote_target_changed" in stale.err
    peer = Accounts(tmp_path / "data", tmp_path / "secrets")
    peer.set_compute_grant("alice", pin, granted=True, actor="owner")
    signed = cli(*login, stdin="Alice-Test-12345\n")
    assert signed["compute_granted"] is True and signed["analysis_submission"] is False
    assert signed["root_id"] == pin and signed["account"] == "alice"
    identity = dict(expected_root_id=pin, expected_account="alice")
    with TestClient(create_app(source)) as client:
        reply = client.post("/api/auth/login", json={"account": "localuser", "password": "Local-Test-12345"})
        client.headers["Authorization"] = "Bearer " + reply.raise_for_status().json()["token"]

        def execute(command, **args):
            reply = client.post("/api/execute", json={"command": command, "args": args})
            assert "rses1_" not in reply.text and "Test-12345" not in reply.text
            return reply.raise_for_status().json()["result"]

        row, = [r for r in execute("root.targets")["targets"] if not r["local"]]
        assert row["logged_in"] and not row["selectable"] and "compute_granted" not in row
        rev = execute("analysis.save", graph=json.dumps(execute("analysis.discover")["example"]["graph"]))["revision"]
        csv = "group,value\nlocal-only,1\n"
        cap = execute("analysis.build", revision=rev, inputs=json.dumps({"csv": csv}))["capsule_id"]
        for granted in (True, False):
            peer.set_compute_grant("alice", pin, granted=granted, actor="owner")
            review = execute("analysis.review", target="lab", capsule=cap, **identity)
            assert review["compute_granted"] is granted and review["signed_in"]
            assert review["sent"] is review["analysis_submission"] is False
            assert review["revision"] == rev and review["capsule_id"] == cap
        assert execute("analysis.list")["capsules"][0]["runs"] == []
        assert execute("remote.logout", name="lab", expected_expires_at=signed["expires_at"], **identity)["remote_revoked"]
    assert not cli("remote", "show", "lab")["logged_in"]
    assert not any(cap.encode() in p.read_bytes() for p in (tmp_path / "data").rglob("*.json"))
    assert not any(b"Alice-Test-12345" in p.read_bytes() for p in source.rglob("*.json"))
    record_property("compute_review", json.dumps({"root": pin, "capsule": cap, "revision": rev,
                                                 "grants": [True, False], "sent": False, "revoked": True}))

"""HTTPS delegation under docs/protocol/remote-connection.md."""

import json

from fastapi.testclient import TestClient
import pytest

from operonsi.accounts import Accounts
from runtime_assets import install
from operonsi.analysis import AnalysisError, Workspace
from operonsi.analysis_delegation import Inbox, Outbox
from operonsi.root_remote import RemoteAdapter
from src.web.v0 import create_app
from test_analysis_delegation import build


ACCESS = "/api/compute/access"
RUN = "/api/compute/run"


def _access(client, root, method, **params):
    response = client.post(ACCESS, json={"root_id": root, "method": method, "params": params})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    return response.json()["result"]


def _call(client, body, code=None, status=200):
    response = client.post(RUN, json=body)
    assert response.status_code == status and response.headers["cache-control"] == "no-store"
    assert body["remote_session"] not in response.text
    reply = response.json()
    if code:
        assert reply == {"ok": False, "error": {"code": code}}
    else:
        assert reply.keys() == {"ok", "result"} and reply["ok"] is True
        return reply["result"]


@pytest.fixture
def receiver(tmp_path):
    root = tmp_path / "receiver"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner")
    accounts.create("worker", password="Worker-Test-12345")
    pin = RemoteAdapter(root, accounts.data_root).local_root_id()
    binding = accounts.compute_binding("worker", pin)
    target = {"root_id": pin, "account": "worker", "binding": binding}
    out = Outbox(Workspace(tmp_path / "sender", {"username": "alice", "created_at": "test"}))
    csv = "group,value\nA,1\nA,7\n" + "".join(f"region{i % 32:02d},{i}\n" for i in range(1500))
    run = out.prepare(build(out.workspace, csv), target)
    request, plan = out.submission(run, target)
    return root, accounts, out, request, plan


@pytest.mark.parametrize("role", ["owner", "admin", "user"])
def test_each_active_account_can_submit_and_only_read_its_own_runs(receiver, role):
    root, accounts, out, request, plan = receiver
    pin = request["target"]["root_id"]
    user = "owner" if role == "owner" else "other"
    if role != "owner":
        accounts.create(user, role)
    token = accounts.issue_remote_session(user)["session_token"]
    with TestClient(create_app(root), base_url="https://localhost") as peer:
        access = _access(peer, pin, "compute.access", remote_session=token)
        assert access == dict(root_id=pin, binding=accounts.compute_binding(user, pin),
                              account=user, analysis_submission=True)
        assert not (accounts.data_root / "incoming").exists()
        _call(peer, dict(method="fetch", request=request, remote_session=token), "target_changed")
        target = {k: access[k] for k in ("root_id", "binding", "account")}
        run = out.prepare(request["capsule_id"], target)
        body = dict(method="submit", request=out.request(run, target), remote_session=token, plan=plan)
        assert _call(peer, body)["state"] == "queued"
        accounts.revoke_remote_session(token)
        _call(peer, body, "remote_session_revoked")


def test_queued_receipt_then_collect_and_revoke(receiver, record_property):
    install(receiver[1].data_root)
    root, accounts, out, request, plan = receiver
    target, run = request["target"], request["run_id"]
    pin = target["root_id"]
    with TestClient(create_app(root), base_url="https://localhost") as peer:
        session = _access(peer, pin, "auth.login", account="worker", password="Worker-Test-12345")
        token = session.pop("session_token")
        session.pop("expires_at")
        assert session == _access(peer, pin, "compute.access", remote_session=token)
        assert session == dict(target, analysis_submission=True)
        base = dict(remote_session=token, request=request)
        submit = dict(base, method="submit", plan=plan)
        _call(peer, dict(base, method="status"), "not_found")
        _call(peer, dict(submit, plan=dict(plan, runs=[])), "invalid_plan")
        assert not (accounts.data_root / "incoming").exists()
        assert _call(peer, submit) == dict(request, state="queued")
        done = _call(peer, dict(base, method="status"))
        assert done == _call(peer, submit) == dict(request, state="succeeded")
        access = _access(peer, pin, "compute.access", remote_session=token)
        assert access == session
        another = out.prepare(request["capsule_id"], target)
        assert _call(peer, dict(submit, request=out.request(another, target)))["state"] == "queued"
        reply = _call(peer, dict(base, method="fetch"))
        assert min(len(json.dumps(value)) for value in (submit, reply)) > 16384
        record = out.collect(run, target, reply)
        assert record == out.workspace.result(request["capsule_id"], run)
        assert record["steps"][0]["outputs"]["groups"][0] == {"group": "A", "count": 2, "sum": 8, "mean": 4}
        accounts.revoke_remote_session(token)
        for method in ("status", "fetch", "cancel"):
            _call(peer, dict(base, method=method), "remote_session_revoked")
        _call(peer, submit, "remote_session_revoked")
    assert not (accounts.data_root / "analysis").exists()
    assert all(token.encode() not in f.read_bytes() for f in root.rglob("*") if f.is_file())
    record_property("compute_receive", json.dumps({"capsule": request["capsule_id"], "run": run,
                    "status": done["state"], "sha256": record["result_sha256"]}))


def test_dispatch_warns_on_publication_failure_and_recovers_record(receiver, monkeypatch, caplog):
    install(receiver[1].data_root)
    from operonsi import analysis_delegation

    root, accounts, out, request, plan = receiver
    target = request["target"]
    token = accounts.issue_remote_session("worker")["session_token"]
    base = dict(remote_session=token, request=request)
    publish = analysis_delegation._publish

    def unavailable(path, value):
        if path.parent.name == "runs":
            raise OSError("Private storage details")
        publish(path, value)

    with TestClient(create_app(root), base_url="https://localhost") as peer:
        with monkeypatch.context() as broken:
            broken.setattr(analysis_delegation, "_publish", unavailable)
            assert _call(peer, dict(base, method="submit", plan=plan))["state"] == "queued"
        assert caplog.messages.count("Compute worker could not finish dispatch") == 1
        assert "Private storage details" not in caplog.text
        assert _call(peer, dict(base, method="status"))["state"] == "succeeded"
        reply = _call(peer, dict(base, method="fetch"))
        assert out.collect(request["run_id"], target, reply)["status"] == "succeeded"


def test_pending_cancellation_and_session_revocation(receiver):
    root, accounts, _, request, plan = receiver
    target = request["target"]
    token = accounts.issue_remote_session("worker")["session_token"]
    assert Inbox(accounts, target["root_id"], token).submit(request, plan)["state"] == "queued"
    base = dict(remote_session=token, request=request)
    with TestClient(create_app(root), base_url="https://localhost") as peer:
        assert _call(peer, dict(base, method="cancel")) == dict(request, state="cancelled")
        assert _call(peer, dict(base, method="submit", plan=plan))["state"] == "cancelled"
        result = _call(peer, dict(base, method="fetch"))["envelope"]["record"]
        assert result["error"]["code"] == "cancelled" and not result["steps"]
        accounts.revoke_remote_session(token)
        _call(peer, dict(base, method="fetch"), "remote_session_revoked")


def test_receive_only_tls_bounded_explicit_methods_and_valid_target(receiver):
    root, accounts, _, request, _ = receiver
    token = accounts.issue_remote_session("worker")["session_token"]
    app = create_app(root)
    status = dict(method="status", remote_session=token, request=request)
    with TestClient(app) as plain:
        _call(plain, status, "forbidden", 403)
    with TestClient(app, base_url="https://localhost") as peer:
        for bad in (dict(status, method="execute"), dict(status, method="submit"), dict(status, plan={}),
                    dict(status, actor="worker"), dict(status, method="workspace.run")):
            _call(peer, bad, "invalid_request", 400)
        changed = dict(request, target=dict(request["target"], root_id="root:" + "f" * 32))
        _call(peer, dict(status, request=changed), "target_changed")
        _call(peer, dict(status, padding="x" * 16384), "request_too_large", 413)
        _call(peer, dict(status, method="submit", plan={"padding": "x" * 4194304}), "request_too_large", 413)
        duplicate = peer.post(RUN, content='{"method":"status","method":"submit"}',
                              headers={"Content-Type": "application/json"})
        assert duplicate.status_code == 400 and duplicate.json() == {"ok": False, "error": {"code": "invalid_request"}}
    assert not (accounts.data_root / "incoming").exists()


def test_oversized_and_unavailable_records_never_return_partial_data(receiver, monkeypatch):
    install(receiver[1].data_root)
    from src.web.v0 import app

    root, accounts, _, request, plan = receiver
    target = request["target"]
    token = accounts.issue_remote_session("worker")["session_token"]
    fetch = dict(method="fetch", remote_session=token, request=request)

    def unavailable(*args):
        raise AnalysisError("local_only", "Private storage details")

    with TestClient(create_app(root), base_url="https://localhost") as peer:
        _call(peer, dict(fetch, method="submit", plan=plan))
        with monkeypatch.context() as limited:
            limited.setattr(app, "_COMPUTE_FETCH", 16384)
            _call(peer, fetch, "response_too_large")
        assert _call(peer, fetch)["envelope"]["record"]["status"] == "succeeded"
        monkeypatch.setattr(Inbox, "fetch", unavailable)
        _call(peer, fetch, "remote_internal_error")


def test_access_error_after_password_login_revokes_only_the_new_session(receiver, monkeypatch):
    root, accounts, _, request, _ = receiver
    target = request["target"]
    current = accounts.issue_remote_session("worker")["session_token"]

    def unavailable(*args):
        raise AnalysisError("state_corrupt", "Storage details")

    monkeypatch.setattr(Accounts, "remote_compute_access", unavailable)
    with TestClient(create_app(root), base_url="https://localhost") as peer:
        payload = dict(root_id=target["root_id"], method="auth.login",
                       params=dict(account="worker", password="Worker-Test-12345"))
        failure = peer.post(ACCESS, json=payload)
        assert failure.json() == {"ok": False, "error": {"code": "remote_internal_error"}}
        assert accounts.verify_remote_session(current)["sub"] == "worker"
        sessions = accounts._load_remote_sessions()["sessions"].values()
        assert len(sessions) == 2 and sum(bool(item["revoked_at"]) for item in sessions) == 1


def test_new_https_submission_while_another_run_is_queued(receiver):
    install(receiver[1].data_root)
    root, accounts, out, request, plan = receiver
    target = request["target"]
    token = accounts.issue_remote_session("worker")["session_token"]
    inbox = Inbox(accounts, target["root_id"], token)
    assert inbox.submit(request, plan)["state"] == "queued"
    another = out.prepare(request["capsule_id"], target)
    submission = dict(method="submit", remote_session=token, plan=plan, request=out.request(another, target))
    with TestClient(create_app(root), base_url="https://localhost") as peer:
        access = _access(peer, target["root_id"], "compute.access", remote_session=token)
        assert access == dict(target, analysis_submission=True)
        assert _call(peer, submission)["state"] == "queued"
        assert inbox.cancel(request)["state"] == "cancelled"
        assert inbox.status(submission["request"])["state"] == "succeeded"

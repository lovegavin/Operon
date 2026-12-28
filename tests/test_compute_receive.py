"""Opt-in HTTPS receipt of frozen plans under docs/protocol/capsule-run.md."""

import json

from fastapi.testclient import TestClient
import pytest

from operon.accounts import Accounts
from runtime_assets import install
from operon.analysis import AnalysisError, Workspace
from operon.analysis_delegation import Inbox, Outbox
from operon.root_remote import RemoteAdapter
from src.web.v0 import create_app
from test_analysis_delegation import build


ACCESS = "/api/compute/access"
RUN = "/api/compute/run"
LIMITS = dict(max_plan_bytes=4194304, max_runs=1, max_running=1, step_budget=3)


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
    accounts.set_compute_grant("worker", pin, granted=True, actor="owner")
    binding = accounts.compute_binding("worker", pin)
    target = {"root_id": pin, "account": "worker", "binding": binding}
    out = Outbox(Workspace(tmp_path / "sender", {"username": "alice", "created_at": "test"}))
    csv = "group,value\nA,1\nA,7\n" + "".join(f"region{i % 32:02d},{i}\n" for i in range(1500))
    run = out.prepare(build(out.workspace, csv), target)
    request, plan = out.submission(run, target)
    return root, accounts, out, request, plan


def _allocate(accounts, target):
    accounts.set_compute_limits("worker", target["root_id"], actor="owner", binding=target["binding"], limits=LIMITS)


def test_explicit_opt_in_and_live_allocation_required(receiver):
    root, accounts, _, request, plan = receiver
    pin = request["target"]["root_id"]
    token = accounts.issue_remote_session("worker")["session_token"]
    submit = dict(method="submit", remote_session=token, request=request, plan=plan)
    disabled = dict(root_id=pin, account="worker", compute_granted=True, analysis_submission=False)
    with TestClient(create_app(root, accept_capsules=True), base_url="https://localhost") as peer:
        assert _access(peer, pin, "compute.access", remote_session=token) == disabled
        _call(peer, submit, "quota_unavailable")
        accounts.set_compute_grant("worker", pin, granted=False, actor="owner")
        assert _access(peer, pin, "compute.access", remote_session=token) == dict(disabled, compute_granted=False)
        _call(peer, submit, "permission_denied")
    accounts.set_compute_grant("worker", pin, granted=True, actor="owner")
    _allocate(accounts, request["target"])
    with TestClient(create_app(root), base_url="https://localhost") as peer:
        assert _access(peer, pin, "compute.access", remote_session=token) == disabled
        assert peer.post(RUN, json=submit).status_code in (404, 405)
    assert not (accounts.data_root / "incoming").exists()


def test_queued_receipt_then_collect_after_exhaustion_and_revoke(receiver, record_property):
    install(receiver[1].data_root)
    root, accounts, out, request, plan = receiver
    target, run = request["target"], request["run_id"]
    pin = target["root_id"]
    _allocate(accounts, target)
    with TestClient(create_app(root, accept_capsules=True), base_url="https://localhost") as peer:
        session = _access(peer, pin, "auth.login", account="worker", password="Worker-Test-12345")
        token = session.pop("session_token")
        session.pop("expires_at")
        assert session == _access(peer, pin, "compute.access", remote_session=token)
        assert session["binding"] == target["binding"] and session["quota"]["limits"] == LIMITS
        assert session["cost"] == 0 and session["analysis_submission"] is True
        base = dict(remote_session=token, request=request)
        submit = dict(base, method="submit", plan=plan)
        _call(peer, dict(base, method="status"), "not_found")
        _call(peer, dict(submit, plan=dict(plan, runs=[])), "invalid_plan")
        assert not (accounts.data_root / "incoming").exists()
        assert _call(peer, submit) == dict(request, state="queued")
        done = _call(peer, dict(base, method="status"))
        assert done == _call(peer, submit) == dict(request, state="succeeded")
        access = _access(peer, pin, "compute.access", remote_session=token)
        assert access["analysis_submission"] is False and access["cost"] == 0
        assert access["binding"] == target["binding"]
        usage = access["quota"]["usage"]
        assert usage["accepted_runs"] == 1 and usage["recorded_steps"] == 3
        another = out.prepare(request["capsule_id"], target)
        _call(peer, dict(submit, request=out.request(another, target)), "quota_exceeded")
        reply = _call(peer, dict(base, method="fetch"))
        assert min(len(json.dumps(value)) for value in (submit, reply)) > 16384
        record = out.collect(run, target, reply)
        assert record == out.workspace.result(request["capsule_id"], run)
        assert record["steps"][0]["outputs"]["groups"][0] == {"group": "A", "count": 2, "sum": 8, "mean": 4}
        accounts.set_compute_grant("worker", pin, granted=False, actor="owner")
        for method in ("status", "fetch", "cancel"):
            _call(peer, dict(base, method=method), "permission_denied")
        _call(peer, submit, "permission_denied")
    assert not (accounts.data_root / "analysis").exists()
    assert all(token.encode() not in f.read_bytes() for f in root.rglob("*") if f.is_file())
    record_property("compute_receive", json.dumps({"capsule": request["capsule_id"], "run": run,
                    "status": done["state"], "usage": usage, "sha256": record["result_sha256"]}))


def test_dispatch_warns_on_publication_failure_and_recovers_record(receiver, monkeypatch, caplog):
    install(receiver[1].data_root)
    from operon import analysis_delegation

    root, accounts, out, request, plan = receiver
    target = request["target"]
    _allocate(accounts, target)
    token = accounts.issue_remote_session("worker")["session_token"]
    base = dict(remote_session=token, request=request)
    publish = analysis_delegation._publish

    def unavailable(path, value):
        if path.parent.name == "runs":
            raise OSError("Private storage details")
        publish(path, value)

    with TestClient(create_app(root, accept_capsules=True), base_url="https://localhost") as peer:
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
    _allocate(accounts, target)
    token = accounts.issue_remote_session("worker")["session_token"]
    assert Inbox(accounts, target["root_id"], token).submit(request, plan)["state"] == "queued"
    base = dict(remote_session=token, request=request)
    with TestClient(create_app(root, accept_capsules=True), base_url="https://localhost") as peer:
        assert _call(peer, dict(base, method="cancel")) == dict(request, state="cancelled")
        assert _call(peer, dict(base, method="submit", plan=plan))["state"] == "cancelled"
        result = _call(peer, dict(base, method="fetch"))["envelope"]["record"]
        assert result["error"]["code"] == "cancelled" and not result["steps"]
        accounts.revoke_remote_session(token)
        _call(peer, dict(base, method="fetch"), "remote_session_revoked")


def test_receive_only_tls_bounded_explicit_methods_and_valid_target(receiver):
    root, accounts, _, request, _ = receiver
    _allocate(accounts, request["target"])
    token = accounts.issue_remote_session("worker")["session_token"]
    app = create_app(root, accept_capsules=True)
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
    _allocate(accounts, target)
    token = accounts.issue_remote_session("worker")["session_token"]
    fetch = dict(method="fetch", remote_session=token, request=request)

    def unavailable(*args):
        raise AnalysisError("local_only", "Private storage details")

    with TestClient(create_app(root, accept_capsules=True), base_url="https://localhost") as peer:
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
    _allocate(accounts, target)
    current = accounts.issue_remote_session("worker")["session_token"]

    def unavailable(*args):
        raise AnalysisError("usage_unavailable", "Storage details")

    monkeypatch.setattr("operon.analysis_delegation.compute_usage", unavailable)
    with TestClient(create_app(root, accept_capsules=True), base_url="https://localhost") as peer:
        payload = dict(root_id=target["root_id"], method="auth.login",
                       params=dict(account="worker", password="Worker-Test-12345"))
        failure = peer.post(ACCESS, json=payload)
        assert failure.json() == {"ok": False, "error": {"code": "remote_internal_error"}}
        assert accounts.verify_remote_session(current)["sub"] == "worker"
        sessions = accounts._load_remote_sessions()["sessions"].values()
        assert len(sessions) == 2 and sum(bool(item["revoked_at"]) for item in sessions) == 1


def test_new_https_submission_cannot_overbook_a_reserved_worker(receiver):
    install(receiver[1].data_root)
    root, accounts, out, request, plan = receiver
    target = request["target"]
    limits = dict(LIMITS, max_runs=2, step_budget=6)
    accounts.set_compute_limits("worker", target["root_id"], actor="owner", binding=target["binding"], limits=limits)
    token = accounts.issue_remote_session("worker")["session_token"]
    inbox = Inbox(accounts, target["root_id"], token)
    assert inbox.submit(request, plan)["state"] == "queued"
    another = out.prepare(request["capsule_id"], target)
    submission = dict(method="submit", remote_session=token, plan=plan, request=out.request(another, target))
    with TestClient(create_app(root, accept_capsules=True), base_url="https://localhost") as peer:
        access = _access(peer, target["root_id"], "compute.access", remote_session=token)
        assert access["quota"]["usage"]["queued"] == 1 and not access["analysis_submission"]
        _call(peer, submission, "quota_exceeded")
        assert inbox.usage()["usage"]["accepted_runs"] == 1
        assert inbox.cancel(request)["state"] == "cancelled"
        assert _call(peer, submission)["state"] == "queued"
        assert inbox.status(submission["request"])["state"] == "succeeded"


def test_free_reception_requires_tls_even_on_loopback():
    from types import SimpleNamespace
    from operon.serve import _service_addresses

    args = SimpleNamespace(host="127.0.0.1", accept_free_capsules=True)
    with pytest.raises(ValueError, match="--accept-free-capsules requires --tls-cert and --tls-key"):
        _service_addresses(args, 8443)

"""Bound HTTPS handoff of a frozen docs/protocol/capsule.md plan."""

import json
import ssl
from types import SimpleNamespace

import pytest

from operon.accounts import Accounts
from operon.analysis import AnalysisError, Workspace
from operon.analysis_delegation import Outbox
from operon.root_remote import RemoteAdapter, RemoteError
from test_analysis_delegation import build


@pytest.fixture
def transport(tmp_path, monkeypatch):
    actor = Accounts(tmp_path / "data", tmp_path / "secrets")
    actor.create("alice", "owner")
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    target = dict(root_id="root:" + "a" * 32, account="worker", binding="b" * 64)
    limits = dict(max_runs=1, max_plan_bytes=4194304, max_running=1, step_budget=3)
    usage = dict(stored_plan_bytes=0, accepted_runs=0, running=0, queued=0,
                 reserved_steps=0, recorded_steps=0, interrupted_steps=0)
    quota = dict(limits=limits, usage=usage)
    peer = SimpleNamespace(calls=[], replies=[], callback=lambda method: None, status=200,
                           access=dict(target, compute_granted=True, analysis_submission=True, quota=quota, cost=0))
    token = "rses1_" + "c" * 64
    out = Outbox(Workspace(tmp_path / "data", actor.list()[0]))
    peer.out = out
    run = out.prepare(build(out.workspace), target, request_id="pending")
    request, plan = out.submission(run, target)

    class Connection:
        def __init__(self, host, port, *, timeout, context):
            assert host == "127.0.0.1" and port == 8443 and 0 < timeout <= 15
            assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED

        def request(self, method, path, *, body, headers):
            assert method == "POST" and headers["Content-Type"] == "application/json"
            obj = json.loads(body)
            self.action = action = obj["method"]
            peer.calls.append(action)
            self.status = 200
            if path == "/api/compute/access":
                assert obj.keys() == {"method", "root_id", "params"}
                assert obj["root_id"] == ("" if action == "root.info" else target["root_id"])
                if action == "root.info":
                    self.result = dict(root_id=target["root_id"], version="1.0.0")
                elif action == "auth.login":
                    self.result = dict(peer.access, session_token=token, expires_at="2099-01-01T00:00:00Z")
                else:
                    assert action == "compute.access" and obj["params"] == {"remote_session": token}
                    self.result = peer.access
            else:
                assert path == "/api/compute/run" and action in ("submit", "status", "fetch", "cancel")
                self.status = peer.status
                expected = dict(method=action, remote_session=token, request=request)
                if action == "submit":
                    expected["plan"] = plan
                assert obj == expected
                assert peer.replies, peer.calls[-3:]
                self.result = peer.replies.pop(0)

        def getresponse(self):
            return self

        def read(self, limit):
            assert limit == (32 * 1024 * 1024 if self.action == "fetch" else 16384) + 1
            peer.callback(self.action)
            if isinstance(self.result, bytes):
                return self.result[:limit]
            return json.dumps({"ok": True, "result": self.result}).encode()[:limit]

        def close(self):
            pass

    monkeypatch.setattr("operon.root_remote.http.client.HTTPSConnection", Connection)
    adapter.add("lab", "https", target="https://127.0.0.1:8443")
    adapter.connect("lab")
    peer.login = adapter.login("lab", "disposable", "worker")
    peer.calls.clear()
    return adapter, peer, request, plan


def refused(code, func, *args):
    with pytest.raises(RemoteError) as raised:
        func(*args)
    assert raised.value.code == code
    for private in ("rses1_", "private", "disposable"):
        assert private not in str(raised.value.to_dict()) + str(raised.value.details)


def test_compute_rechecks_the_actual_allocation_and_only_sends_the_selected_plan(transport, record_property):
    adapter, peer, request, plan = transport
    assert peer.login["analysis_submission"] and peer.login["quota"] == peer.access["quota"]
    assert peer.login["cost"] == 0 and "binding" not in peer.login and "session_token" not in peer.login
    saved = adapter.profile_path("lab").read_text(encoding="utf-8")
    assert not any(k in saved for k in ("quota", "cost", "binding", "analysis_submission", "compute_granted"))
    assert adapter.check("lab")["binding"] == request["target"]["binding"]
    queued = dict(request, state="queued")
    peer.replies.append(queued)
    assert adapter.compute("lab", "submit", request, plan) == queued
    assert peer.calls == ["root.info", "compute.access", "root.info", "compute.access", "submit"]
    peer.access["quota"]["usage"].update(queued=1, accepted_runs=1, reserved_steps=3)
    peer.access["analysis_submission"] = False
    peer.replies.append(queued)
    assert adapter.compute("lab", "submit", request, plan) == queued
    assert peer.calls[-3:] == ["root.info", "compute.access", "status"]
    peer.access["quota"]["usage"].update(queued=0, running=1)
    for state in ("queued", "started", "succeeded", "failed", "cancel_requested", "cancelled"):
        peer.replies.append(dict(request, state=state))
        assert adapter.compute("lab", "submit", request, plan)["state"] == state
        assert peer.calls[-3:] == ["root.info", "compute.access", "status"]
    for method in ("status", "cancel", "fetch"):
        result = (dict(request=request, envelope={"large": "x" * 18000}) if method == "fetch"
                  else dict(request, state="cancelled"))
        peer.replies.append(result)
        assert adapter.compute("lab", method, request) == result
        assert peer.calls[-3:] == ["root.info", "compute.access", method]
    record_property("transport_calls", json.dumps(peer.calls))


@pytest.mark.parametrize("by_run", [True, False], ids=["run", "request_id"])
@pytest.mark.parametrize("state, capacity", [
    (state, available) for state in ("queued", "started", "succeeded", "not_found", "unknown")
    for available in (True, False)
] + [("changed", True)])
def test_pending_delegation_checks_status_before_resending(transport, by_run, capacity, state, record_property):
    adapter, peer, request, _ = transport
    run = request["run_id"]
    destination = dict(capsule=request["capsule_id"], target="lab", expected_account="worker",
                       expected_root_id=request["target"]["root_id"])
    quota = peer.access["quota"]
    if capacity:
        quota["limits"].update(max_runs=2, max_running=2, step_budget=6)
    review = peer.out.transfer(adapter, "review", **destination)
    assert review["pending_runs"] == [run]
    identity = dict(run=run) if by_run else dict(request_id="pending")

    def retry():
        return peer.out.transfer(adapter, "delegate", **destination, **identity, confirmation=review["confirmation"])

    peer.access["analysis_submission"] = capacity
    waiting = state in ("queued", "started")
    quota["usage"].update(accepted_runs=1, queued=int(state == "queued"), running=int(state == "started"),
                          reserved_steps=3 if waiting else 0, recorded_steps=0 if waiting else 3)
    if state == "unknown":
        peer.replies.append(b'{"ok":')
        refused("remote_protocol_error", retry)
    elif state in ("not_found", "changed"):
        peer.replies.append(b'{"ok":false,"error":{"code":"not_found"}}')
        if state == "changed":
            def reallocate(method):
                if method == "status":
                    quota["limits"]["step_budget"] += 1

            peer.callback = reallocate
            refused("confirmation_required", retry)
        elif capacity:
            peer.replies.append(dict(request, state="queued"))
            assert retry()["run_id"] == run
        else:
            with pytest.raises(AnalysisError) as error:
                retry()
            assert error.value.code == "quota_exceeded"
    else:
        peer.replies.append(dict(request, state=state))
        receipt = retry()
        assert receipt["run_id"] == run and receipt["state"] == state
    actions = [op for op in peer.calls if op in ("status", "submit")]
    record_property("pending_retry", json.dumps(actions))
    assert actions == (["status", "submit"] if state == "not_found" and capacity else ["status"])


def test_compute_exhausted_or_insufficient_allocation_never_sends_a_new_plan(transport):
    adapter, peer, request, plan = transport
    for overrides, allowed in (({"max_runs": 0}, False), ({"step_budget": 2}, True), ({"max_plan_bytes": 1}, True)):
        peer.access["quota"]["limits"].update(max_runs=1, max_plan_bytes=4194304, step_budget=3)
        peer.access["quota"]["limits"].update(overrides)
        peer.access["analysis_submission"] = allowed
        peer.replies.append(b'{"ok":false,"error":{"code":"not_found"}}')
        refused("quota_exceeded", adapter.compute, "lab", "submit", request, plan)
        assert peer.calls[-3:] == ["root.info", "compute.access", "status"]
    assert "submit" not in peer.calls


def test_compute_rejects_unconfirmed_bindings_and_unexpected_grants(transport):
    adapter, peer, request, plan = transport
    original = peer.access
    quota = original["quota"]
    for invalid in (dict(binding="A" * 64), dict(cost=False), dict(cost=0.0), dict(cost=1),
                    dict(analysis_submission=1), dict(analysis_submission=False), dict(compute_granted=False),
                    dict(quota=None), dict(quota=dict(quota, extra=1)), dict(extra="private"),
                    dict(quota=dict(quota, limits=dict(quota["limits"], step_budget=True))),
                    dict(quota=dict(quota, usage=dict(quota["usage"], interrupted_steps=-1)))):
        peer.access = dict(original, **invalid)
        refused("remote_protocol_error", adapter.check, "lab")
        refused("remote_protocol_error", adapter.login, "lab", "disposable", "worker")
    for key in ("binding", "quota", "cost"):
        peer.access = {k: v for k, v in original.items() if k != key}
        refused("remote_protocol_error", adapter.check, "lab")
    peer.access = dict(original, binding="d" * 64)
    refused("remote_target_changed", adapter.compute, "lab", "submit", request, plan)
    peer.access = dict(root_id=original["root_id"], account="worker", analysis_submission=False)
    for granted in (False, True):
        peer.access["compute_granted"] = granted
        refused("permission_denied", adapter.compute, "lab", "submit", request, plan)
    assert "submit" not in peer.calls


@pytest.mark.parametrize("when", ["compute.access", "status"])
def test_compute_rechecks_local_signin_before_and_after_transmission(transport, when):
    adapter, peer, request, _ = transport

    def sign_out(method):
        if method == when:
            adapter.logout("lab", expected_root_id=peer.login["root_id"], expected_account="worker",
                           expected_expires_at=peer.login["expires_at"], local_only=True)

    peer.callback = sign_out
    peer.replies.append(dict(request, state="queued"))
    with pytest.raises(RemoteError) as refused:
        adapter.compute("lab", "status", request)
    assert refused.value.code in {"remote_login_required", "remote_target_changed"}
    assert ("status" in peer.calls) == (when == "status")
    assert not adapter.get("lab")["accounts"]


def test_compute_limits_methods_and_fields_before_contacting_the_service(transport):
    adapter, peer, request, plan = transport
    for method in ("submit", "status", "fetch", "cancel", "compute.submit", "analysis.submit"):
        for call in (adapter.execute, adapter.execute_named):
            refused("remote_method_forbidden", call, "lab", method)
    refused("remote_method_forbidden", adapter.compute, "lab", "execute", request)
    refused("invalid_request", adapter.compute, "lab", "status", request, plan)
    refused("invalid_plan", adapter.compute, "lab", "submit", request, dict(plan, extra="private"))
    refused("request_too_large", adapter.compute, "lab", "submit", request, dict(plan, files={"a": "x" * 4194304}))
    for bad in (dict(request, token="private"), dict(request, run_id="wrong"), dict(request, capsule_id="wrong"),
                dict(request, target=dict(request["target"], extra=1))):
        refused("invalid_request", adapter.compute, "lab", "status", bad)
    for change in (dict(account="other"), dict(root_id="root:" + "1" * 32)):
        changed = dict(request, target=dict(request["target"], **change))
        refused("remote_target_changed", adapter.compute, "lab", "status", changed)
    assert not peer.calls


def test_compute_checks_receipts_redacts_errors_and_does_not_follow_redirects(transport):
    adapter, peer, request, _ = transport
    ok = dict(request, state="succeeded")
    for invalid in (dict(ok, state="private"), dict(ok, extra="private"), dict(ok, target={}),
                    dict(ok, capsule_id="wrong"), dict(ok, run_id="wrong"), request, b"x" * 16385,
                    b'{"ok":true,"ok":false}', b'{"ok":false,"error":{"code":"private"}}',
                    b'{"ok":false,"error":{"code":"not_found","message":"private"}}'):
        peer.replies.append(invalid)
        refused("remote_protocol_error", adapter.compute, "lab", "status", request)
    for code in ("request_conflict", "quota_exceeded", "remote_session_revoked", "response_too_large"):
        peer.replies.append(json.dumps({"ok": False, "error": {"code": code}}).encode())
        refused(code, adapter.compute, "lab", "status", request)
    peer.replies.append(dict(request=dict(request, target={}), envelope={}))
    refused("remote_protocol_error", adapter.compute, "lab", "fetch", request)
    peer.status = 307
    peer.replies.append(ok)
    refused("remote_protocol_error", adapter.compute, "lab", "status", request)
    assert peer.calls[-3:] == ["root.info", "compute.access", "status"]


def test_status_requires_complete_placement_after_dispatch(transport):
    adapter, peer, request, _ = transport
    selected = dict(request, state="started", compute_node="worker-02", compute_node_selection="auto",
                    compute_node_score=0.85)
    for status in (selected, dict(selected, state="succeeded"), dict(selected, state="failed")):
        peer.replies.append(status)
        assert adapter.compute("lab", "status", request) == status
    for status in (dict(selected, state="queued"), dict(selected, compute_node_score=False),
                   dict(selected, compute_node="../other"), dict(request, state="started", compute_node="worker-02")):
        peer.replies.append(status)
        refused("remote_protocol_error", adapter.compute, "lab", "status", request)


def test_final_check_refuses_a_changed_allocation_before_sending(transport):
    adapter, peer, request, plan = transport
    limits = dict(peer.access["quota"]["limits"])
    peer.access["quota"]["limits"]["max_runs"] += 1
    with pytest.raises(RemoteError) as error:
        adapter.compute("lab", "submit", request, plan, expected_limits=limits)
    assert error.value.code == "confirmation_required"
    assert peer.calls == ["root.info", "compute.access"]


def _collect(adapter, peer, request, **changes):
    dest = dict(target="lab", expected_root_id=request["target"]["root_id"], expected_account="worker",
                run=request["run_id"])
    return peer.out.transfer(adapter, "collect", **(dest | changes))


def test_collect_checks_each_status_once_even_at_capacity(transport, record_property):
    adapter, peer, request, plan = transport
    target = dict(name="lab", root_id=request["target"]["root_id"], account="worker")
    chart = json.loads(plan["files"]["graph.json"])["nodes"][1]["operator"]
    assert chart == dict(library_id="tables", library_version="1.0.2", operator_id="chart.bar")
    active = dict(completed=1, current=2, operator=chart, total=3, reused=0)
    between = dict(active, current=None, operator=None)
    path = peer.out.directory / (request["run_id"] + ".progress")
    for state, progress in [("queued", None), ("started", between), ("started", active),
                            ("started", active), ("cancel_requested", active)]:
        if state != "queued":
            peer.access["quota"]["usage"].update(accepted_runs=1, running=1, reserved_steps=3)
            peer.access["analysis_submission"] = False
        status = dict(request, state=state)
        if progress:
            status["progress"] = progress
        peer.replies.append(status)
        assert _collect(adapter, peer, request) == dict(status, target=target, collected=False)
        if progress:
            saved = json.loads(path.read_bytes())
            assert saved["progress"] == progress and saved["state"] == state
        else:
            assert not path.exists()
    record_property("collect_calls", json.dumps(peer.calls))
    assert peer.calls == ["root.info", "compute.access", "status"] * 5


def test_collect_checks_fetch_separately(transport, record_property):
    from hashlib import sha256

    adapter, peer, request, plan = transport
    capsule, run = request["capsule_id"], request["run_id"]
    record = dict(capsule_id=capsule, run_id=run, revision=plan["manifest"]["graph.json"],
                  status="failed", steps=[], error=dict(code="cancelled", message="Cancelled before execution"))
    raw = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    envelope = dict(record=record, sha256=sha256(raw).hexdigest())
    peer.replies.extend([dict(request, state="cancelled"), dict(request=request, envelope=envelope)])
    receipt = _collect(adapter, peer, request)
    assert receipt["state"] == "cancelled" and receipt["collected"] is True and receipt["run_id"] == run
    result = peer.out.workspace.capsules / capsule / "runs" / (run + ".json")
    assert json.loads(result.read_bytes()) == envelope
    record_property("collect_calls", json.dumps(peer.calls))
    assert peer.calls == ["root.info", "compute.access", "status", "root.info", "compute.access", "fetch"]


@pytest.mark.parametrize("case,kind,code", [
    ("unknown", AnalysisError, "not_found"), ("root", AnalysisError, "target_changed"),
    ("account", AnalysisError, "target_changed"), ("revoked", AnalysisError, "permission_denied"),
    ("unallocated", AnalysisError, "permission_denied"), ("binding", AnalysisError, "target_changed"),
    ("cost", RemoteError, "remote_protocol_error"), ("after_status", RemoteError, "permission_denied"),
])
def test_collect_stops_at_failed_check(transport, record_property, case, kind, code):
    adapter, peer, request, _ = transport
    local = {"unknown": dict(run="run_" + "0" * 32), "root": dict(expected_root_id="root:" + "1" * 32),
             "account": dict(expected_account="other")}
    revoked = dict(root_id=request["target"]["root_id"], account="worker",
                   analysis_submission=False, compute_granted=False)
    if case in ("revoked", "unallocated"):
        peer.access = dict(revoked, compute_granted=case == "unallocated")
    elif case == "binding":
        peer.access["binding"] = "d" * 64
    elif case == "cost":
        peer.access["cost"] = 1
    elif case == "after_status":
        def revoke(method):
            if method == "status":
                peer.access = revoked

        peer.callback = revoke
        peer.replies.append(dict(request, state="cancelled"))
    with pytest.raises(kind) as error:
        _collect(adapter, peer, request, **local.get(case, {}))
    assert error.value.code == code
    calls = [] if case in local else ["root.info", "compute.access"]
    if case == "after_status":
        calls.extend(["status", "root.info", "compute.access"])
    record_property("collect_calls", json.dumps(peer.calls))
    assert peer.calls == calls


def test_collect_preserves_expired_login_guidance(transport, monkeypatch):
    from operon.root_remote import EXIT_AUTH

    adapter, peer, request, _ = transport
    monkeypatch.setattr("operon.root_remote._session_current", lambda expires: False)
    with pytest.raises(RemoteError) as error:
        _collect(adapter, peer, request)
    assert error.value.code == "remote_session_expired" and error.value.exit_code == EXIT_AUTH
    assert error.value.details == {"next_action": "remote.login"}
    assert not peer.calls


@pytest.mark.parametrize("code", ["permission_denied", "remote_target_changed"])
def test_collect_keeps_service_rejections_distinct(transport, code):
    adapter, peer, request, _ = transport
    peer.replies.append(json.dumps({"ok": False, "error": {"code": code}}).encode())
    refused(code, _collect, adapter, peer, request)
    assert peer.calls == ["root.info", "compute.access", "status"]

"""An originating account hands off only docs/protocol/capsule.md plan bytes over TLS."""

import hashlib
import json
import socket
import time

import pytest

from operon import mcp_server
from operon.accounts import Accounts
from operon.analysis import Workspace
from operon.root_maintenance import tls_rotate
from operon.root_remote import RemoteAdapter
from operon.root_state import root_fingerprint
from operon.serve import create_gateway
from test_analysis_named_outputs import INPUTS, _check_branches, _graph, _json, _supply, _verify
from runtime_assets import install
from test_analysis_surfaces import analysts
from test_studio_analysis_live import _serve_studio


def _collect(read, destination, run):
    deadline = time.monotonic() + 30
    while True:
        status = read("collect", **destination, run=run)
        assert status["run_id"] == run
        if status["collected"]:
            return status
        assert status["state"] in ("queued", "started", "cancel_requested")
        assert time.monotonic() < deadline
        time.sleep(.1)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def service(tmp_path, tmp_path_factory, monkeypatch):
    peer = tmp_path_factory.mktemp("compute")
    accounts = Accounts(peer / "data", peer / "secrets")
    accounts.create("chief", "owner")
    accounts.create("worker", "agent", password="Worker-Test-12345")
    tls_rotate(peer / "data")
    tls = peer / "data/tls"
    monkeypatch.setenv("SSL_CERT_FILE", str(tls / "ca.pem"))
    app = create_gateway(peer, accept_capsules=True)
    sender = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner")
    wire = []

    @app.middleware("http")
    async def observe(request, call_next):
        assert request.method == "POST" and request.url.scheme == "https"
        assert not request.url.query and not {"authorization", "cookie"}.intersection(request.headers)
        body = await request.json()
        method = body["method"]
        if request.url.path == "/api/compute/access":
            assert body.keys() == {"method", "params", "root_id"}
            assert "cap_" not in _json(body)
        else:
            assert request.url.path == "/api/compute/run"
            assert body.keys() == {"method", "remote_session", "request"} | ({"plan"} if method == "submit" else set())
            assert body["request"].keys() == {"target", "capsule_id", "run_id"}
        wire.append((method, _sha(_json(body["plan"]).encode()) if "plan" in body else None))
        return await call_next(request)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        with _serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"), ssl_keyfile=str(tls / "server.key")):
            sender.add("lab", "https", target=f"https://127.0.0.1:{sock.getsockname()[1]}")
            pin = sender.connect("lab")["root_id"]
            assert pin == root_fingerprint(peer) != root_fingerprint(tmp_path)
            yield accounts, pin, wire


def _limits(accounts, pin, *, runs=2, steps=7):
    limits = dict(max_plan_bytes=4194304, max_runs=runs, max_running=1, step_budget=steps)
    accounts.set_compute_limits("worker", pin, actor="chief",
                                binding=accounts.compute_binding("worker", pin), limits=limits)


def test_review_missing_asset_then_six_steps_and_exact_receipts(analysts, service, tmp_path, record_property):
    alice, bob = analysts
    remote, pin, wire = service
    dest = dict(target="lab", expected_root_id=pin, expected_account="worker")
    revision = alice.mcp("save", graph=_json(_graph()))["revision"]
    capsule = alice.cli("build", revision=revision, inputs=_json(INPUTS))["capsule_id"]
    runtime, required = alice.http("assets", capsule=capsule)["files"]
    assert runtime["id"] == "cpython_3_12_16_x86_64" and not runtime["verified"]
    plan, = (tmp_path / "data/analysis").glob(f"*/capsules/{capsule}/plan.json")
    original = plan.read_bytes()
    files = json.loads(original)["files"]
    assert len(files) == 20 and sum(p.endswith("/validation.json") for p in files) == 4 and all(value in files.values() for value in INPUTS.values())
    assert sum(path.endswith("/operator.md") for path in files) == 4
    assert [item["id"] for item in json.loads(files["asset-plan.json"])["entries"]] == [runtime["id"], required["id"]]
    other = tmp_path / "data/workspaces/alice/keep-local.csv"
    other.parent.mkdir(exist_ok=True, parents=True)
    other.write_text("private-sibling-file", encoding="utf-8")
    preview = dict(capsule=capsule, **dest)
    connections = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    alice.http("review", **preview, error="remote_target_changed")
    signed = connections.login("lab", "Worker-Test-12345", "worker")
    assert signed["compute_granted"] is signed["analysis_submission"] is False
    assert "confirmation" not in alice.cli("review", **preview)
    remote.set_compute_grant("worker", pin, granted=True, actor="chief")
    access = alice.mcp("review", **preview)
    assert access["compute_granted"] and not access["analysis_submission"] and access["cost"] is None
    _limits(remote, pin, steps=5)
    short = alice.http("review", **preview)
    assert not short["analysis_submission"] and "confirmation" not in short
    _limits(remote, pin, steps=7)
    prior = alice.cli("review", **preview)
    assert prior["analysis_submission"] and not prior["sent"] and prior["cost"] == 0
    _limits(remote, pin, steps=6)
    alice.http("delegate", **preview, confirmation=prior["confirmation"], request_id="one", error="confirmation_required")
    current = alice.mcp("review", **preview)
    assert current["steps"] == 6 and current["confirmation"] != prior["confirmation"]
    assert current["analysis_submission"] and "binding" not in _json(current)
    assert all(method in ("root.info", "auth.login", "compute.access") for method, _ in wire)
    assert not (remote.data_root / "incoming").exists()
    send = dict(**preview, confirmation=current["confirmation"])
    unknown = "run_" + "9" * 32
    alice.cli("delegate", **send, error="invalid_argument")
    alice.http("delegate", **send, run=unknown, request_id="one", error="invalid_argument")
    alice.mcp("delegate", **send, run=unknown, error="not_found")
    assert not any(method == "submit" for method, _ in wire)
    failed = alice.http("delegate", **send, request_id="one")
    assert failed["state"] == "queued"
    first = failed["run_id"]
    assert alice.cli("review", **preview)["pending_runs"] == [first]
    bob.http("collect", **dest, run=first, error="not_found")
    done = _collect(alice.mcp, dest, first)
    assert done["state"] == "failed" and done["capsule_id"] == capsule
    alice.cli("result", capsule=capsule, run=first, error="environment_failed")
    assert "pending_runs" not in alice.http("review", **preview)
    alice.cli("delegate", **send, run=first, error="not_found")
    local = plan.parent / "runs"
    failure = json.loads((local / (first + ".json")).read_bytes())["record"]
    assert failure["steps"] == [] and failure["error"]["code"] == "environment_failed"
    assert "result" not in failure
    incoming = remote.data_root / "incoming" / remote.compute_binding("worker", pin)
    assert not list((incoming / "cache").glob("*"))
    owner = remote.list(only="chief")[0]
    Workspace(remote.data_root, owner).link(_supply(remote.data_root.parent, "chief", required))
    assert not any(item["verified"] for item in alice.http("assets", capsule=capsule)["files"])
    second = alice.cli("delegate", **send, request_id="two")["run_id"]
    assert second != first
    busy = alice.http("review", **preview)
    assert busy["pending_runs"] == [second] and not busy["analysis_submission"]
    assert _collect(alice.http, dest, second)["state"] == "succeeded"
    assert alice.mcp("delegate", **send, request_id="two")["run_id"] == second
    alice.cli("delegate", **send, request_id="three", error="quota_exceeded")
    assert alice.cli("cancel-remote", **dest, run=second)["state"] == "succeeded"
    ids = dict(capsule=capsule, run=second)
    record = alice.cli("result", **ids)
    _check_branches(record)
    _verify(record, alice.mcp("export", **ids, format="json"))
    usage = alice.cli("review", **preview)["quota"]["usage"]
    assert usage == dict(accepted_runs=2, running=0, queued=0, recorded_steps=6, interrupted_steps=0,
                         reserved_steps=0, stored_plan_bytes=len(original))
    remote.set_compute_grant("worker", pin, granted=False, actor="chief")
    alice.http("collect", **dest, run=second, error="permission_denied")
    assert not alice.cli("review", **preview)["analysis_submission"]
    assert alice.http("result", **ids) == record
    assert [digest for method, digest in wire if method == "submit"] == [_sha(original)] * 2
    replica = incoming / "capsules" / capsule
    assert (replica / "plan.json").read_bytes() == original == plan.read_bytes()
    assert not list((incoming / "cache").glob("*"))
    assert not list((remote.data_root / "analysis").glob("*/capsules/*"))
    assert not list(remote.data_root.rglob(other.name))
    results = {}
    for run in (first, second):
        data = (local / (run + ".json")).read_bytes()
        assert data == (replica / "runs" / (run + ".json")).read_bytes()
        results[run] = _sha(data)
    record_property("https_transfer", _json(dict(
        root=pin, revision=revision, capsule=capsule, plan_sha256=_sha(original), run_sha256=results,
        usage=usage, steps=[s["id"] for s in record["steps"]], missing_asset_steps=len(failure["steps"]),
        outputs=sorted(record["result"]), result_sha256=record["result_sha256"],
        submitted=[digest for method, digest in wire if method == "submit"], revoked=True)))


@pytest.mark.parametrize("scope", ["analysis.*", "@analysis", "remote.check", "analysis.*,remote.check",
                                   "analysis.delegate,analysis.collect,analysis.cancel-remote"])
def test_original_scopes_do_not_acquire_transfer_privileges(scope):
    for command in ("analysis.delegate", "analysis.collect", "analysis.cancel-remote"):
        assert not mcp_server._scope_allows(scope, command)
        assert mcp_server._scope_allows(f"remote.check,{command}", command)


@pytest.mark.parametrize("action", ["cancel", "local_logout", "remote_logout", "revoke"])
def test_cancel_between_steps_over_https(analysts, service, tmp_path, monkeypatch, record_property, action, caplog):
    from threading import Event
    from operon.analysis import interpreter
    from src.web.v0 import app

    alice, _ = analysts
    remote, pin, wire = service
    remote.set_compute_grant("worker", pin, granted=True, actor="chief")
    _limits(remote, pin, runs=1, steps=3)
    install(remote.data_root)
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    signed = adapter.login("lab", "Worker-Test-12345", "worker")
    assert signed["analysis_submission"]
    dest = dict(target="lab", expected_root_id=pin, expected_account="worker")
    example = alice.cli("discover")["example"]
    rev = alice.http("save", graph=_json(example["graph"]))["revision"]
    cap = alice.cli("build", revision=rev, inputs=_json(example["inputs"]))["capsule_id"]
    review = alice.http("review", capsule=cap, **dest)
    reached, resume, finished = Event(), Event(), Event()
    original, calls = interpreter._run, []
    dispatch = app._execute_received

    def observe_dispatch(*args):
        try:
            return dispatch(*args)
        finally:
            finished.set()

    monkeypatch.setattr(app, "_execute_received", observe_dispatch)

    def after_first_step(*args):
        result = original(*args)
        calls.append(args[1][0]["operator_id"])
        if len(calls) == 1:
            reached.set()
            assert resume.wait(30)
        return result

    incoming = remote.data_root / "incoming" / remote.compute_binding("worker", pin)
    monkeypatch.setattr(interpreter, "_run", after_first_step)
    try:
        job = alice.mcp("delegate", **dest, capsule=cap, confirmation=review["confirmation"], request_id="cancel")
        run = job["run_id"]
        assert reached.wait(30)
        if action == "cancel":
            assert alice.http("cancel-remote", **dest, run=run)["state"] == "cancel_requested"
        elif action == "local_logout":
            response = alice.client.post("/api/auth/logout", headers={"Authorization": "Bearer " + alice.token})
            assert response.json() == {"ok": True}
        elif action == "remote_logout":
            assert adapter.logout("lab", expected_root_id=pin, expected_account="worker",
                                  expected_expires_at=signed["expires_at"])["remote_revoked"]
        else:
            remote.set_compute_grant("worker", pin, granted=False, actor="chief")
    finally:
        resume.set()
    # Restore access only after publication so the old session is tested during execution.
    published = incoming / "capsules" / cap / "runs" / (run + ".json")
    assert finished.wait(30) and published.exists()
    if action == "local_logout":
        response = alice.client.post("/api/auth/login", json={"account": "alice", "password": "alice-Test-12345"})
        alice.token = response.raise_for_status().json()["token"]
    elif action == "remote_logout":
        alice.cli("collect", **dest, run=run, error="remote_target_changed")
        adapter.login("lab", "Worker-Test-12345", "worker")
    elif action == "revoke":
        alice.cli("collect", **dest, run=run, error="permission_denied")
        remote.set_compute_grant("worker", pin, granted=True, actor="chief")
        _limits(remote, pin, runs=1, steps=3)
    waiting = alice.mcp("review", **dest, capsule=cap)
    assert waiting["pending_runs"] == [run] and not waiting["analysis_submission"]
    state = _collect(alice.cli, dest, run)["state"]
    source, = (tmp_path / "data/analysis").glob(f"*/capsules/{cap}/runs/{run}.json")
    assert not list((incoming / "cache").glob("*"))
    assert source.read_bytes() == published.read_bytes()
    record = json.loads(source.read_bytes())["record"]
    if action == "local_logout":
        assert state == record["status"] == "succeeded" and len(calls) == 3
        assert alice.http("result", capsule=cap, run=run) == record
    else:
        assert state == record["error"]["code"] == "cancelled" and len(calls) == 1
        assert record["status"] == "failed" and "result" not in record
        alice.mcp("export", capsule=cap, run=run, error="cancelled")
    usage = adapter.check("lab")["quota"]["usage"]
    assert usage["recorded_steps"] == len(record["steps"]) == len(calls)
    assert usage["accepted_runs"] == 1 and not usage["reserved_steps"] and not usage["running"]
    methods = [m for m, _ in wire]
    assert methods.count("submit") == methods.count("fetch") == 1
    record_property("https_cancel", _json(dict(capsule=cap, run=run, sha256=_sha(source.read_bytes()),
                                               methods=methods, usage=usage, action=action, steps=calls, state=state)))
    assert "Compute worker could not finish dispatch" not in caplog.messages


def test_signed_in_account_still_needs_a_capsule_review(analysts, service, tmp_path, record_property):
    from test_root_cli import invoke

    alice, _ = analysts
    remote, pin, wire = service
    example = alice.cli("discover")["example"]
    rev = alice.cli("save", graph=_json(example["graph"]))["revision"]
    cap = alice.cli("build", revision=rev, inputs=_json(example["inputs"]))["capsule_id"]
    size = alice.cli("preview", capsule=cap)["plan_bytes"]
    remote.set_compute_grant("worker", pin, granted=True, actor="chief")
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    signed = adapter.login("lab", "Worker-Test-12345", "worker")
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    keys = [accounts.issue_mcp_key("alice", scope=s)["key"] for s in ("remote.check", "remote.check,analysis.review")]

    def cli(*args):
        response = invoke(tmp_path, ["--token", alice.token, *args])
        assert response.code == 0, response.err
        return response.out

    mark = len(wire)
    target = cli("root", "targets")
    assert len(wire) == mark
    dest = dict(target="lab", expected_root_id=pin, expected_account="worker", capsule=cap)
    observations = []
    for capacity in (size - 1, size):
        remote.set_compute_limits("worker", pin, actor="chief", binding=remote.compute_binding("worker", pin),
                                  limits=dict(max_plan_bytes=capacity, max_runs=1, max_running=1, step_budget=3))
        check = json.loads(cli("--json", "remote", "check", "lab"))
        response = alice.client.post("/api/execute", headers={"Authorization": "Bearer " + alice.token},
                                     json={"command": "remote.check", "args": {"name": "lab"}})
        restricted, allowed = [mcp_server.dispatch_tool(tmp_path, k, "remote.check", {"name": "lab"}) for k in keys]
        assert check == response.raise_for_status().json()["result"] == allowed
        assert check["signed_in"] and check["compute_granted"] and check["analysis_submission"]
        assert not check["plan_sent"] and "confirmation" not in check and "binding" not in check
        assert restricted == dict(check, next_action=None)
        review = alice.cli("review", **dest)
        assert review == alice.http("review", **dest) == alice.mcp("review", **dest)
        assert review["analysis_submission"] == ("confirmation" in review) == (capacity == size)
        assert not review["sent"] and review["plan_bytes"] == size
        observations.append(dict(limit=capacity, account_available=check["analysis_submission"],
                                 next_action=allowed["next_action"], capsule_available=review["analysis_submission"]))
    assert not (remote.data_root / "incoming").exists()
    assert all(m in ("root.info", "compute.access") for m, _ in wire[mark:])
    plain = cli("remote", "check", "lab")
    ended = adapter.logout("lab", expected_root_id=pin, expected_account="worker",
                           expected_expires_at=signed["expires_at"])
    assert ended["remote_revoked"] and ended["local_removed"]
    record_property("compute_discovery", _json(dict(root=pin, capsule=cap, plan_bytes=size, checks=observations,
                    methods=[m for m, _ in wire], restricted_next_action=restricted["next_action"], sent=False)))
    assert all(item["next_action"] == "analysis.review" for item in observations)
    assert pin in target and "worker" in target and "analysis review" in plain
    assert "submission available" not in plain


def test_review_accumulates_storage_only_for_new_plans(analysts, service, tmp_path, record_property):
    alice, _ = analysts
    remote, pin, wire = service
    remote.set_compute_grant("worker", pin, granted=True, actor="chief")
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    dest = dict(target="lab", expected_root_id=pin, expected_account="worker")
    example = alice.cli("discover")["example"]
    rev = alice.http("save", graph=_json(example["graph"]))["revision"]
    first, other = [alice.cli("build", revision=rev, inputs=_json({"csv": f"group,value\nA,{n}\n"}))["capsule_id"]
                    for n in (1, 2)]
    sizes = [alice.cli("preview", capsule=cap)["plan_bytes"] for cap in (first, other)]
    assert first != other and sizes[0] == sizes[1]

    def allocate(limit):
        remote.set_compute_limits("worker", pin, actor="chief", binding=remote.compute_binding("worker", pin),
                                  limits=dict(max_plan_bytes=limit, max_runs=3, max_running=1, step_budget=9))

    def run(cap, key, offer):
        job = alice.http("delegate", **dest, capsule=cap, confirmation=offer["confirmation"], request_id=key)
        assert _collect(alice.cli, dest, job["run_id"])["state"] == "succeeded"
        return job["run_id"]

    allocate(sum(sizes) - 1)
    install(remote.data_root)
    adapter.login("lab", "Worker-Test-12345", "worker")
    a = run(first, "first", alice.cli("review", capsule=first, **dest))
    mark = len(wire)
    same = alice.mcp("review", capsule=first, **dest)
    short = alice.http("review", capsule=other, **dest)
    assert same["analysis_submission"] and same["quota"]["usage"]["stored_plan_bytes"] == sizes[0]
    assert not short["analysis_submission"] and "confirmation" not in short
    assert all(op in ("root.info", "compute.access") for op, _ in wire[mark:])
    b = run(first, "again", same)
    allocate(sum(sizes))
    exact = alice.cli("review", capsule=other, **dest)
    assert exact["analysis_submission"] and exact["quota"]["usage"]["stored_plan_bytes"] == sizes[0]
    c = run(other, "second", exact)
    usage = adapter.check("lab")["quota"]["usage"]
    assert usage["stored_plan_bytes"] == sum(sizes) and usage["accepted_runs"] == 3
    sent = [digest for op, digest in wire if op == "submit"]
    assert len({a, b, c}) == len(sent) == 3 and sent[0] == sent[1] != sent[2]
    record_property("storage_review", _json(dict(plans=[first, other], sizes=sizes, runs=[a, b, c], submitted=sent,
        one_byte_short=short["analysis_submission"], retained=same["analysis_submission"],
        exact=exact["analysis_submission"], usage=usage)))

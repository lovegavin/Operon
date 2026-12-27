"""Explicit requests for missing assets, per docs/protocol/{capsule-run,asset-plan}.md."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from threading import Barrier

from fastapi.testclient import TestClient
import pytest

from operon import analysis, analysis_delegation as delegation, root_remote
from operon.accounts import Accounts
from operon.analysis import AnalysisError, Workspace
from operon.analysis_delegation import Inbox, Outbox
from operon.assets import blob_store
from operon.capsules import interpreter
from operon.root_remote import RemoteAdapter, RemoteError
from src.web.v0 import create_app
from test_analysis_delegation import check
from test_analysis_named_outputs import _supply
from test_compute_receive import _call, receiver
from test_compute_send import refused, transport
from test_compute_transfer_live import _limits, service


def _build(ws):
    revision = ws.save(json.dumps(analysis._region_graph("region", "value")))["revision"]
    return ws.build(revision, json.dumps({"csv": "region,value\n142,7\n002,1\n"}))["capsule_id"]


@pytest.fixture
def pending(receiver):
    root, accounts, out, other, _ = receiver
    pin = other["target"]["root_id"]
    token = accounts.issue_remote_session("worker")["session_token"]
    peer = Inbox(accounts, pin, token)
    accounts.set_compute_limits("worker", pin, actor="owner", binding=peer.target["binding"],
                                limits=dict(max_plan_bytes=4194304, max_runs=8, max_running=1, step_budget=32))
    run = out.prepare(_build(out.workspace), peer.target)
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    return out, peer, request, plan


def _material(peer, request):
    admin, = peer.accounts.list(only="owner")
    runtime, required = Workspace(peer.accounts.data_root, admin).assets()["files"]
    assert runtime["id"] == "cpython_3_12_16_x86_64" and not runtime["verified"]
    Workspace(peer.accounts.data_root, admin).link(_supply(peer.accounts.data_root.parent, "owner", required))
    return peer.accounts.data_root / "assets/blobs" / required["selector"]["sha256"]


def _job(peer, request):
    return peer.directory / "jobs" / request["run_id"]


def _result(peer, request):
    return peer.directory / "capsules" / request["capsule_id"] / "runs" / (request["run_id"] + ".json")


def _read(peer, request, admin):
    return delegation.read_asset_request(peer.accounts, peer.target["root_id"], peer.target["binding"],
                                         request["run_id"], admin=admin)


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def test_missing_is_a_verified_zero_step_failure_only(pending, monkeypatch):
    out, peer, request, plan = pending
    run = request["run_id"]
    monkeypatch.setattr(interpreter, "_run", lambda *args: pytest.fail("operator started"))
    assert peer.execute(request)["state"] == "failed"
    reply = peer.fetch(request)
    record = reply["envelope"]["record"]
    assert record["steps"] == [] and record["error"]["code"] == "environment_failed"
    assert record["error"]["reason"] == "asset_not_found" and not list((peer.directory / "cache").iterdir())
    for extra in ({"reason": "missing"}, {"reason": None}, {"extra": "secret"}, {"code": "invalid_plan"},
                  {"code": "cancelled"}, {"code": "worker_interrupted"}, {"code": "resume_unavailable"}):
        altered = deepcopy(reply)
        candidate = altered["envelope"]["record"]
        candidate["error"].update(extra)
        altered["envelope"]["sha256"] = analysis._digest(candidate)
        check("integrity_error", out.collect, run, peer.target, altered)
    check("environment_failed", out.collect, run, peer.target, reply)
    refreshed = Outbox(out.workspace)._observe(request, dict(request, state="started"))
    assert refreshed == dict(request, state="failed", reason="asset_not_found",
                             asset_plan_sha256=plan["manifest"]["asset-plan.json"])


@pytest.mark.parametrize("fault", ["asset_store_corrupt", "asset_unavailable", "asset_mismatch", "directory"])
def test_text_never_enables_delivery_and_later_absence_is_not_a_missing_run(pending, monkeypatch, fault):
    _, peer, request, _ = pending

    def fail(*args):
        if fault == "directory":
            raise OSError("asset_not_found")
        raise blob_store.BlobStoreError(fault, "asset_not_found")

    with monkeypatch.context() as broken:
        broken.setattr(blob_store, "supply", fail)
        assert peer.execute(request)["state"] == "failed"
    error = peer.fetch(request)["envelope"]["record"]["error"]
    assert error.keys() == {"code", "message"} and error["code"] == "environment_failed"
    assert "asset_not_found" in error["message"]
    check("asset_request_unavailable", peer.request_assets, request)
    assert not (_job(peer, request) / "asset-request.json").exists()


def test_concurrent_delivery_reopen_and_historical_admin_read(pending, record_property):
    out, peer, request, plan = pending
    peer.execute(request)
    accounts, pin, run = peer.accounts, peer.target["root_id"], request["run_id"]
    before = peer.usage()
    result = _result(peer, request)
    capsule = result.parent.parent / "plan.json"
    original = plan["files"]["asset-plan.json"]
    digest = _sha(original.encode())
    marker = _job(peer, request) / "asset-request.json"
    content = result.read_bytes(), capsule.read_bytes()
    owner, = accounts.list(only="owner")
    worker, = accounts.list(only="worker")
    with pytest.raises(AnalysisError):
        _read(peer, request, owner)
    start = Barrier(5, timeout=15)

    def deliver(_):
        another = Inbox(accounts, pin, peer.session)
        start.wait()
        return another.request_assets(request)

    with ThreadPoolExecutor(max_workers=5) as pool:
        attempts = list(pool.map(deliver, range(5)))
    receipt = dict(request=request, asset_plan_sha256=digest, submitted=True)
    assert attempts == [receipt] * len(attempts)
    raw = marker.read_bytes()
    assert not any(s.encode() in raw for s in (peer.session, "142,7", "def run", "region,value", original))
    assert not (accounts.data_root / "assets/store.json").exists()
    assert not (accounts.data_root / "analysis").exists()
    assert peer.usage() == before and before["usage"]["recorded_steps"] == 0
    expected = dict(account="worker", root_id=pin, capsule_id=request["capsule_id"], run_id=run,
                    frozen_asset_plan={"content": original, "sha256": digest})
    assert _read(peer, request, owner) == expected
    admin = accounts.create("curator", "admin")["account"]
    assert _read(peer, request, admin) == expected
    accounts.disable("curator")
    for denied in (admin, worker, dict(worker, role="admin"), dict(owner, locked=True), dict(owner, created_at="other")):
        with pytest.raises(AnalysisError):
            _read(peer, request, denied)
    for root, binding, name in (("root:" + "9" * 32, peer.target["binding"], run), (pin, "0" * 64, run),
                                (pin, "..", run), (pin, peer.target["binding"], "../" + run)):
        with pytest.raises(AnalysisError):
            delegation.read_asset_request(accounts, root, binding, name, admin=owner)
    _material(peer, request)
    assert Inbox(accounts, pin, peer.session).request_assets(request) == receipt
    accounts.set_compute_grant("worker", pin, granted=False, actor="owner")
    check("permission_denied", peer.request_assets, request)
    assert _read(peer, request, owner) == expected
    accounts.delete("worker")
    accounts.create("worker")
    accounts.set_compute_grant("worker", pin, granted=True, actor="owner")
    fresh = Inbox(accounts, pin, accounts.issue_remote_session("worker")["session_token"])
    assert fresh.target["binding"] != peer.target["binding"]
    check("target_changed", fresh.request_assets, request)
    assert _read(peer, request, owner) == expected
    assert marker.read_bytes() == raw and (result.read_bytes(), capsule.read_bytes()) == content
    record_property("asset_request", json.dumps(dict(
        attempts=len(attempts), marker_sha256=_sha(raw), plan_sha256=digest, run_sha256=_sha(content[0]),
        capsule_sha256=_sha(content[1]), usage=before["usage"], run_id=run, capsule_id=request["capsule_id"])))


def test_no_recovery_or_dispatch_and_strict_body(pending, monkeypatch):
    _, peer, request, plan = pending
    root = peer.accounts.data_root.parent
    body = dict(method="request_assets", remote_session=peer.session, request=request)
    job = _job(peer, request)
    def unexpected(*args, **kwargs):
        pytest.fail("request attempted to recover, dispatch or execute a run")

    monkeypatch.setattr(Inbox, "dispatch", unexpected)
    monkeypatch.setattr(Inbox, "_terminal", unexpected)
    monkeypatch.setattr(Inbox, "status", unexpected)
    with TestClient(create_app(root, accept_capsules=True), base_url="https://localhost") as client:
        # Check forbidden fields independently of the size of the frozen operator sources.
        small = {"capsule_id": plan["capsule_id"]}
        for extra in ({"plan": small}, {"files": {}}, {"address": "https://invalid"}, {"actor": "owner"}):
            _call(client, dict(body, **extra), "invalid_request", 400)
        _call(client, dict(body, request=dict(request, plan=small)), "invalid_argument")
        _call(client, dict(body, plan=plan, padding="x" * 16384), "request_too_large", 413)
        _call(client, body, "asset_request_unavailable")
        assert not (job / "claim.json").exists()
        analysis._publish(job / "claim.json", {"action": "execute"})
        _call(client, body, "asset_request_unavailable")
        assert not _result(peer, request).exists() and not (job / "asset-request.json").exists()


def test_already_supplied_or_corrupt_cannot_open_new_request(pending):
    _, peer, request, _ = pending
    peer.execute(request)
    blob = _material(peer, request)
    check("asset_request_unavailable", peer.request_assets, request)
    blob.write_bytes(b"corrupt")
    check("integrity_error", peer.request_assets, request)
    assert not (_job(peer, request) / "asset-request.json").exists()


def test_midflight_revocation_blocks_first_publication(pending, monkeypatch):
    _, peer, request, _ = pending
    peer.execute(request)
    supply = blob_store.supply

    def revoke(*args):
        peer.accounts.set_compute_grant("worker", peer.target["root_id"], granted=False, actor="owner")
        return supply(*args)

    monkeypatch.setattr(blob_store, "supply", revoke)
    check("permission_denied", peer.request_assets, request)
    assert not (_job(peer, request) / "asset-request.json").exists()


@pytest.mark.parametrize("bad", ["plan", "result", "request", "claim", "marker", "link"])
def test_tampered_sources_or_pointer_block_reads_and_replays(pending, bad):
    _, peer, request, _ = pending
    peer.execute(request)
    peer.request_assets(request)
    job, result = _job(peer, request), _result(peer, request)
    pointer = job / "asset-request.json"
    if bad == "link":
        saved = job / "other.json"
        pointer.rename(saved)
        try:
            pointer.symlink_to(saved)
        except OSError:
            pytest.skip("filesystem cannot create a symbolic link")
    else:
        source = {"result": result, "plan": result.parent.parent / "plan.json", "claim": job / "claim.json",
                  "request": job / "request.json", "marker": pointer}[bad]
        changed = json.loads(source.read_bytes())
        if bad == "result":
            changed["record"]["error"]["message"] += "changed"
            changed["sha256"] = analysis._digest(changed["record"])
        else:
            changed["other"] = True
        source.write_bytes(analysis._encode(changed))
    before = pointer.read_bytes()
    with pytest.raises(AnalysisError):
        peer.request_assets(request)
    with pytest.raises(AnalysisError):
        _read(peer, request, peer.accounts.list(only="owner")[0])
    assert pointer.read_bytes() == before


def test_failed_resume_requires_the_original_checkpoint(pending, monkeypatch):
    out, peer, request, plan = pending
    parent, cap = request["run_id"], request["capsule_id"]
    _material(peer, request)
    execute = interpreter._run

    def stop(*args):
        result = execute(*args)
        peer.cancel(request)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(interpreter, "_run", stop)
        assert peer.execute(request)["state"] == "cancelled"
    check("cancelled", out.collect, parent, peer.target, peer.fetch(request))
    check("asset_request_unavailable", peer.request_assets, request)
    run = out.prepare(cap, peer.target, resume_from=parent)
    req = out.request(run, peer.target)
    peer.submit(req, plan)
    # Remove this fixture's asset registration to simulate a missing library after admission.
    (peer.accounts.data_root / "assets/store.json").rename(peer.accounts.data_root / "assets/store.old")
    assert peer.execute(req)["state"] == "failed"
    record = peer.fetch(req)["envelope"]["record"]
    assert record["resume_from"] == parent and not record["steps"] and not record["reused_steps"]
    assert record["error"]["reason"] == "asset_not_found"
    check("request_conflict", peer.request_assets, dict(req, resume={**req["resume"], "count": 2}))
    altered = dict(req, resume={**req["resume"], "count": 2})
    path = _job(peer, req) / "request.json"
    original = path.read_bytes()
    path.write_bytes(analysis._encode(delegation._stored(altered)))
    check("resume_unavailable", peer.request_assets, altered)
    path.write_bytes(original)
    assert peer.request_assets(req)["request"] == req


def test_transport_rejects_arbitrary_reply_or_plan(transport, monkeypatch):
    adapter, peer, request, plan = transport
    receipt = dict(request=request, submitted=True, asset_plan_sha256=plan["manifest"]["asset-plan.json"])
    post = root_remote._https_post
    replies = []

    def receive(address, endpoint, body, timeout, limit):
        if endpoint != root_remote._RUN_ENDPOINT:
            return post(address, endpoint, body, timeout, limit)
        sent = json.loads(body)
        assert sent.keys() == {"method", "remote_session", "request"}
        assert sent["method"] == "request_assets" and sent["request"] == request
        return replies.pop()

    monkeypatch.setattr(root_remote, "_https_post", receive)
    refused("invalid_request", adapter.compute, "lab", "request_assets", request, plan)
    for invalid in (dict(request, state="failed"), dict(receipt, submitted=1), dict(receipt, asset_plan_sha256="BAD"),
                    dict(receipt, request=dict(request, run_id="run_" + "f" * 32)), dict(receipt, plan=plan)):
        replies.append(invalid)
        refused("remote_protocol_error", adapter.compute, "lab", "request_assets", request)
    replies.append(receipt)
    assert adapter.compute("lab", "request_assets", request) == receipt


def test_two_roots_real_tls_collect_request_and_manual_retry(service, tmp_path, monkeypatch, record_property):
    accounts, pin, wire = service
    local = Accounts(tmp_path / "data", tmp_path / "secrets")
    actor = local.create("alice", "owner")["account"]
    out = Outbox(Workspace(local.data_root, actor))
    capsule = _build(out.workspace)
    adapter = RemoteAdapter(tmp_path, local.data_root, actor="alice")
    adapter.login("lab", "Worker-Test-12345", "worker")
    accounts.set_compute_grant("worker", pin, granted=True, actor="chief")
    _limits(accounts, pin, runs=2, steps=4)
    dest = dict(target="lab", expected_root_id=pin, expected_account="worker")

    def send(verb, **kwargs):
        return out.transfer(adapter, verb, **dest, **kwargs)

    def submit(key):
        preview = send("review", capsule=capsule)
        return send("delegate", capsule=capsule, confirmation=preview["confirmation"], request_id=key)["run_id"]

    def collect(run):
        import time
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            receipt = send("collect", run=run)
            if receipt["collected"]:
                return receipt
            time.sleep(0.05)
        pytest.fail("expected completion")

    run = submit("first")
    check("not_found", lambda: send("request_assets", run=run))
    assert not any(method == "request_assets" for method, _ in wire)
    first = collect(run)
    assert first["state"] == "failed" and first["reason"] == "asset_not_found"
    assert collect(run) == first
    target = first["target"]
    base = accounts.data_root / "incoming" / accounts.compute_binding("worker", pin)
    pointer = base / "jobs" / run / "asset-request.json"
    local_plan = out.workspace.capsules / capsule / "plan.json"
    failed = local_plan.parent / "runs" / (run + ".json")
    original = failed.read_bytes(), local_plan.read_bytes()
    digest = json.loads(original[1])["manifest"]["asset-plan.json"]
    assert not pointer.exists() and first["asset_plan_sha256"] == digest
    post = root_remote._https_post

    def wrong_digest(*args):
        reply = post(*args)
        return dict(reply, asset_plan_sha256="0" * 64) if "submitted" in reply else reply

    with monkeypatch.context() as patch:
        patch.setattr(root_remote, "_https_post", wrong_digest)
        check("integrity_error", lambda: send("request_assets", run=run))
    raw = pointer.read_bytes()
    expected = dict(target=target, run_id=run, capsule_id=capsule, submitted=True, asset_plan_sha256=digest)
    before = len(wire)
    assert send("request_assets", run=run) == expected
    assert [item for item in wire[before:] if item[0] != "root.info" and item[0] != "compute.access"] == [
        ("request_assets", None)]
    owner, = accounts.list(only="chief")
    material = delegation.read_asset_request(accounts, pin, base.name, run, admin=owner)
    assert material["frozen_asset_plan"] == dict(content=json.loads(original[1])["files"]["asset-plan.json"],
                                                  sha256=digest)
    runtime, required = out.workspace.assets(capsule)["files"]
    assert runtime["id"] == "cpython_3_12_16_x86_64" and not runtime["verified"]
    assert [row["id"] for row in json.loads(material["frozen_asset_plan"]["content"])["entries"]] == [
        runtime["id"], required["id"]]
    Workspace(accounts.data_root, owner).link(_supply(accounts.data_root.parent, "chief", required))
    assert send("request_assets", run=run) == expected
    assert len([1 for method, _ in wire if method == "submit"]) == 1
    second = submit("second")
    success = collect(second)
    assert success["state"] == "succeeded" and "reason" not in success
    check("asset_request_unavailable", lambda: send("request_assets", run=second))
    assert send("request_assets", run=run) == expected
    assert raw == pointer.read_bytes() and (failed.read_bytes(), local_plan.read_bytes()) == original
    assert (base / "capsules" / capsule / "runs" / (run + ".json")).read_bytes() == original[0]
    assert len([1 for method, _ in wire if method == "submit"]) == 2
    assert list(base.rglob("asset-request.json")) == [pointer]
    record_property("tls_asset_delivery", json.dumps(dict(
        root=pin, capsule=capsule, missing_run=run, manual_run=second, digest=digest, marker=_sha(raw),
        failed_sha256=_sha(original[0]), capsule_sha256=_sha(original[1]), requested=expected["submitted"],
        state=success["state"], transfers=[item for item in wire if item[0] in ("submit", "request_assets")])))

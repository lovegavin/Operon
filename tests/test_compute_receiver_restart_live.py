"""Recover docs/protocol/capsule-run.md records after the HTTPS receiver exits."""

from contextlib import contextmanager
import json
import multiprocessing
import socket
import threading

import pytest

from operon import analysis, root_remote
from operon.accounts import Accounts
from operon.capsules import interpreter
from operon.root_maintenance import tls_rotate
from operon.root_remote import RemoteAdapter
from operon.root_state import root_fingerprint
from operon.serve import create_gateway
from runtime_assets import install as install_runtime
from test_analysis_surfaces import analysts
from test_compute_transfer_live import _collect, _limits, _sha
from test_studio_analysis_live import _serve_studio


def _serve(peer, port, control, pause):
    """Observe actual step calls in both processes, stopping only at the chosen boundary."""
    run, publish = interpreter._run, analysis._publish

    def stop(*args, **kwargs):
        control.send(pause)
        threading.Event().wait(60)
        raise AssertionError("Receiver was not stopped")

    def tracked(*args):
        operator_id = args[1][0]["operator_id"]
        if pause == "prefix" and operator_id == "chart.bar":
            stop()
        with (peer / "steps").open("a", encoding="utf-8") as steps:
            print(operator_id, file=steps)
        result = run(*args)
        if pause == "step":
            stop()
        return result

    def staged(path, obj):
        publish(path, obj)
        if path.suffix == ".pending":
            stop()

    interpreter._run = tracked
    if pause == "completed":
        analysis._RunStorage._stage = stop
    elif pause == "queued":
        from src.web.v0 import app as web
        web._execute_received = stop
    elif pause == "staged":
        analysis._publish = staged
    tls = peer / "data/tls"
    app = create_gateway(peer, accept_capsules=True)
    # Each process needs its own listener. A Windows socket stays bound to its original completion port.
    with socket.create_server(("127.0.0.1", port)) as sock:
        with _serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"), ssl_keyfile=str(tls / "server.key")):
            control.send(sock.getsockname()[1])
            control.recv()


@contextmanager
def _receiver(peer, port=0, pause=None):
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=_serve, args=(peer, port, child, pause))
    with parent, child:
        process.start()
        child.close()
        try:
            assert parent.poll(30)
            bound = parent.recv()
            assert bound and port in (0, bound)
            yield process, parent, bound
            assert process.is_alive()
            if pause is None:
                parent.send("stop")
                process.join(15)
                assert process.exitcode == 0
        finally:
            if process.is_alive():
                process.kill()
                process.join(10)
            assert process.exitcode is not None


@pytest.fixture
def restart_case(analysts, tmp_path, tmp_path_factory, monkeypatch):
    alice, _ = analysts
    peer = tmp_path_factory.mktemp("receiver")
    accounts = Accounts(peer / "data", peer / "secrets")
    accounts.create("chief", "owner")
    accounts.create("worker", "agent", password="Worker-Test-12345")
    tls_rotate(accounts.data_root)
    monkeypatch.setenv("SSL_CERT_FILE", str(accounts.data_root / "tls/ca.pem"))
    example = alice.cli("discover")["example"]
    rev = alice.cli("save", graph=json.dumps(example["graph"]))["revision"]
    capsule = alice.cli("build", revision=rev, inputs=json.dumps(example["inputs"]))["capsule_id"]
    plan, = (tmp_path / "data/analysis").glob(f"*/capsules/{capsule}/plan.json")
    return alice, peer, accounts, capsule, plan


def _connect(tmp_path, peer, accounts, port, *, runs, steps):
    sender = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner")
    sender.add("lab", "https", target=f"https://127.0.0.1:{port}")
    pin = sender.connect("lab")["root_id"]
    assert pin == root_fingerprint(peer) != root_fingerprint(tmp_path)
    accounts.set_compute_grant("worker", pin, granted=True, actor="chief")
    _limits(accounts, pin, runs=runs, steps=steps)
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    assert adapter.login("lab", "Worker-Test-12345", "worker")["analysis_submission"]
    return dict(target="lab", expected_root_id=pin, expected_account="worker")


@pytest.mark.parametrize("pause", ["step", "staged", "queued"])
def test_collect_after_receiver_restart(restart_case, tmp_path, monkeypatch, record_property, pause):
    alice, peer, accounts, capsule, plan = restart_case
    frozen = plan.read_bytes()
    runtime = install_runtime(accounts.data_root)
    wire, post = [], root_remote._https_post

    def observe(address, path, request, *rest):
        if path == "/api/compute/run":
            body = json.loads(request)
            wire.append((body["method"], body["request"]["run_id"], "plan" in body))
        return post(address, path, request, *rest)

    monkeypatch.setattr(root_remote, "_https_post", observe)

    with _receiver(peer, pause=pause) as (first, control, port):
        dest = _connect(tmp_path, peer, accounts, port, runs=1, steps=3)
        pin = dest["expected_root_id"]
        review = alice.cli("review", capsule=capsule, **dest)
        args = dict(dest, capsule=capsule, request_id="restart", confirmation=review["confirmation"])
        submitted = alice.cli("delegate", **args)
        run = submitted["run_id"]
        assert submitted["state"] == "queued"
        assert control.poll(30) and control.recv() == pause
        busy = submitted
        if pause != "queued":
            busy = alice.cli("collect", run=run, **dest)
            assert busy["state"] == "started" and not busy["collected"]

    assert first.exitcode != 0
    incoming = accounts.data_root / "incoming" / accounts.compute_binding("worker", pin)
    replica = incoming / "capsules" / capsule
    pending = incoming / "running" / (run + ".pending")
    assert pending.exists() == (pause == "staged")
    saved = json.loads(pending.read_bytes())["outcome"] if pending.exists() else None
    cache = incoming / "cache" / run
    cache_before = cache.exists()
    assert cache_before == (pause != "queued") and (not cache_before or any(cache.iterdir()))
    job = incoming / "jobs" / run
    assert (job / "request.json").is_file() and (job / "claim.json").exists() == (pause != "queued")
    assert not list((replica / "runs").glob("*.json"))
    assert not list((plan.parent / "runs").glob("*.json"))
    calls = (peer / "steps").read_text().splitlines() if (peer / "steps").exists() else []
    expected = ["table.group", "chart.bar", "report.summary"]
    assert calls == {"queued": [], "step": expected[:1], "staged": expected}[pause]

    with _receiver(peer, port) as (second, _, _):
        assert root_fingerprint(peer) == pin
        if pause == "queued":
            waiting = alice.cli("review", capsule=capsule, **dest)
            assert waiting["pending_runs"] == [run] and not waiting["analysis_submission"]
            assert "confirmation" not in waiting
            fetched = _collect(alice.cli, dest, run)
        else:
            fetched = alice.cli("collect", run=run, **dest)
        assert fetched["collected"] and fetched["run_id"] == run and fetched["capsule_id"] == capsule
        retry = alice.cli("delegate", **args)
        assert retry["run_id"] == run and retry["state"] == fetched["state"]
        final = alice.cli("review", capsule=capsule, **dest)
        assert "pending_runs" not in final and not final["analysis_submission"]

    after = (peer / "steps").read_text().splitlines()
    assert after == (expected if pause == "queued" else calls)
    assert all(rid == run and sent == (method == "submit") for method, rid, sent in wire)
    actions = [method for method, _, _ in wire]
    assert actions[0] == "submit" and actions.count("submit") == actions.count("fetch") == 1
    assert [job.name for job in (incoming / "jobs").iterdir()] == [run]
    cache_after = cache.exists()
    assert not pending.exists() and not cache_after and not list((incoming / "cache").glob("*"))
    assert frozen == plan.read_bytes() == (replica / "plan.json").read_bytes()
    local, = (plan.parent / "runs").glob("*.json")
    remote, = (replica / "runs").glob("*.json")
    assert local.name == remote.name == run + ".json"
    assert local.read_bytes() == remote.read_bytes()
    obj = json.loads(local.read_bytes())
    record = obj["record"]
    assert record["status"] == fetched["state"]
    if pause == "step":
        assert record["status"] == "failed" and record["steps"] == [] and "result" not in record
        assert record["error"]["code"] == "worker_interrupted"
        alice.cli("result", capsule=capsule, run=run, error="worker_interrupted")
    else:
        assert record["status"] == "succeeded"
        if pause == "staged":
            assert obj == saved
        assert alice.cli("result", capsule=capsule, run=run) == record
    usage = final["quota"]["usage"]
    assert usage == dict(accepted_runs=1, running=0, queued=0, stored_plan_bytes=len(frozen), reserved_steps=0,
                         recorded_steps=0 if pause == "step" else 3, interrupted_steps=3 if pause == "step" else 0)
    assert not list(incoming.parent.glob(".rt-*"))
    record_property("receiver_restart", json.dumps(dict(runtime=runtime["sha256"],
        pause=pause, peer=pin, port=port, processes=[first.pid, second.pid], exitcodes=[first.exitcode, second.exitcode],
        capsule=capsule, run=run, calls_before=calls, calls_after=after, actions=actions,
        cache_before=cache_before, cache_after=cache_after,
        before=busy["state"], collected=fetched["run_id"], pending_before=bool(saved), pending_after=pending.exists(),
        peer_plan_sha256=_sha((replica / "plan.json").read_bytes()), peer_run_sha256=_sha(remote.read_bytes()),
        state=fetched["state"], retry=retry["run_id"], error=record.get("error", {}).get("code"),
        usage=usage, run_sha256=_sha(local.read_bytes()), plan_sha256=_sha(frozen))))


@pytest.mark.parametrize(("pause", "count"), [("prefix", 1), ("completed", 3)])
def test_resume_after_https_receiver_restart(restart_case, tmp_path, record_property, pause, count):
    alice, peer, accounts, capsule, plan = restart_case
    frozen = plan.read_bytes()
    runtime = install_runtime(accounts.data_root)
    local_runs = plan.parent / "runs"
    outgoing = plan.parent.parent.parent / "outgoing"
    remaining = 3 - count
    expected = ["table.group", "chart.bar", "report.summary"]
    with _receiver(peer, pause=pause) as (first, control, port):
        dest = _connect(tmp_path, peer, accounts, port, runs=2, steps=3 + remaining)
        pin = dest["expected_root_id"]
        review = alice.cli("review", capsule=capsule, **dest)
        old = alice.cli("delegate", capsule=capsule, request_id="first", **dest,
                        confirmation=review["confirmation"])["run_id"]
        assert control.poll(30) and control.recv() == pause
        busy = alice.cli("collect", run=old, **dest)
        assert busy["state"] == "started" and not busy["collected"]
        nodes = json.loads(json.loads(frozen)["files"]["graph.json"])["nodes"]
        current = nodes[count]["operator"] if remaining else None
        assert busy["progress"] == dict(completed=count, total=3, current=count + 1 if remaining else None,
                                         operator=current, reused=0)
        assert (outgoing / (old + ".progress")).is_file()
        assert not (local_runs / (old + ".json")).exists()

    incoming = accounts.data_root / "incoming" / accounts.compute_binding("worker", pin)
    replica = incoming / "capsules" / capsule
    assert first.exitcode != 0 and (incoming / "running" / (old + ".progress")).is_file()
    assert (peer / "steps").read_text().splitlines() == expected[:count]
    with _receiver(peer, port) as (second, _, _):
        failed = _collect(alice.cli, dest, old)
        assert failed["state"] == "failed" and not (outgoing / (old + ".progress")).exists()
        previous = (local_runs / (old + ".json")).read_bytes()
        parent = json.loads(previous)
        record = parent["record"]
        assert record["error"]["code"] == "worker_interrupted" and "result" not in record
        assert record["checkpoint_count"] == len(record["steps"]) == count
        full = alice.cli("review", capsule=capsule, **dest)
        assert full["steps"] == 3 and not full["analysis_submission"] and "confirmation" not in full
        selection = dict(dest, capsule=capsule, resume_from=old)
        resume = alice.cli("review", **selection)
        assert resume["analysis_submission"] and resume["steps"] == remaining and resume["reused_steps"] == count
        assert resume["resume_from"] == old and not resume["sent"]
        args = dict(selection, request_id="second", confirmation=resume["confirmation"])
        run = alice.cli("delegate", **args)["run_id"]
        assert run != old
        assert _collect(alice.cli, dest, run)["state"] == "succeeded"
        retry = alice.cli("delegate", **args)
        assert retry["run_id"] == run and retry["state"] == "succeeded"
        usage = alice.cli("review", capsule=capsule, **dest)["quota"]["usage"]

    calls = (peer / "steps").read_text().splitlines()
    assert calls == expected
    assert frozen == plan.read_bytes() == (replica / "plan.json").read_bytes()
    assert previous == (local_runs / (old + ".json")).read_bytes() == (replica / "runs" / (old + ".json")).read_bytes()
    current = (local_runs / (run + ".json")).read_bytes()
    assert current == (replica / "runs" / (run + ".json")).read_bytes()
    result = alice.cli("result", capsule=capsule, run=run)
    assert result == json.loads(current)["record"] and result["status"] == "succeeded"
    assert result["resume_from"] == old and result["resume_sha256"] == parent["sha256"]
    assert result["reused_steps"] == count
    for step, prior in zip(result["steps"][:count], record["steps"], strict=True):
        retained = {port: value for port, value in prior["outputs"].items() if port != "form"}
        assert step == dict(prior, outputs=retained)
    if remaining:
        assert record["steps"][0]["outputs"]["form"]["data"] == [[2, 4, 2], [1, 4, 4]]
    assert usage == dict(accepted_runs=2, running=0, queued=0, stored_plan_bytes=len(frozen), reserved_steps=0,
                         recorded_steps=remaining, interrupted_steps=3)
    assert not list((incoming / "cache").glob("*")) and not list((incoming / "running").glob("*.progress"))
    assert not list(outgoing.glob("*.progress"))
    assert not list(incoming.parent.glob(".rt-*"))
    record_property("https_receiver_resume", json.dumps(dict(runtime=runtime["sha256"],
        peer=pin, port=port, processes=[first.pid, second.pid], exitcodes=[first.exitcode, second.exitcode],
        capsule=capsule, source=old, run=run, retry=retry["run_id"], progress=busy["progress"],
        interrupted=record["error"]["code"], reused=result["reused_steps"], calls=calls, usage=usage,
        plan_sha256=_sha(frozen), source_sha256=_sha(previous), run_sha256=_sha(current))))

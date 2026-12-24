"""Recover docs/protocol/capsule-run.md records after the HTTPS receiver exits."""

from contextlib import contextmanager
import json
import multiprocessing
import socket
import threading

import pytest

from operon import analysis
from operon.accounts import Accounts
from operon.capsules import interpreter
from operon.root_maintenance import tls_rotate
from operon.root_remote import RemoteAdapter
from operon.root_state import root_fingerprint
from operon.serve import create_gateway
from test_analysis_surfaces import analysts
from test_compute_transfer_live import _limits, _sha
from test_studio_analysis_live import _serve_studio


def _serve(peer, port, control, pause):
    """Observe actual step calls in both processes, stopping only at the chosen boundary."""
    run, publish = interpreter._run, analysis._publish

    def stop():
        control.send(pause)
        threading.Event().wait(60)
        raise AssertionError("Receiver was not stopped")

    def tracked(*args):
        with (peer / "steps").open("a", encoding="utf-8") as steps:
            print(args[1][0]["name"], file=steps)
        result = run(*args)
        if pause == "step":
            stop()
        return result

    def staged(path, obj):
        publish(path, obj)
        if path.suffix == ".pending":
            stop()

    interpreter._run = tracked
    if pause == "staged":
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


@pytest.mark.parametrize("pause", ["step", "staged"])
def test_collect_after_receiver_restart(analysts, tmp_path, tmp_path_factory, monkeypatch, record_property, pause):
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
    frozen = plan.read_bytes()

    with _receiver(peer, pause=pause) as (first, control, port):
        sender = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner")
        sender.add("lab", "https", target=f"https://127.0.0.1:{port}")
        pin = sender.connect("lab")["root_id"]
        assert pin == root_fingerprint(peer) != root_fingerprint(tmp_path)
        accounts.set_compute_grant("worker", pin, granted=True, actor="chief")
        _limits(accounts, pin, runs=1, steps=3)
        adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
        assert adapter.login("lab", "Worker-Test-12345", "worker")["analysis_submission"]
        dest = dict(target="lab", expected_root_id=pin, expected_account="worker")
        review = alice.cli("review", capsule=capsule, **dest)
        args = dict(dest, capsule=capsule, request_id="restart", confirmation=review["confirmation"])
        submitted = alice.cli("delegate", **args)
        run = submitted["run_id"]
        assert submitted["state"] == "queued"
        assert control.poll(30) and control.recv() == pause
        busy = alice.cli("collect", run=run, **dest)
        assert busy["state"] == "started" and not busy["collected"]

    assert first.exitcode != 0
    incoming = accounts.data_root / "incoming" / accounts.compute_binding("worker", pin)
    replica = incoming / "capsules" / capsule
    pending = incoming / "running" / (run + ".pending")
    assert pending.exists() == (pause == "staged")
    saved = json.loads(pending.read_bytes())["outcome"] if pending.exists() else None
    cache = incoming / "cache" / run
    cache_before = any(cache.iterdir())
    assert cache_before
    assert not list((replica / "runs").glob("*.json"))
    assert not list((plan.parent / "runs").glob("*.json"))
    calls = (peer / "steps").read_text().splitlines()
    assert calls == (["table.group"] if pause == "step" else ["table.group", "chart.bar", "report.summary"])

    with _receiver(peer, port) as (second, _, _):
        assert root_fingerprint(peer) == pin
        fetched = alice.cli("collect", run=run, **dest)
        assert fetched["collected"] and fetched["run_id"] == run and fetched["capsule_id"] == capsule
        retry = alice.cli("delegate", **args)
        assert retry["run_id"] == run and retry["state"] == fetched["state"]
        final = alice.cli("review", capsule=capsule, **dest)
        assert "pending_runs" not in final and not final["analysis_submission"]

    after = (peer / "steps").read_text().splitlines()
    assert after == calls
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
        assert record["status"] == "succeeded" and obj == saved
        assert alice.cli("result", capsule=capsule, run=run) == record
    usage = final["quota"]["usage"]
    assert usage == dict(accepted_runs=1, running=0, queued=0, stored_plan_bytes=len(frozen), reserved_steps=0,
                         recorded_steps=3 if saved else 0, interrupted_steps=0 if saved else 3)
    record_property("receiver_restart", json.dumps(dict(
        pause=pause, peer=pin, port=port, processes=[first.pid, second.pid], exitcodes=[first.exitcode, second.exitcode],
        capsule=capsule, run=run, calls_before=calls, calls_after=after,
        cache_before=cache_before, cache_after=cache_after,
        before=busy["state"], collected=fetched["run_id"], pending_before=bool(saved), pending_after=pending.exists(),
        peer_plan_sha256=_sha((replica / "plan.json").read_bytes()), peer_run_sha256=_sha(remote.read_bytes()),
        state=fetched["state"], retry=retry["run_id"], error=record.get("error", {}).get("code"),
        usage=usage, run_sha256=_sha(local.read_bytes()), plan_sha256=_sha(frozen))))

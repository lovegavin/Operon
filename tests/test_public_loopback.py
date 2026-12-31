"""Loopback-only receipt reconciliation under docs/protocol/{capsule,capsule-run}.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import ssl
import sys
from time import monotonic, sleep

import httpx
import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from test_analysis_exchange_flow import analysis_cli
from test_codex_https_portable_transfer_live import _execute
from test_codex_portable_peer_live import _login
from test_portable_https_spatial import _pair
from test_public_case_matrix import TASKS, _graphs, _hash, _raw, _verify, _write


def _collect(web, target, run, cap, expected, steps, start, polls, *, disconnect=False):
    completed = 0
    while monotonic() < start + 150:
        status = _execute(web, "analysis.collect", **target, run=run)
        assert status["target"] == expected and status["run_id"] == run and status["capsule_id"] == cap
        assert status["retain_forms"] is True
        progress = status.get("progress")
        polls.append(dict(elapsed_ms=round(1000 * (monotonic() - start)), **status))
        if status["collected"]:
            assert status["state"] == "succeeded" and not disconnect
            return
        assert status["state"] in ("queued", "started")
        if progress:
            assert progress["total"] == len(steps) and progress["reused"] == 0
            assert completed <= progress["completed"] <= len(steps)
            completed = progress["completed"]
            if progress["current"] is not None:
                assert progress["current"] == completed + 1
                assert progress["operator"] == steps[completed]["operator"]
                if disconnect and completed > 0:
                    return
        sleep(.15)
    pytest.fail("No terminal receipt for the original run")


def _submit(client, selected, target, reference, request_id, limits, plan, *, disconnect):
    cap = reference["capsule_id"]
    reviewed = _execute(client, "analysis.review", **target, capsule=cap, retain_forms=True)
    assert reviewed["target"] == selected and reviewed["capsule_id"] == cap
    assert reviewed["retain_forms"] and reviewed["revision"] == reference["revision"]
    assert reviewed["plan_bytes"] == len(plan) and reviewed["steps"] == len(reference["steps"])
    assert reviewed["cost"] == 0 and reviewed["analysis_submission"] and not reviewed["sent"]
    assert not reviewed.get("pending_runs") and reviewed["quota"]["limits"] == limits
    start = monotonic()
    receipt = _execute(client, "analysis.delegate", **target, capsule=cap, request_id=request_id,
                       confirmation=reviewed["confirmation"], retain_forms=True)
    run = receipt["run_id"]
    assert receipt == dict(target=selected, run_id=run, capsule_id=cap, state="queued", retain_forms=True)
    assert run != reference["run_id"]
    polls = []
    _collect(client, target, run, cap, selected, reference["steps"], start, polls, disconnect=disconnect)
    return receipt, polls, start


def _verify_delivery(web, source, peer, target, reference, original, receipt, plan, output):
    cap, run = receipt["capsule_id"], receipt["run_id"]
    a, = (source.root / "data/analysis").iterdir()
    b, = (peer.root / "data/incoming").iterdir()
    job = b / "jobs" / run
    assert json.loads((job / "claim.json").read_bytes()) == {"action": "execute"}
    request = (job / "request.json").read_bytes()
    assert request == (a / "outgoing" / (run + ".json")).read_bytes()
    root = Path("capsules") / cap
    record_file = root / "runs" / (run + ".json")
    assert (a / record_file).read_bytes() == (b / record_file).read_bytes()
    assert plan == (b / root / "plan.json").read_bytes()
    assert not (b / "cache" / run).exists()
    return _verify_collected(web, source, target, b.name, reference, original, receipt, plan, output)


def _verify_collected(web, source, target, account_binding, reference, original, receipt, plan, output):
    cap, run = receipt["capsule_id"], receipt["run_id"]
    a, = (source.root / "data/analysis").iterdir()
    request = (a / "outgoing" / (run + ".json")).read_bytes()
    binding = dict(root_id=target["root_id"], account=target["account"], binding=account_binding)
    body = dict(capsule_id=cap, run_id=run, target=binding, retain_forms=True)
    stored = dict(request=body, retain_forms=True)
    assert json.loads(request) == dict(stored, sha256=analysis._digest(stored))
    root = a / "capsules" / cap
    raw = (root / "runs" / (run + ".json")).read_bytes()
    assert plan == (root / "plan.json").read_bytes()
    graph, _, operators = analysis.Workspace._verify_plan(cap, json.loads(plan), history=True)
    actual = analysis.Workspace._verify_record(cap, run, graph, operators, json.loads(raw))
    assert not actual.get("reused_steps") and "resume_from" not in actual
    assert actual["status"] == "succeeded" and actual["retain_forms"]
    assert actual["revision"] == reference["revision"]
    assert analysis._digest(actual["steps"]) == analysis._digest(reference["steps"])
    assert actual["file_sha256"] == reference["file_sha256"] and actual["result"] == reference["result"]
    result = _execute(web, "analysis.result", capsule=cap, run=run)
    assert analysis._digest(result) == analysis._digest(actual)
    compared = analysis_cli(source, "compare", "--capsule", cap, "--run", run, "--reference-stdin", stdin=original)
    assert compared["remote"] and compared["match"] and compared["result_match"]
    assert compared["run_id"] == run and compared["reference_run_id"] == reference["run_id"]
    assert not compared["port_differences"] and compared["reused_steps"] == compared["reference_reused_steps"] == 0
    assert all(v["match"] for v in compared["steps"] + compared["outputs"])
    output.mkdir()
    with (output / "record.json").open("xb") as stream:
        stream.write(raw)
    _write(output / "comparison.json", compared)
    for name, digest in result["file_sha256"].items():
        bundle = _execute(web, "analysis.export", capsule=cap, run=run, output=name)
        filename, = bundle["files"]
        data = bundle["files"][filename]["content"].encode()
        assert sha256(data).hexdigest() == digest == bundle["files"][filename]["sha256"]
        assert data == reference["result"][name].encode()
        with (output / (name + Path(filename).suffix)).open("xb") as stream:
            stream.write(data)
    return dict(request_sha256=sha256(request).hexdigest(), plan_sha256=sha256(plan).hexdigest(),
                record_sha256=sha256(raw).hexdigest(), file_sha256=actual["file_sha256"],
                result_sha256=actual["result_sha256"], comparison_sha256=_hash(output / "comparison.json"))


@pytest.mark.skipif(not os.getenv("OPERONSI_LOOPBACK_OUT"), reason="Requires packaged roots and complete local cases")
def test_five_tasks_and_separate_client_reconnect(tmp_path, record_property):
    folder = Path(os.environ["OPERONSI_LOOPBACK_OUT"])
    folder.mkdir()
    root = Path(os.environ["OPERONSI_CASE_" + ("WINDOWS" if sys.platform == "win32" else "LINUX")])
    build = int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    graphs = _graphs()
    schedule = [*TASKS, "spatial_domains"]
    jobs = []
    with _pair(tmp_path, build, record_property, steps=max(len(g["nodes"]) for g in graphs.values()),
               runs=len(schedule)) as (source, peer, web, roots, limits):
        assert not source.call("analysis", "discover")["operators"] and not peer.call("analysis", "discover")["operators"]
        pin = roots["peer"]
        selected = dict(root_id=pin, account="alice", name="lab")
        target = dict(target="lab", expected_root_id=pin, expected_account="alice")
        for i, task in enumerate(schedule):
            original = (root / task / "record.json").read_bytes()
            ref = json.loads(original)["record"]
            meta = _verify(ref, root / task, task, graphs[task], _raw(task), root / task / (task + ".opgraph"))
            cap = meta["capsule"]
            archive = root / task / exchange.NAME
            plan = exchange.unpack(archive.read_bytes())
            special = i == len(TASKS)
            name = "client-reconnect" if special else task
            if not special:
                args = ("--capsule-file", str(archive))
                preview = analysis_cli(source, "inspect-capsule", *args)
                assert preview["capsule_id"] == cap and preview["revision"] == ref["revision"]
                analysis_cli(source, "import-capsule", *args, "--capsule", cap)
            if special:
                context = ssl.create_default_context(cafile=str(source.root / "data/tls/ca.pem"))
                with httpx.Client(base_url=web.base_url, verify=context, trust_env=False, timeout=40) as client:
                    _login(client, "alice", source.analyst)
                    try:
                        receipt, polls, start = _submit(client, selected, target, ref, name, limits, plan, disconnect=True)
                    finally:
                        assert client.post("/api/auth/logout", json={}).raise_for_status().json()["ok"]
                assert client.is_closed
                split = len(polls)
                sleep(.25)
                _collect(web, target, receipt["run_id"], cap, selected, ref["steps"], start, polls)
                assert 0 < split < len(polls)
            else:
                receipt, polls, start = _submit(web, selected, target, ref, name, limits, plan, disconnect=False)
                split = None
            run = receipt["run_id"]
            evidence = _verify_delivery(web, source, peer, selected, ref, original, receipt, plan, folder / name)
            assert _hash(archive) == meta["capsule_file_sha256"] and _hash(root / task / "record.json") == meta["record_sha256"]
            summary = dict(case=name, task=task, request_id=name, receipt=receipt, polls=polls,
                           client_reconnected_after_poll=split, baseline=ref["run_id"], revision=ref["revision"],
                           run=run, steps=len(ref["steps"]), **evidence)
            _write(folder / name / "receipt.json", summary)
            jobs.append(summary)
        runs = {job["run"] for job in jobs}
        assert len(runs) == len(schedule)
        incoming, = (peer.root / "data/incoming").iterdir()
        assert {d.name for d in (incoming / "jobs").iterdir()} == runs
        assert {r for cap in _execute(web, "analysis.list")["capsules"] for r in cap["runs"]} == runs
        usage = source.call("remote", "check", "lab")["quota"]["usage"]
        assert usage["accepted_runs"] == len(schedule) and usage["recorded_steps"] == sum(j["steps"] for j in jobs)
        assert not any(usage[key] for key in ("queued", "running", "reserved_steps", "interrupted_steps"))
    results = dict(transport="HTTPS loopback", platform=sys.platform, package=source.proof, roots=roots,
                   physical_hosts=1, remote_physical_trials=0, independent_replays=0, acceptance=False,
                   jobs=jobs, usage=usage, client_reconnections=1, peer_link_outages=0)
    _write(folder / "loopback.json", results)
    record_property("receipts", json.dumps(results))

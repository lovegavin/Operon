"""Exercise measured root selection and execution under docs/protocol/capsule-run.md."""

from dataclasses import replace
import json

import pytest

from operonsi import analysis
from operonsi.analysis_queue import work_once
from operonsi.analysis_scheduling import RootSnapshot, ServiceTime, assign_batch, observe_root
from operonsi.assets import blob_store
from operonsi.capsules.timing import capture_runs
from operonsi.operator_runtime_asset import SHA256
from operonsi.tree_registry import data_root_id
from test_analysis_checkpoints import _fail_at
from test_analysis_delegation import pair
from test_analysis_queue import build, failure, local, stored


A, B = ("cap_" + ch * 64 for ch in "ab")
FAST = RootSnapshot("a", 16, 0.25, 1000, 800, (A, B))
SLOW = replace(FAST, root_id="b", cpus=8)
REQUESTS = [(f"task{i}", A) for i in range(6)]


def select(*roots, history=(), policy="adaptive", requests=REQUESTS):
    return [item["root_id"] for item in assign_batch(requests, roots, policy=policy, history=history)]


def test_batch_order_history_scope_and_deterministic_ties():
    records = [ServiceTime(root, A, f"run_{i:032x}", duration)
               for i, (root, duration) in enumerate([("a", 100), ("b", 15), ("a", 100), ("b", 15)])]
    baseline = select(FAST, SLOW, policy="capacity")
    assert baseline == ["a", "a", "b"] * 2
    assert select(SLOW, FAST, history=records, policy="capacity") == baseline
    assert select(FAST, SLOW, history=records[:2]) == baseline
    assert select(SLOW, FAST, history=records) == ["b"] * 6
    assert select(FAST, SLOW, history=records, requests=[("other", B)]) == ["a"]
    assert select(FAST, SLOW, history=[replace(r, root_id="x" + r.root_id) for r in records]) == baseline
    assert assign_batch(REQUESTS, [FAST, SLOW], policy="adaptive", history=records) == [
        dict(request_id=req, capsule_id=cap, root_id="b") for req, cap in REQUESTS]
    with pytest.raises(ValueError, match="duplicate"):
        select(FAST, history=records + records[:1])
    with pytest.raises(ValueError, match="service time"):
        select(FAST, history=[replace(records[0], elapsed_ns=True)])


def test_memory_pressure_load_and_availability():
    left = replace(FAST, cpus=9, available_bytes=60)
    assert select(left, SLOW, policy="capacity")[0] == "a"
    assert select(left, SLOW)[0] == "b"
    assert select(replace(FAST, busy=0.85), SLOW)[0] == "b"
    for policy in ("capacity", "adaptive"):
        for unavailable in (replace(FAST, ready=(B,)), replace(FAST, available_bytes=0), replace(FAST, busy=1)):
            assert select(unavailable, SLOW, policy=policy) == ["b"] * 6
            with pytest.raises(ValueError, match="No available"):
                select(unavailable, policy=policy)
    with pytest.raises(ValueError, match="distinct"):
        select(FAST, FAST)
    with pytest.raises(ValueError, match="policy"):
        select(FAST, policy="other")
    with pytest.raises(ValueError, match="Duplicate"):
        select(FAST, requests=[("one", A), ("one", B)])
    with pytest.raises(analysis.AnalysisError):
        select(FAST, requests=[("bad/request", B)])


@pytest.mark.parametrize("change", [dict(busy=float("nan")), dict(busy=float("inf")), dict(busy=-0.01),
                                    dict(busy=True), dict(cpus=0), dict(cpus=2.5), dict(available_bytes=-1),
                                    dict(memory_bytes=799), dict(memory_bytes=0), dict(ready=A), dict(root_id="")])
def test_invalid_resource_measures(change):
    with pytest.raises(ValueError):
        replace(FAST, **change)


def check(sample, record, attempts):
    assert sample["run_id"] == record["run_id"] and sample["capsule_id"] == record["capsule_id"]
    assert [row["step"] for row in sample["attempts"]] == attempts
    assert all(row["elapsed_ns"] > 0 for row in sample["attempts"])
    assert sample["compute_ns"] == sum(row["elapsed_ns"] for row in sample["attempts"])
    assert sample["assets_ns"] > 0 and sample["cleanup_ns"] > 0
    assert sample["interpreter_ns"] >= sum(sample[k] for k in ("assets_ns", "compute_ns", "cleanup_ns"))
    assert not (sample.keys() - {"capsule_id", "run_id"}) & record.keys()


def test_fresh_queue_run_and_receipt_retry_do_not_change_result(local, record_property):
    accounts, _, queue, ws, cap = local
    root = data_root_id(ws.data)
    before = (ws.capsules / cap / "plan.json").read_bytes()
    other = build(ws, name="table.m49_region")
    snapshot = observe_root(ws, [cap, other, cap])
    assert snapshot.ready == (cap,) and snapshot.root_id == root
    assert ws.list(capsule=cap)["runs"] == []
    reference = ws.run(cap)
    with capture_runs() as rows:
        job = queue.submit(cap, "batch1")
        assert work_once(accounts)
        assert queue.submit(cap, "batch1")["run_id"] == job["run_id"]
        assert not work_once(accounts)
        record = ws.result(cap, job["run_id"])
    assert record == {**reference, "run_id": job["run_id"]}
    assert (ws.capsules / cap / "plan.json").read_bytes() == before
    sample, = rows
    check(sample, record, [s["id"] for s in record["steps"]])
    history = ServiceTime.from_run(root, record, sample)
    assert history.elapsed_ns == sample["interpreter_ns"]
    for bad in (reference, {**record, "retain_forms": True}, {**record, "status": "failed"}):
        with pytest.raises(ValueError):
            ServiceTime.from_run(root, bad, sample)
    assert not list((ws.base / "cache").iterdir())
    record_property("queue", json.dumps(sample))
    # Keep the byte count intact while breaking the actual registered content.
    path = blob_store._blob_path(ws.data, SHA256)
    path.chmod(0o600)
    with path.open("r+b") as f:
        f.write(b"XX")
    assert not observe_root(ws, [cap]).ready


def test_missing_asset_partial_attempt_and_resume_do_not_count_reuse(local, monkeypatch, record_property):
    _, _, _, ws, cap = local
    missing = build(ws, name="table.m49_region")
    with capture_runs() as rows:
        failed = failure("environment_failed", ws.run, missing).details["run_id"]
        check(rows[0], stored(ws, missing, failed), [])
        with monkeypatch.context() as patch:
            _fail_at(patch, 2)
            prior = failure("step_failed", ws.run, cap, "source").details["run_id"]
        with capture_runs() as nested:
            record = ws.run(cap, "resume", resume_from=prior)
            assert ws.run(cap, "resume", resume_from=prior) == record
        assert len(rows) == 2 and len(nested) == 1
    ids = [step["id"] for step in record["steps"]]
    check(rows[1], stored(ws, cap, prior), ids[:2])
    check(nested[0], record, ids[1:])
    assert record["reused_steps"] == 1
    with pytest.raises(ValueError):
        ServiceTime.from_run("a", record, nested[0])
    assert not list((ws.base / "cache").iterdir())
    record_property("fail_and_resume", json.dumps(rows + nested))


def test_delegated_dispatch_only_measures_actual_work(pair, record_property):
    out, inbox, (request, plan) = pair
    with capture_runs() as rows:
        assert inbox.submit(request, plan)["state"] == "queued"
        assert inbox.execute(request)["state"] == "succeeded"
        assert inbox.execute(request)["state"] == "succeeded"
        record = out.collect(request["run_id"], inbox.target, inbox.fetch(request))
    sample, = rows
    check(sample, record, [s["id"] for s in record["steps"]])
    record_property("delegated", json.dumps(sample))

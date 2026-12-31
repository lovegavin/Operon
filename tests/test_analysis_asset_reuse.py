"""Measure fresh assembly and verified local reuse under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import sys
from time import perf_counter_ns

import pytest

from operonsi import analysis
from operonsi.analysis_scheduling import observe_root
from operonsi.assets import blob_store, plan, saved
from operonsi.capsules import interpreter
from operonsi.capsules.timing import capture_runs
from operonsi.libraries import LibraryError, deploy_assets
from operonsi.operator_runtime_asset import FILENAME, SHA256, SIZE
from operonsi.table_data import REGION_DIGEST, REGION_FILE, REGION_SIZE
from runtime_assets import select_links, stage_runtime
from test_analysis_queue import build, failure, stored
from test_asset_file_selection import selection, SOURCE


def test_link_once_measure_reuse_then_repair_without_changing_results(selection, monkeypatch, record_property):
    data, owner, ws, access, _ = selection
    cap = build(ws, name="table.m49_region", csv="region,value\n002,3\n142,5\n142,7\n")
    doc = ws.asset_plan(access.creator(), capsule=cap)
    path = plan.publish_plan(data, doc)
    doc = saved.save_plan(data, select_links(doc), access)
    assert doc["bytes_total"] == SIZE + REGION_SIZE
    frozen = ws.capsules / cap / "plan.json"
    original = frozen.read_bytes()
    source = data / "workspaces/owner" / REGION_FILE
    runtime = stage_runtime(source.parent)
    source.write_bytes(SOURCE.read_bytes())
    assert source.stat().st_size == REGION_SIZE and runtime.name == FILENAME
    assert not observe_root(ws, [cap]).ready
    blob = data / "assets/blobs"
    events = []
    prepared = []
    prepare = interpreter._prepare

    def record_preparation(folder, metadata, data):
        env = prepare(folder, metadata, data)
        prepared.append((folder, {file.name: file.stat().st_size for file in folder.iterdir()}))
        return env

    monkeypatch.setattr(interpreter, "_prepare", record_preparation)

    def attempt(label, *, ready):
        checked = ws.assets(cap)["files"]
        assert all(row["verified"] for row in checked) == ready
        assert observe_root(ws, [cap]).ready == ((cap,) if ready else ())
        prepared.clear()
        with capture_runs() as samples:
            if ready:
                result = ws.run(cap, label)
                assert ws.run(cap, label) == result
            else:
                run = failure("environment_failed", ws.run, cap, label).details["run_id"]
                result = stored(ws, cap, run)
                assert not result["steps"] and "result" not in result
        sample, = samples
        assert sample["run_id"] == result["run_id"] and sample["capsule_id"] == cap
        assert sample["assets_ns"] > 0 and sample["cleanup_ns"] > 0
        assert bool(sample["compute_ns"]) == bool(sample["attempts"]) == ready
        assert not list((ws.base / "cache").iterdir()) and all(not folder.exists() for folder, _ in prepared)
        assert frozen.read_bytes() == original
        events.append(dict(phase=label, timing=sample, verified=[r["id"] for r in checked if r["verified"]],
                           status=result["status"], record_sha256=analysis._digest(result),
                           result_sha256=result.get("result_sha256"), error=result.get("error", {}).get("code"),
                           assembled=[files for _, files in prepared], cache_entries=0))
        return result

    def deploy(budget):
        start = perf_counter_ns()
        receipt = deploy_assets(data, plan=str(path), account=owner, budget_bytes=budget)
        elapsed = perf_counter_ns() - start
        assert not receipt["network_downloads"]
        assert all(item["mode"] == "hardlink" for item in receipt["installed"])
        assert source.samefile(blob / REGION_DIGEST) and runtime.samefile(blob / SHA256)
        assert len(list(blob.iterdir())) == 2
        assert receipt["bytes_installed"] + receipt["bytes_skipped"] == SIZE + REGION_SIZE
        return dict(elapsed_ns=elapsed, network_downloads=receipt["network_downloads"],
                    linked_bytes=receipt["bytes_installed"], reused_bytes=receipt["bytes_skipped"],
                    logical_blob_bytes=sum(f.stat().st_size for f in blob.iterdir()),
                    distinct_files=len({(f.stat().st_dev, f.stat().st_ino)
                                        for f in [source, runtime, *blob.iterdir()]}))

    attempt("empty_library", ready=False)
    initial = deploy(SIZE + REGION_SIZE)
    assert initial["linked_bytes"] == SIZE + REGION_SIZE and initial["distinct_files"] == 2
    baseline = attempt("first", ready=True)
    assert "Africa" in str(baseline["result"]) and "Asia" in str(baseline["result"])
    for i in range(3):
        repeated = deploy(0)
        assert repeated["linked_bytes"] == 0 and repeated["distinct_files"] == 2
        observed = attempt(f"repeat_{i}", ready=True)
        assert observed == {**baseline, "run_id": observed["run_id"]}
        events[-1]["deployment"] = repeated
        assert events[-1]["assembled"] == events[1]["assembled"]
    # Damage only the disposable, test-owned link. No prior record authorizes cache reuse.
    source.write_bytes(b"!" * REGION_SIZE)
    with pytest.raises(LibraryError) as damaged:
        deploy_assets(data, plan=str(path), account=owner)
    assert damaged.value.code == "asset_store_corrupt"
    attempt("corrupt_resource", ready=False)
    assert blob_store.remove_asset(data, REGION_DIGEST, force=True)["removed_blob"]
    assert source.is_file() and not (blob / REGION_DIGEST).exists()
    attempt("runtime_only", ready=False)
    source.write_bytes(SOURCE.read_bytes())
    repair = deploy(REGION_SIZE)
    assert repair["linked_bytes"] == REGION_SIZE and repair["reused_bytes"] == SIZE
    repaired = attempt("repaired", ready=True)
    assert repaired == {**baseline, "run_id": repaired["run_id"]}
    assert len({e["timing"]["run_id"] for e in events}) == len(events) == len(ws.list(capsule=cap)["runs"])
    assert ws.result(cap, baseline["run_id"]) == baseline
    record_property("asset_reuse", json.dumps(dict(platform=sys.platform, capsule=cap, initial=initial,
                    repair=repair, events=events, plan_sha256=sha256(original).hexdigest(),
                    manual_actions_measured=False, network_download_tested=False, acceptance=False)))

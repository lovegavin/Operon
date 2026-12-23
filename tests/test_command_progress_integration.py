"""Real asset observations and durable queue states for docs/protocol/capsule-run.md."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from operon import analysis, command_tasks
from operon.accounts import Accounts
from operon.analysis_queue import LocalQueue, work_once
from operon.assets import resolver
from operon.capsules import interpreter
from operon.libraries import deploy_assets
from test_analysis_delegation import pair


@pytest.mark.parametrize("outcome", ["succeeded", "failed", "cancelled"])
def test_run_progress_is_visible_to_a_reopened_client(tmp_path, monkeypatch, outcome):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    account = accounts.create("alice")["account"]
    queue = LocalQueue(accounts, account)
    workspace = queue.workspace
    example = analysis.discover()["example"]
    revision = workspace.save(json.dumps(example["graph"]))["revision"]
    csv = "group,value\nA,2\nA," + ("invalid" if outcome == "failed" else "8")
    capsule = workspace.build(revision, json.dumps({"csv": csv}))["capsule_id"]
    plan = workspace.capsules / capsule / "plan.json"
    original = plan.read_bytes()
    queued = queue.submit(capsule, "request")
    run = queued["run_id"]
    observer = LocalQueue(Accounts(accounts.data_root, accounts.secrets_root), account)
    assert observer.status(run) == queued == {"capsule_id": capsule, "run_id": run, "state": "queued"}

    # Hold only the first step's boundary so every read observes a known state.
    entered, proceed = Event(), Event()
    execute = interpreter._run
    calls = []

    def observed(*args):
        calls.append(len(calls) + 1)
        if len(calls) == 1:
            entered.set()
            assert proceed.wait(15)
        return execute(*args)

    monkeypatch.setattr(interpreter, "_run", observed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(work_once, accounts)
        try:
            assert entered.wait(15)
            assert observer.status(run)["state"] == "started"
            assert observer.jobs()["jobs"] == [{**queued, "state": "started"}]
            if outcome == "cancelled":
                assert observer.cancel(run)["state"] == "cancel_requested"
        finally:
            proceed.set()
        assert worker.result(timeout=20)
    final = {**queued, "state": outcome}
    assert observer.submit(capsule, "request") == final == observer.status(run)
    assert observer.jobs() == {"jobs": [final]}
    record = json.loads((plan.parent / "runs" / (run + ".json")).read_bytes())["record"]
    assert len(record["steps"]) == len(calls) == (3 if outcome == "succeeded" else 1)
    if outcome == "succeeded":
        assert workspace.result(capsule, run) == record
        assert record["result"]["groups"] == [{"group": "A", "count": 2, "sum": 10, "mean": 5}]
    else:
        assert "result" not in record
        with pytest.raises(analysis.AnalysisError) as caught:
            workspace.export(capsule, run)
        assert caught.value.code == ("cancelled" if outcome == "cancelled" else "step_failed")
        assert record["steps"][0]["status"] == ("succeeded" if outcome == "cancelled" else "failed")
    assert plan.read_bytes() == original
    assert not list((workspace.base / "cache").iterdir())
    assert not work_once(accounts)


def test_real_asset_progress_reaches_only_the_executing_task(tmp_path):
    data = tmp_path / "data"
    folder = data / "workspaces" / "alice"
    folder.mkdir(parents=True)
    entries = []
    for name in ("rows", "labels"):
        (folder / name).write_bytes(name.encode())
        entries.append({"id": name, "kind": "file", "mount": name, "required": True,
                        "selector": {"path_hint": name}})
    plan = resolver.resolve(data, {"schema": "asset-requirements/1", "requirements": entries}, "alice")
    path = resolver.save_plan(data, plan)
    assert not plan["unresolved"]
    task = command_tasks.create(data, command="library-installer.deploy-assets", kind="asset-plan", account="alice")
    unrelated = command_tasks.create(data, command="library-installer.deploy-assets", kind="asset-plan", account="bob")
    task_id = task["task_id"]
    command_tasks.update(data, task_id, state="running")
    observed = []

    def progress(event):
        command_tasks.progress_from_environment(data, event)
        steps = command_tasks.read(data, task_id)["steps"]
        observed.append((event["phase"], event["id"], steps[-1]["status"]))

    with command_tasks.task_scope(task_id):
        result = deploy_assets(data, plan=str(path), mode="copy", on_progress=progress)
    names = [item["id"] for item in result["installed"]]
    assert sorted(names) == ["labels", "rows"]
    assert observed == [(phase, name, state) for name in names
                        for phase, state in (("entry_start", "running"), ("entry_done", "succeeded"))]
    steps = command_tasks.read(data, task_id)["steps"]
    assert [step["key"] for step in steps] == ["asset:" + name for name in names]
    assert all(step["started_at"] and step["finished_at"] and step["duration_ms"] >= 0 for step in steps)
    assert command_tasks.read(data, unrelated["task_id"]) == unrelated


def test_concurrent_handoffs_keep_the_same_plan_and_separate_run_caches(pair, monkeypatch):
    outbox, peer, (first, plan) = pair
    capsule = first["capsule_id"]
    second_id = outbox.prepare(capsule, peer.target)
    second, same_plan = outbox.submission(second_id, peer.target)
    assert plan == same_plan and second_id != first["run_id"]
    for request in (first, second):
        assert peer.submit(request, plan)["state"] == "queued"
    directory = peer.directory / "capsules" / capsule
    original = (directory / "plan.json").read_bytes()
    cache = peer.directory / "cache"
    entered, release = Event(), Event()
    execute = interpreter._run

    def pause(*args):
        if not entered.is_set():
            entered.set()
            assert release.wait(20)
        return execute(*args)

    monkeypatch.setattr(interpreter, "_run", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        working = pool.submit(peer.execute, first)
        try:
            assert entered.wait(10)
            assert peer.status(first)["state"] == "started"
            first_cache = cache / first["run_id"]
            original_files = list(first_cache.rglob("*"))
            assert original_files
            assert peer.execute(second)["state"] == "succeeded"
            assert all(p.exists() for p in original_files)
            assert not (cache / second_id).exists()
            assert peer.status(first)["state"] == "started"
        finally:
            release.set()
        assert working.result(timeout=20)["state"] == "succeeded"
    assert not list(cache.iterdir())
    assert (directory / "plan.json").read_bytes() == original
    records = [outbox.collect(req["run_id"], peer.target, peer.fetch(req)) for req in (first, second)]
    assert [record["run_id"] for record in records] == [first["run_id"], second_id]
    assert records[0]["result"] == records[1]["result"]
    assert records[0]["result_sha256"] == records[1]["result_sha256"]

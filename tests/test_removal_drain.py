"""Offline work recovery between the service and removal leases in docs/protocol/identity.md."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Event

import pytest

from operonsi import analysis, analysis_queue, command_tasks
from operonsi.accounts import Accounts
from operonsi.analysis_queue import LocalQueue
from operonsi.capsules import interpreter
from operonsi.engine.fs import try_file_lease
from operonsi.host_service import service_lock
from operonsi.removal_drain import drain
from runtime_assets import install
from test_analysis_queue import build, local
from test_root_removal import deployed


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for name in ("OPERONSI_ROOT", "OPERONSI_DATA", "OPERONSI_SECRETS",
                 "OPERONSI_SMTP_HOST", "OPERONSI_MAIL_DOMAINS"):
        monkeypatch.delenv(name, raising=False)


def test_no_tasks_and_busy_worker_before_publication(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    assert drain(tmp_path)
    assert not list(data.iterdir())
    queue = data / "analysis-queue"
    queue.mkdir()
    with try_file_lease(queue / "worker.lock") as held:
        assert held and not drain(tmp_path)
    assert drain(tmp_path)


def test_dispatcher_false_after_lease_race_does_not_authorize_removal(local, monkeypatch):
    accounts, _, _, _, _ = local
    root = accounts.execution_root
    directory = root / "data/analysis-queue"
    directory.mkdir(exist_ok=True)
    with ExitStack() as worker:
        def competing_dispatcher(current):
            assert current.execution_root == root
            assert worker.enter_context(analysis._worker_lease(directory))
            return False

        monkeypatch.setattr(analysis_queue, "work_once", competing_dispatcher)
        assert not drain(root)


def test_offline_after_normal_stop_drains_before_removal_and_rechecks_service_lease(deployed, monkeypatch):
    from fastapi.testclient import TestClient
    from operonsi import root_removal, removal_cleanup
    from unittest.mock import Mock
    from src.web.v0 import create_app

    folder, clock = deployed
    root = folder / "workspace"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap("owner")
    user = accounts.create("alice")["account"]
    queue = LocalQueue(accounts, user)
    install(accounts.data_root)
    capsule = build(queue.workspace)
    plan = root_removal.control(folder, "schedule")
    directory = accounts.data_root / "analysis-queue"
    directory.mkdir(exist_ok=True)
    with analysis._worker_lease(directory) as held:
        assert held
        with TestClient(create_app(root)):
            run = queue.submit(capsule, "accepted")["run_id"]
        assert queue.status(run)["state"] == "queued"
        clock[0] = plan["deadline"]
        root_removal.control(folder, "check", plan["id"])
        assert root_removal.control(folder, "status") == plan
        root_removal.scheduler.unregister.assert_not_called()
    original = interpreter._run
    steps = []

    def inspect_lease(*args, **kwargs):
        with service_lock(root) as free:
            assert not free
        steps.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(interpreter, "_run", inspect_lease)
    remove = Mock()
    monkeypatch.setattr(removal_cleanup, "remove", remove)
    monkeypatch.setattr(root_removal.scheduler, "cleanup_registration", Mock(), raising=False)
    root_removal.control(folder, "check", plan["id"])
    assert steps and queue.status(run)["state"] == "succeeded"
    remove.assert_called_once()
    location, request, snapshots = remove.call_args.args
    assert location == folder and request == dict(plan, state="removing")
    tree = snapshots[root / "data"][1]["analysis"][1][queue.base.name][1]
    published = tree["capsules"][1][capsule][1]["runs"][1]
    assert run + ".json" in published
    root_removal.scheduler.unregister.assert_not_called()
    root_removal.scheduler.cleanup_registration.assert_not_called()


@pytest.mark.parametrize("change", ["disabled", "reset", "recreated", "deleted", "upgraded"])
def test_account_change_cannot_dispatch_or_reassign_work(local, monkeypatch, change):
    accounts, _, queue, _, capsule = local
    run = queue.submit(capsule, "before-change")["run_id"]
    monkeypatch.setattr(interpreter, "execute", lambda *a, **k: pytest.fail("wrong creation"))
    if change in ("recreated", "deleted", "upgraded"):
        accounts.delete("alice")
        if change == "upgraded":
            document = accounts._load_accounts()
            document.pop("retired_queues")
            accounts._save_accounts(document)
        if change != "deleted":
            fresh = LocalQueue(accounts, accounts.create("alice")["account"])
            assert fresh.base != queue.base
        assert drain(accounts.execution_root)
        assert drain(accounts.execution_root)
        if change != "deleted":
            assert fresh.jobs() == {"jobs": []}
            from operonsi.capsules import receipts
            assert receipts.listing(fresh.workspace)["items"] == []
        result = queue.workspace.capsules / capsule / "runs" / (run + ".json")
        assert analysis._read(result)["record"]["error"]["code"] == "cancelled"
        assert not list((queue.base / "pending").iterdir())
    else:
        getattr(accounts, "disable" if change == "disabled" else "reset")("alice")
        assert drain(accounts.execution_root)
        if change == "disabled":
            accounts.enable("alice")
        assert queue.status(run)["state"] == "cancelled"


@pytest.mark.parametrize("broken", ["unknown", "scope", "started", "cache", "index"])
def test_unconfirmed_retired_work_still_blocks_removal(local, monkeypatch, broken):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, "retired")["run_id"]
    job, = (ws.base / "requests").iterdir()
    if broken == "started":
        assert queue._claim(queue._lookup(run)) == "start"
    elif broken == "cache":
        (ws.base / "cache" / run).mkdir(parents=True)
    elif broken == "index":
        (ws.base / "queue" / (run + ".json")).unlink()
    accounts.delete("alice")
    if broken in ("unknown", "scope"):
        document = accounts._load_accounts()
        if broken == "unknown":
            document.pop("retired_queues")
        else:
            document["retired_queues"][ws.base.name] = "0" * 64
        accounts._save_accounts(document)
    monkeypatch.setattr(interpreter, "execute", lambda *a, **k: pytest.fail("retired account"))
    assert not drain(accounts.execution_root)
    assert (ws.base / "pending" / job.name).exists()
    assert not (ws.capsules / capsule / "runs").exists()


def test_deletion_waits_for_admission_without_changing_the_existing_workspace(local, monkeypatch):
    from operonsi.engine.fs import FileLock
    from test_analysis_queue import snapshot

    accounts, _, queue, ws, capsule = local
    publishing, deleting, release = Event(), Event(), Event()
    publish = analysis_queue._publish
    enter = FileLock.__enter__

    def pause(path, document):
        if path.name == "queue.json":
            publishing.set()
            assert release.wait(20)
        return publish(path, document)

    def observe(lock):
        if publishing.is_set() and lock.path == ws.storage.lock.path:
            deleting.set()
        return enter(lock)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as workers:
        patch.setattr(analysis_queue, "_publish", pause)
        patch.setattr(FileLock, "__enter__", observe)
        submission = workers.submit(queue.submit, capsule, "overlap")
        try:
            assert publishing.wait(10)
            deletion = workers.submit(accounts.delete, "alice")
            assert deleting.wait(10)
            assert not deletion.done()
        finally:
            release.set()
        run = submission.result(timeout=10)["run_id"]
        deletion.result(timeout=10)
    before = snapshot(ws.base)
    successor = LocalQueue(accounts, accounts.create("alice")["account"])
    assert successor.jobs() == {"jobs": []}
    assert not analysis_queue.work_once(accounts)
    assert snapshot(ws.base) == before
    assert drain(accounts.execution_root)
    record = analysis._read(ws.capsules / capsule / "runs" / (run + ".json"))["record"]
    assert record["error"]["code"] == "cancelled"


def test_retirement_uses_the_root_identity_committed_during_first_admission(local, monkeypatch):
    from threading import current_thread
    from operonsi.engine.fs import FileLock

    accounts, _, queue, ws, capsule = local
    original, waiting = ws._stored_scope(), Event()
    main, enter = current_thread(), FileLock.__enter__

    def observe(lock):
        if current_thread() is not main and lock.path == ws.storage.lock.path:
            waiting.set()
        return enter(lock)

    monkeypatch.setattr(FileLock, "__enter__", observe)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with ws.storage.lock:
            deletion = pool.submit(accounts.delete, "alice")
            assert waiting.wait(10)
            run = queue.submit(capsule, "first")["run_id"]
        deletion.result(timeout=10)
    assert original != ws._stored_scope()
    assert accounts._load_accounts()["retired_queues"] == {ws.base.name: ws._stored_scope()}
    assert drain(accounts.execution_root)
    record = analysis._read(ws.capsules / capsule / "runs" / (run + ".json"))["record"]
    assert record["error"]["code"] == "cancelled" and record["steps"] == []


def test_retired_cancellation_can_retry_without_reassigning_or_replaying(local, monkeypatch):
    accounts, _, old, ws, capsule = local
    run = old.submit(capsule, "retired")["run_id"]
    accounts.delete("alice")
    second = LocalQueue(accounts, accounts.create("alice")["account"])
    assert build(second.workspace) == capsule
    other = second.submit(capsule, "retired")["run_id"]
    accounts.delete("alice")
    successor = LocalQueue(accounts, accounts.create("alice")["account"])
    publish = analysis._publish

    def interrupted(path, obj):
        publish(path, obj)
        if path.name == run + ".json":
            raise OSError("lost acknowledgement")

    monkeypatch.setattr(interpreter, "execute", lambda *a, **k: pytest.fail("retired account"))
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "_publish", interrupted)
        assert not drain(accounts.execution_root)
    result = ws.capsules / capsule / "runs" / (run + ".json")
    before = result.read_bytes(), result.stat().st_mtime_ns
    assert drain(accounts.execution_root)
    assert (result.read_bytes(), result.stat().st_mtime_ns) == before
    assert analysis._read(result)["record"]["error"]["code"] == "cancelled"
    finished = second.workspace.capsules / capsule / "runs" / (other + ".json")
    assert analysis._read(finished)["record"]["error"]["code"] == "cancelled"
    assert successor.jobs() == {"jobs": []}


@pytest.mark.parametrize("request_id", [None, "synchronous"])
def test_live_and_broken_sync_worker(local, request_id, monkeypatch):
    accounts, _, _, ws, capsule = local
    entered, release = Event(), Event()

    def interrupted(*args, **kwargs):
        entered.set()
        assert release.wait(20)
        raise RuntimeError("interrupted after claim")

    monkeypatch.setattr(analysis.Workspace, "_execute", interrupted)
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(ws.run, capsule, request_id)
        try:
            assert entered.wait(10)
            assert not drain(accounts.execution_root)
        finally:
            release.set()
        with pytest.raises(RuntimeError, match="interrupted after claim"):
            job.result(timeout=10)
    marker, = (ws.base / "running").glob("*.json")
    run = analysis._read(marker)["run_id"]
    assert drain(accounts.execution_root)
    assert not marker.exists()
    result = ws.result(capsule, run, include_failed=True)["record"]
    assert result["status"] == "failed" and not result["steps"]


@pytest.mark.parametrize("broken", ["pending", "index", "ticket", "claim", "worker", "lost"])
def test_missing_or_inconsistent_binding_is_not_empty(local, broken, monkeypatch):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, "interrupted")["run_id"]
    job, = (ws.base / "requests").iterdir()
    if broken == "pending":
        (ws.base / "pending" / job.name).unlink()
    elif broken == "index":
        (ws.base / "queue" / (run + ".json")).unlink()
    elif broken == "ticket":
        (job / "queue.json").write_text("{}")
    elif broken == "claim":
        (job / "claim.json").write_text("{}")
    elif broken == "lost":
        (job / "queue.json").unlink()
        (ws.base / "pending" / job.name).unlink()
    else:
        with try_file_lease(job / "worker.lock", create=False) as held:
            assert held and not drain(accounts.execution_root)
        return
    monkeypatch.setattr(interpreter, "execute", lambda *a, **k: pytest.fail("invalid binding"))
    assert not drain(accounts.execution_root)
    assert not (ws.capsules / capsule / "runs").exists()


@pytest.mark.parametrize("broken", ["index", "revision", "sync_claim", "sync_binding"])
def test_terminal_evidence_must_agree_with_request(local, broken):
    accounts, _, queue, ws, capsule = local
    if broken.startswith("sync"):
        run = ws.run(capsule, "sync")["run_id"]
        if broken == "sync_claim":
            path, = (ws.base / "requests").glob("*/claim.json")
            path.unlink()
        else:
            path = ws.base / "sync" / run
            path.write_bytes(analysis._encode(dict(analysis._read(path), sha256="0" * 64)))
    else:
        run = queue.submit(capsule, "terminal")["run_id"]
        queue.cancel(run)
        if broken == "index":
            (ws.base / "queue" / (run + ".json")).unlink()
        else:
            result = ws.capsules / capsule / "runs" / (run + ".json")
            record = dict(analysis._read(result)["record"], revision="0" * 64)
            result.write_bytes(analysis._encode({"record": record, "sha256": analysis._digest(record)}))
    assert not drain(accounts.execution_root)


def test_retries_publication_without_repeating_execution(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, "before-stop")["run_id"]
    publish = analysis_queue._publish

    def fail_result(path, obj):
        if path.name == run + ".json":
            raise OSError("storage unavailable")
        return publish(path, obj)

    with monkeypatch.context() as patch:
        patch.setattr(analysis_queue, "_publish", fail_result)
        assert not drain(accounts.execution_root)
        assert queue.status(run)["state"] == "started"
    monkeypatch.setattr(interpreter, "execute", lambda *a, **k: pytest.fail("duplicate execution"))
    assert drain(accounts.execution_root)
    assert ws.result(capsule, run)["status"] == "succeeded"
    assert drain(accounts.execution_root)


def test_unresolved_legacy_tasks_and_deployment_recovery(tmp_path):
    data = tmp_path / "data"
    task = command_tasks.create(data, command="example", kind="local")
    assert not drain(tmp_path)
    command_tasks.update(data, task["task_id"], state="failed")
    assert drain(tmp_path)
    request = command_tasks.DeploymentRequest("alice", "creation", "a" * 32)
    with ExitStack() as worker:
        row, created = request.submit(data, "material", {"plan_id": "a" * 64, "content_sha256": "b" * 64}, worker)
        assert created and not drain(tmp_path)
    assert drain(tmp_path)
    assert command_tasks.read(data, row["task_id"])["state"] == "interrupted"


def test_abandoned_local_mailbox_is_reconciled_without_calling_handlers(tmp_path):
    from test_mailbox import make_mailbox, submit, MODULE, VERSION

    mailbox = make_mailbox(tmp_path)
    submit(mailbox)
    assert not drain(tmp_path)
    with mailbox.executing(MODULE, VERSION) as (envelope, worker):
        assert envelope and worker and not drain(tmp_path)
    assert drain(tmp_path)
    assert mailbox.list_all("done") == [envelope]

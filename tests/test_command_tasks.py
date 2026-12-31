"""Focused tests for durable, executor-observed task timelines."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from threading import Barrier

from operonsi import command_tasks


def _task(tmp_path):
    return command_tasks.create(
        tmp_path, command="run run --capsule cap1", kind="run", account="alice"
    )


def test_polling_task_and_receipt_during_progress_keeps_one_visible_record(tmp_path):
    task_id = _task(tmp_path)["task_id"]
    command_tasks.update(tmp_path, task_id, receipt_id="receipt", state="running")
    gate = Barrier(2, timeout=10)

    def update():
        gate.wait()
        for index in range(100):
            assert command_tasks.update(tmp_path, task_id, progress=index) is not None

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(update)
        gate.wait()
        for _ in range(100):
            assert command_tasks.read(tmp_path, task_id)["account"] == "alice"
            listed, = command_tasks.list_tasks(tmp_path, account="alice")
            assert listed["task_id"] == task_id
            assert command_tasks.find_by_receipt(tmp_path, "receipt")["task_id"] == task_id
        pending.result(timeout=15)
    assert command_tasks.read(tmp_path, task_id)["progress"] == 99


def test_progress_events_are_ordered_idempotent_and_durable(tmp_path):
    task = _task(tmp_path)
    task_id = task["task_id"]
    command_tasks.update(tmp_path, task_id, state="running")
    command_tasks.progress_event(tmp_path, task_id, {
        "phase": "run_start", "run_id": "run1", "total": 2,
    })
    step = {"phase": "run_step_start", "index": 1, "total": 2, "label": "align", "detail": "lib.align 1.0"}
    command_tasks.progress_event(tmp_path, task_id, step)
    command_tasks.progress_event(tmp_path, task_id, step)
    command_tasks.progress_event(tmp_path, task_id, {"phase": "run_step_done", "index": 1, "status": "succeeded"})
    command_tasks.progress_event(tmp_path, task_id, {"phase": "run_done", "run_id": "run1", "status": "succeeded"})

    doc = command_tasks.read(tmp_path, task_id)
    assert [(item["key"], item["status"]) for item in doc["steps"]] == [
        ("run:prepare", "succeeded"), ("run:1", "succeeded")
    ]
    assert [item["index"] for item in doc["steps"]] == [1, 2]
    assert all(item["started_at"] and item["finished_at"] for item in doc["steps"])
    assert doc["steps"][0]["detail"] == "运行已结束 · run1"


def test_failed_work_does_not_claim_success(tmp_path):
    task = _task(tmp_path)
    task_id = task["task_id"]
    command_tasks.progress_event(tmp_path, task_id, {"phase": "run_start", "run_id": "r", "total": 1})
    command_tasks.progress_event(tmp_path, task_id, {"phase": "run_step_start", "index": 1, "total": 1, "label": "boom"})
    command_tasks.progress_event(tmp_path, task_id, {"phase": "run_step_done", "index": 1, "status": "failed", "detail": "slot exploded"})
    command_tasks.progress_event(tmp_path, task_id, {"phase": "run_done", "run_id": "r", "status": "failed"})
    doc = command_tasks.read(tmp_path, task_id)
    assert [item["status"] for item in doc["steps"]] == ["failed", "failed"]
    assert doc["steps"][1]["detail"] == "slot exploded"


def test_asset_and_build_progress_are_real_events_not_template_ticks(tmp_path):
    task = _task(tmp_path)
    task_id = task["task_id"]
    command_tasks.progress_event(tmp_path, task_id, {
        "phase": "entry_start", "id": "input.csv", "index": 1, "total": 2,
    })
    command_tasks.progress_event(tmp_path, task_id, {
        "phase": "entry_done", "id": "input.csv", "status": "skipped",
    })
    command_tasks.progress_event(tmp_path, task_id, {
        "phase": "build_step", "index": 1, "total": 1, "label": "align", "detail": "fake-lib / align 1.0.0",
    })
    command_tasks.progress_event(tmp_path, task_id, {
        "phase": "build_phase", "key": "store", "status": "succeeded", "detail": "cap1",
    })
    doc = command_tasks.read(tmp_path, task_id)
    assert [(item["key"], item["status"]) for item in doc["steps"]] == [
        ("asset:input.csv", "succeeded"),
        ("build:1", "succeeded"),
        ("build:store", "succeeded"),
    ]
    assert doc["steps"][0]["detail"].startswith("skipped · input.csv")


def test_missing_task_and_bad_event_are_ignored(tmp_path, monkeypatch):
    assert command_tasks.progress_event(tmp_path, "task1_0000000000000000", {"phase": "run_done"}) is None
    monkeypatch.delenv("OPERONSI_COMMAND_TASK_ID", raising=False)
    assert command_tasks.progress_from_environment(tmp_path, {"phase": "run_done"}) is None
    task = _task(tmp_path)
    command_tasks.progress_event(tmp_path, task["task_id"], "not-an-event")
    assert command_tasks.read(tmp_path, task["task_id"])["steps"] == []



def test_mirror_remote_steps_reconciles_terminal_task_in_place(tmp_path):
    task = _task(tmp_path)
    task_id = task["task_id"]
    command_tasks.update(tmp_path, task_id, state="succeeded", steps=[
        {"index": 1, "key": "queued", "status": "succeeded"},
        {"index": 2, "key": "execute", "status": "succeeded"},
        {"index": 3, "key": "remote:execute", "status": "running"},
        {"index": 4, "key": "remote:run:prepare", "status": "running"},
        {"index": 5, "key": "receipt", "status": "succeeded"},
        {"index": 6, "key": "done", "status": "succeeded"},
    ])
    remote = [
        {"index": 1, "key": "execute", "status": "succeeded"},
        {"index": 2, "key": "run:prepare", "status": "succeeded"},
        {"index": 3, "key": "run:1", "status": "succeeded"},
        {"index": 4, "key": "run:2", "status": "succeeded"},
    ]
    assert command_tasks.mirror_remote_steps(tmp_path, task_id, remote) is False
    assert command_tasks.mirror_remote_steps(tmp_path, task_id, remote, allow_terminal=True) is True
    document = command_tasks.read(tmp_path, task_id)
    assert [(item["key"], item["status"]) for item in document["steps"]] == [
        ("queued", "succeeded"), ("execute", "succeeded"), ("remote:execute", "succeeded"),
        ("remote:run:prepare", "succeeded"), ("remote:run:1", "succeeded"), ("remote:run:2", "succeeded"),
        ("receipt", "succeeded"), ("done", "succeeded"),
    ]
    assert [item["index"] for item in document["steps"]] == [1, 2, 3, 4, 5, 6, 7, 8]


def test_real_progress_is_always_visible_to_another_process(tmp_path, record_property):
    task = _task(tmp_path)
    task_id = task["task_id"]
    command_tasks.update(tmp_path, task_id, state="running", receipt_id="receipt")
    program = """
from operonsi import command_tasks as tasks
import json, sys
root, key = sys.argv[1:]
assert tasks.read(root, key)["state"] == "running"
print("ready", flush=True)
assert sys.stdin.readline().strip() == "start"
assert tasks.read(root, key)["progress"] == 0
print("polling", flush=True)
lost, progress = 0, []
for i in range(350):
    if i == 175:
        print("half", flush=True)
        assert sys.stdin.readline().strip() == "resume"
        assert tasks.read(root, key)["progress"] == 125
        print("observed", flush=True)
    item = tasks.read(root, key)
    if item is None:
        lost += 1
    else:
        assert item["account"] == "alice"
        progress.append(item.get("progress", -1))
    if not tasks.list_tasks(root, account="alice"):
        lost += 1
    if not tasks.find_by_receipt(root, "receipt"):
        lost += 1
assert progress == sorted(progress)
print(json.dumps([lost, len(progress)]))
"""
    from contextlib import ExitStack

    with ExitStack() as stack:
        readers = [stack.enter_context(subprocess.Popen(
            [sys.executable, "-B", "-c", program, str(tmp_path), task_id],
            cwd=Path(__file__).resolve().parents[1],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )) for _ in range(3)]
        try:
            for child in readers:
                assert child.stdout.readline().strip() == b"ready"
            assert command_tasks.update(tmp_path, task_id, progress=0)
            for child in readers:
                child.stdin.write(b"start\n")
                child.stdin.flush()
            for child in readers:
                assert child.stdout.readline().strip() == b"polling"
            for index in range(1, 126):
                assert command_tasks.update(tmp_path, task_id, progress=index)
            for child in readers:
                assert child.stdout.readline().strip() == b"half"
                child.stdin.write(b"resume\n")
                child.stdin.flush()
                assert child.stdout.readline().strip() == b"observed"
            for index in range(126, 250):
                assert command_tasks.update(tmp_path, task_id, progress=index)
            totals = []
            for child in readers:
                output, error = child.communicate(timeout=30)
                assert child.returncode == 0, error.decode(errors="replace")[-300:]
                totals.append(json.loads(output))
        finally:
            for child in readers:
                if child.poll() is None:
                    child.kill()
    assert totals == [[0, 350]] * len(readers)
    assert command_tasks.read(tmp_path, task_id)["progress"] == 249
    record_property("concurrent_poll", json.dumps(totals))


def test_task_show_never_reports_an_io_error_as_a_missing_task(tmp_path, monkeypatch):
    from test_web_tasks import _client_and_accounts, _headers

    client, accounts = _client_and_accounts(tmp_path)
    auth = _headers(client, "owner", "owner-pass-1")
    task = _task(accounts.data_root)
    key = task["task_id"]
    address = "/api/tasks/" + key
    assert client.get(address, headers=auth).status_code == 200
    original = Path.read_text

    def blocked(path, *args, **kwargs):
        if path == command_tasks._file(accounts.data_root, key):
            raise PermissionError("private-file-name")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", blocked)
        reply = client.get(address, headers=auth)
        assert reply.status_code == 503 and reply.json()["error"]["code"] == "task_unavailable"
        assert "private-file-name" not in reply.text
    assert client.get(address, headers=auth).json()["task"] == task
    assert client.get("/api/tasks/task1_0000000000000000", headers=auth).status_code == 404


def test_task_file_identity_must_match_the_requested_id(tmp_path):
    task, other = _task(tmp_path), _task(tmp_path)
    path = command_tasks._file(tmp_path, task["task_id"])
    path.write_text(json.dumps(other), encoding="utf-8")
    assert command_tasks.read(tmp_path, task["task_id"]) is None
    assert command_tasks.list_tasks(tmp_path) == [other]

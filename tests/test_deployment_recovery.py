"""A stopped Studio process never silently restarts an administrator deployment."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from fastapi.testclient import TestClient
import pytest

from operonsi import command_tasks
from operonsi.accounts import DEPLOY_ASSETS
from operonsi.receipts import ReceiptStore
from src.web.v0 import create_app
from test_deployment_requests import approve, lookup, material, submit
from test_workspace_materials import site


_STOP = """
import json, sys, time
from pathlib import Path
from fastapi.testclient import TestClient
from operonsi import command_tasks
from operonsi.accounts import DEPLOY_ASSETS
from operonsi.receipts import ReceiptStore
from src.web.v0 import commands, create_app

root, point, marker = sys.argv[1:]
def stop():
    Path(marker).touch()
    time.sleep(120)

if point == 'queued':
    update = command_tasks.update
    def pending(*args, **kwargs):
        if kwargs.get('state') == 'running':
            stop()
        return update(*args, **kwargs)
    command_tasks.update = pending
elif point == 'running':
    run = commands.execute
    def paused(*args, **kwargs):
        stop()
        return run(*args, **kwargs)
    commands.execute = paused
else:
    write = ReceiptStore.write
    def delay(store, **options):
        if options['command'] != DEPLOY_ASSETS:
            return write(store, **options)
        if point == 'linked':
            stop()
        result = write(store, **options)
        stop()
        return result
    ReceiptStore.write = delay

auth, request = json.loads(sys.stdin.readline())
with TestClient(create_app(Path(root))) as client:
    reply = client.post('/api/tasks', headers=auth, json=request)
    assert reply.status_code == 200 and reply.json()['ok']
    time.sleep(120)
"""


@contextmanager
def stopped_worker(root, point, auth, request):
    marker = root / "paused"
    with subprocess.Popen(
        [sys.executable, "-B", "-c", _STOP, str(root), point, str(marker)],
        cwd=Path(__file__).resolve().parents[1],
        env={k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")},
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as worker:
        try:
            worker.stdin.write(json.dumps([auth, request]).encode() + b"\n")
            worker.stdin.close()
            deadline = time.monotonic() + 30
            while not marker.is_file():
                assert worker.poll() is None and time.monotonic() < deadline
                time.sleep(.025)
            yield worker
        finally:
            if worker.poll() is None:
                worker.kill()
            worker.wait(timeout=15)


@pytest.mark.parametrize("point", ["queued", "running", "linked", "sealed", "failed", "damaged"])
def test_restarting_one_gateway_cannot_take_over_live_or_repeat_dead_worker(site, tmp_path, point, record_property):
    accounts, client, _ = site
    auth, request, doc, source = material(site)
    signed = approve(site, request, auth)
    data = accounts.data_root
    runtime, mapping = doc["entries"]
    target = data / "assets/blobs" / mapping["sha256"]
    runtime_target = data / "assets/blobs" / runtime["sha256"]
    path = Path(request["args"]["plan"])
    if point == "failed":
        source.write_bytes(b"changed")
    store = ReceiptStore(data)
    active = "queued" if point == "queued" else "running"
    linked = point in {"linked", "sealed", "damaged"}
    with stopped_worker(tmp_path, point, auth, signed) as child:
        first, = lookup(client, auth)
        task_id = first["task_id"]
        assert first["state"] == active
        assert target.exists() == linked and (not linked or target.samefile(source))
        # While publication is pending, the visible task is the single record.
        pending, = client.get("/api/receipts", headers=auth).raise_for_status().json()["items"]
        assert pending["task_id"] == task_id and pending["live"] and pending["state"] == active
        with TestClient(create_app(tmp_path)) as concurrent:
            other, = lookup(concurrent, auth)
            assert child.poll() is None
            assert other == first and submit(concurrent, auth, signed) == first
        assert lookup(client, auth) == [first]
    assert child.returncode != 0
    original = [r for r in store.list() if r["command"] == DEPLOY_ASSETS]
    assert len(original) == int(point in {"sealed", "failed", "damaged"})
    if point == "damaged":
        receipt, = original
        filename = store.root / "library-installer" / (receipt["receipt_id"] + ".json")
        filename.write_text(json.dumps({**receipt, "artifacts": []}), encoding="utf-8")
    before = {p: p.read_bytes() for p in store.root.rglob("*.json")}
    approved = path.read_bytes()
    with TestClient(create_app(tmp_path)) as after:
        found, = lookup(after, auth)
        assert found["task_id"] == task_id
        expected = {"sealed": "succeeded", "failed": "failed"}.get(point, "interrupted")
        assert found["state"] == expected and found["finished_at"]
        assert all(step["status"] != "running" for step in found["steps"])
        if expected == "interrupted":
            assert found["error"]["code"] == "task_interrupted" and not found["receipt_id"]
            assert found["result"] is None
        else:
            assert found["receipt_id"] == original[0]["receipt_id"]
            if expected == "failed":
                assert found["error"]["code"] == original[0]["error"]["code"]
            else:
                assert original[0]["artifacts"][0]["mode"] == "hardlink"
        address = "/api/receipts/live:" + task_id
        detail = after.get(address, headers=auth).raise_for_status().json()
        assert detail["state"] == expected and detail["task_id"] == task_id
        assert bool(detail.get("live")) == (expected == "interrupted")
        assert submit(after, auth, signed) == found
    with TestClient(create_app(tmp_path)) as again:
        assert lookup(again, auth) == [found]
        assert again.get("/api/tasks/" + task_id, headers=auth).json()["task"] == found
    assert {p: p.read_bytes() for p in store.root.rglob("*.json")} == before
    assert target.exists() == runtime_target.exists() == linked and (not linked or target.samefile(source))
    assert path.read_bytes() == approved
    record_property("deployment_loss_" + point, json.dumps({
        "point": point, "active": active, "task": task_id, "linked": linked,
        "state": expected, "receipt": found["receipt_id"], "ledger_files": len(before),
        "ledger_unchanged": True, "restarts": 2, "status": [step["status"] for step in found["steps"]],
    }))


def test_surviving_server_reconciles_after_other_gateway_exit(site, tmp_path):
    accounts, client, _ = site
    auth, request, _, _ = material(site)
    signed = approve(site, request, auth)
    with stopped_worker(tmp_path, "running", auth, signed):
        task, = lookup(client, auth)
        assert task["state"] == "running"
    until = time.monotonic() + 15
    while time.monotonic() < until:
        current, = lookup(client, auth)
        if current["state"] == "interrupted":
            break
        time.sleep(.2)
    assert current["task_id"] == task["task_id"] and current["state"] == "interrupted"
    assert not ReceiptStore(accounts.data_root).list()
    assert submit(client, auth, signed) == current


def test_missing_task_file_cannot_release_a_spent_request(site, tmp_path):
    from test_web_tasks import _wait

    accounts, client, _ = site
    auth, request, _, _ = material(site)
    signed = approve(site, request, auth)
    first = submit(client, auth, signed)
    final = _wait(client, auth, first["task_id"])
    assert final["state"] == "succeeded"
    data = accounts.data_root
    path = data / command_tasks.DIRECTORY / (first["task_id"] + ".json")
    until = time.monotonic() + 5
    while not path.with_suffix(".claimed").is_file() and time.monotonic() < until:
        time.sleep(.025)
    assert path.with_suffix(".claimed").is_file()
    path.unlink()
    with TestClient(create_app(tmp_path)) as after:
        assert after.post("/api/tasks", headers=auth, json=signed).status_code == 409
        assert after.get("/api/tasks", params={"request_id": request["request_id"]},
                         headers=auth).status_code == 409
    assert not path.exists()
    assert [r["receipt_id"] for r in ReceiptStore(data).list()] == [final["receipt_id"]]


@pytest.mark.parametrize("damage", ["unrelated", "linked-worker", "linked-task", "replaced-worker"])
def test_recovery_leaves_uncertain_worker_ownership_alone(site, tmp_path, damage):
    accounts, client, _ = site
    auth, request, _, _ = material(site)
    with stopped_worker(tmp_path, "running", auth, approve(site, request, auth)):
        first, = lookup(client, auth)
        directory = accounts.data_root / command_tasks.DIRECTORY
        task = directory / (first["task_id"] + ".json")
        marker = task.with_suffix(".worker")
        assert marker.is_file()
        if damage == "unrelated":
            task.write_text(json.dumps({**first, "account_created_at": "another-login"}), encoding="utf-8")
        if damage == "linked-worker":
            os.link(marker, directory / "unrelated")
        if damage == "linked-task":
            os.link(task, directory / "unrelated")
    if damage == "replaced-worker":
        marker.write_bytes(b" " + b"0" * 16)
    before = {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}
    with TestClient(create_app(tmp_path)):
        assert command_tasks.read(accounts.data_root, first["task_id"])["state"] == "running"
    assert {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()} == before


@pytest.mark.parametrize("damage", ["contents", "task", "index", "duplicate", "missing-id"])
def test_unconfirmed_receipt_never_opens_as_a_sealed_deployment(site, damage):
    from test_web_tasks import _wait

    accounts, client, _ = site
    auth, request, _, _ = material(site)
    task = submit(client, auth, approve(site, request, auth))
    final = _wait(client, auth, task["task_id"])
    store = ReceiptStore(accounts.data_root)
    receipt = store.get(final["receipt_id"])
    address = "/api/receipts/" + final["receipt_id"]
    live = "/api/receipts/live:" + task["task_id"]
    assert client.get(address, headers=auth).json()["state"] == "succeeded"
    if damage == "contents":
        filename = store.root / "library-installer" / (final["receipt_id"] + ".json")
        filename.write_text(json.dumps({**receipt, "artifacts": []}), encoding="utf-8")
    elif damage == "task":
        command_tasks.update(accounts.data_root, task["task_id"], plan_ref={
            "plan_id": receipt["plan_id"], "content_sha256": "b" * 64})
    elif damage == "missing-id":
        del receipt["request_id"]
        filename = store.root / "library-installer" / (final["receipt_id"] + ".json")
        filename.write_text(json.dumps(receipt), encoding="utf-8")
    elif damage == "duplicate":
        store.index_path.write_text(json.dumps(store._read_index() * 2), encoding="utf-8")
    else:
        store.index_path.write_text("[]", encoding="utf-8")
    records = client.get("/api/receipts", headers=auth).raise_for_status().json()["items"]
    row, = [r for r in records if r["receipt_id"] == final["receipt_id"]]
    assert row["state"] == "unknown" and row["error"]["code"] == "receipt_unconfirmed"
    accounts.create("guest", "agent", password="Test-Only-090")
    from test_web_tasks import _headers

    other = _headers(client, "guest", "Test-Only-090")
    for path in (live, address, live + "/console", address + "/console"):
        assert client.get(path, headers=other).status_code == 404
        response = client.get(path, headers=auth)
        assert response.status_code == 409 and response.json()["error"]["code"] == "receipt_unconfirmed"

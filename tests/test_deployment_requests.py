"""Request recovery for the local administrator, per docs/protocol/asset-plan.md."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from threading import Barrier, Event

from fastapi.testclient import TestClient
import pytest

from operonsi import analysis, command_tasks
from operonsi.accounts import DEPLOY_ASSETS
from operonsi.assets import plan, saved
from operonsi.receipts import ReceiptStore, sha256_of
from src.web.v0 import commands, create_app
from runtime_assets import select_links, stage_runtime
from scripts.build_operator_runtime import SHA256, SIZE
from test_stage_table_file import DIGEST, RAW
from test_web_tasks import _wait
from test_workspace_materials import site


REQUEST = "a" * 32


def material(site, who="alice"):
    accounts, client, register = site
    actor, auth = register(who)
    data = accounts.data_root
    access = saved.PlanAccess(accounts, actor, saved.local_identity(data.parent, data))
    doc = analysis.Workspace(data, actor).asset_plan(access.creator(), names=["table.m49_region"], version="1.4.2")
    doc = plan.finalize_plan(select_links(doc))
    response = client.post("/api/plans", headers=auth, json={"document": doc})
    path = Path(response.raise_for_status().json()["path"])
    runtime, entry = doc["entries"]
    assert runtime["sha256"] == SHA256 and entry["sha256"] == DIGEST
    assert stage_runtime(path.parent.parent).name == runtime["sources"][0]["path"]
    source = path.parent.parent / entry["sources"][0]["path"]
    source.parent.mkdir(exist_ok=True, parents=True)
    source.write_bytes(RAW)
    ref = {"plan_id": doc["plan_id"], "content_sha256": doc.get("content_sha256", doc["plan_id"])}
    request = {"command": DEPLOY_ASSETS, "args": {"plan": str(path)}, "request_id": REQUEST, "plan_ref": ref}
    return auth, request, doc, source


def approve(site, request, auth):
    client = site[1]
    challenge = client.post("/api/tasks", headers=auth, json=request).raise_for_status().json()
    assert challenge["error"]["code"] == "ticket_required"
    binding = challenge["deployment_sha256"]
    assert len(binding) == 64
    approval = client.post("/api/elevated", headers=auth, json={
        "purpose": DEPLOY_ASSETS, "password": "FileTest-12345", "deployment_sha256": binding,
    }).raise_for_status().json()
    return dict(request, ticket=approval["ticket"])


def lookup(client, auth, request_id=REQUEST):
    response = client.get("/api/tasks", params={"request_id": request_id}, headers=auth)
    return response.raise_for_status().json()["tasks"]


def submit(client, auth, request):
    response = client.post("/api/tasks", headers=auth, json=request)
    assert response.status_code == 200, response.text
    return response.json()["task"]


def test_only_one_dispatch_after_approval_and_lost_response(site, tmp_path, record_property):
    accounts, client, _ = site
    auth, request, doc, source = material(site)
    data = accounts.data_root
    assert not lookup(client, auth)
    challenge = client.post("/api/tasks", headers=auth, json=request).raise_for_status().json()
    assert challenge["error"]["code"] == "ticket_required" and not lookup(client, auth)
    signed = approve(site, request, auth)
    start = Barrier(6)

    def send(n):
        start.wait(timeout=12)
        return submit(client if n % 2 else peer, auth, signed)

    with TestClient(create_app(tmp_path)) as peer, ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(send, range(6)))
    ids = {item["task_id"] for item in results}
    for identifier in ids:
        _wait(client, auth, identifier, timeout=20)
    assert len(ids) == 1
    task_id, = ids
    final = _wait(client, auth, task_id, timeout=20)
    assert final["state"] == "succeeded" and final["result"]["network_downloads"] == 0
    assert final["correlation"] == REQUEST and final["plan_ref"] == request["plan_ref"]
    assert {item["sha256"] for item in final["result"]["installed"]} == {SHA256, DIGEST}
    assert source.samefile(data / "assets/blobs" / DIGEST)
    assert not final["result"]["skipped"]
    receipt_id = final["receipt_id"]
    store = ReceiptStore(data)
    original, = [item for item in store.list() if item["command"] == DEPLOY_ASSETS]
    assert original["receipt_id"] == receipt_id and original["state"] == final["state"]
    assert original["plan_id"] == doc["plan_id"] and original["plan_sha256"] == request["plan_ref"]["content_sha256"]
    assert original["request_id"] == REQUEST and original["task_id"] == task_id
    assert original["sha256"] == sha256_of({k: v for k, v in original.items() if k != "sha256"})
    assert original["artifacts"] == [
        {"id": "cpython_3_12_16_x86_64", "mode": "hardlink", "sha256": SHA256, "size": SIZE, "outcome": "installed"},
        {"id": "m49_regions", "mode": "hardlink", "sha256": DIGEST, "size": len(RAW), "outcome": "installed"},
    ]
    assert signed["ticket"] not in str(final) + str(original)
    assert auth["Authorization"][7:] not in str(final) + str(original)
    assert str(source) not in str(original) and request["args"]["plan"] not in str(original)
    # Move the task outside the entire unfiltered page and reopen the root.
    for i in range(502):
        command_tasks.create(data, command="analysis.build", kind="capsule-build", account="alice")
    command_tasks.update(data, task_id, created_at="2001-01-01T00:00:00Z")
    with TestClient(create_app(tmp_path)) as after:
        view = after.get("/api/tasks?limit=500", headers=auth).raise_for_status().json()
        assert len(view["tasks"]) == 500 and all(row["task_id"] != task_id for row in view["tasks"])
        recovered, = lookup(after, auth)
        assert recovered["task_id"] == task_id and recovered["receipt_id"] == receipt_id
        assert not lookup(after, auth, "0" * 32)
        assert submit(after, auth, signed) == recovered
        changed = dict(signed, plan_ref={**signed["plan_ref"], "content_sha256": "b" * 64})
        response = after.post("/api/tasks", json=changed, headers=auth)
        assert response.status_code == 409 and response.json()["error"]["code"] == "request_conflict"
        assert lookup(after, auth) == [recovered]
        assert [r for r in store.list() if r["command"] == DEPLOY_ASSETS] == [original]
        repeated = approve(site, dict(request, request_id="b" * 32), auth)
        again = _wait(after, auth, submit(after, auth, repeated)["task_id"], timeout=20)
        assert again["task_id"] != task_id and again["state"] == "succeeded"
        assert again["receipt_id"] != receipt_id
        reuse = store.get(again["receipt_id"])
        assert reuse["artifacts"] == [{**item, "outcome": "skipped", "mode": "existing"}
                                      for item in original["artifacts"]]
    record_property("deployment_recovery", json.dumps({
        "submissions": len(results), "tasks": len(ids), "newer": 502,
        "task": task_id, "receipt": receipt_id, "repeat": again["task_id"],
        "repeat_receipt": again["receipt_id"], "linked": original["artifacts"], "reused": reuse["artifacts"],
    }))


def test_identical_request_ids_are_personal_even_for_admins_and_recreated_names(site):
    accounts, client, _ = site
    auth, request, _, _ = material(site)
    other, second, _, _ = material(site, "bob")
    first = submit(client, auth, approve(site, request, auth))
    assert _wait(client, auth, first["task_id"])["state"] == "succeeded"
    assert client.get("/api/tasks", headers=other).raise_for_status().json()["tasks"] == []
    assert client.get("/api/tasks/" + first["task_id"], headers=other).status_code == 404
    assert not lookup(client, other)
    next_task = submit(client, other, approve(site, second, other))
    assert _wait(client, other, next_task["task_id"])["state"] == "succeeded"
    assert lookup(client, other)[0]["task_id"] == next_task["task_id"] != first["task_id"]
    assert lookup(client, auth)[0]["task_id"] == first["task_id"]
    accounts.delete("alice")
    fresh, current, _, _ = material(site)
    assert not lookup(client, fresh)
    assert client.get("/api/tasks", headers=fresh).raise_for_status().json()["tasks"] == []
    assert client.get("/api/tasks?request_id=" + REQUEST, headers=auth).status_code == 401
    new = submit(client, fresh, approve(site, current, fresh))
    assert new["account_created_at"] != first["account_created_at"]
    assert _wait(client, fresh, new["task_id"])["state"] == "succeeded"
    assert len({first["task_id"], next_task["task_id"], new["task_id"]}) == 3


def test_changed_material_after_queue_is_not_deployed(site, monkeypatch, record_property):
    accounts, client, _ = site
    auth, request, doc, source = material(site)
    actual = commands.execute
    start, release = Event(), Event()

    def wait_before_command(*args, **kwargs):
        start.set()
        assert release.wait(12)
        return actual(*args, **kwargs)

    monkeypatch.setattr(commands, "execute", wait_before_command)
    signed = approve(site, request, auth)
    task = submit(client, auth, signed)
    try:
        assert start.wait(10)
        changed = deepcopy(doc)
        changed["entries"][1]["sources"][0]["path"] = "changed.csv"
        changed = plan.finalize_plan_edit(changed, doc)
        assert changed["plan_id"] == doc["plan_id"] and changed["content_sha256"] != request["plan_ref"]["content_sha256"]
        path = Path(request["args"]["plan"])
        path.write_text(json.dumps(changed), encoding="utf-8")
        (path.parent.parent / "changed.csv").write_bytes(source.read_bytes())
    finally:
        release.set()
    final = _wait(client, auth, task["task_id"])
    assert final["state"] == "failed" and final["error"]["code"] == "asset_plan_changed"
    assert not any((accounts.data_root / "assets/blobs" / entry["sha256"]).exists() for entry in doc["entries"])
    assert lookup(client, auth) == [final]
    receipt = ReceiptStore(accounts.data_root).get(final["receipt_id"])
    assert receipt["state"] == "failed" and receipt["plan_sha256"] == request["plan_ref"]["content_sha256"]
    assert not receipt["artifacts"]
    record_property("deployment_changed", json.dumps({
        "changed": changed["content_sha256"], "approved": receipt["plan_sha256"],
        "plan": receipt["plan_id"], "state": final["state"], "error": final["error"]["code"]}))


def test_invalid_keys_cannot_fall_back_to_general_history_or_an_unbound_submission(site):
    accounts, client, _ = site
    auth, request, _, _ = material(site)
    command_tasks.create(accounts.data_root, command="analysis.build", kind="capsule-build", account="alice")
    for invalid in ["", "f", "0" * 33, "A" * 32, "f" * 32 + "\n", "../request", None, [], 41]:
        body = dict(request, request_id=invalid)
        assert client.post("/api/tasks", headers=auth, json=body).status_code == 400
        if isinstance(invalid, str):
            assert client.get("/api/tasks", params={"request_id": invalid}, headers=auth).status_code == 400
    for extra in [{"plan_ref": None}, {"plan_ref": {"plan_id": "x"}},
                  {"plan_ref": {**request["plan_ref"], "content_sha256": "e" * 63}},
                  {"plan_ref": {**request["plan_ref"], "entries": []}},
                  {"command": "analysis.build"}, {"stdin": "sample"}, {"args": {"plan": "unrelated.json"}}]:
        assert client.post("/api/tasks", headers=auth, json={**request, **extra}).status_code == 400
    no_id = dict(request)
    del no_id["request_id"]
    assert client.post("/api/tasks", headers=auth, json=no_id).status_code == 400
    assert not lookup(client, auth)
    assert len(command_tasks.list_tasks(accounts.data_root)) == 1


def test_unreadable_or_mismatched_task_is_never_replaced_or_returned(site):
    accounts, client, _ = site
    auth, request, _, _ = material(site)
    signed = approve(site, request, auth)
    task = submit(client, auth, signed)
    final = _wait(client, auth, task["task_id"])
    assert final["state"] == "succeeded"
    path = accounts.data_root / command_tasks.DIRECTORY / (final["task_id"] + ".json")
    before = path.read_bytes()
    for raw in [b"{", b"{}", *(json.dumps({**final, **diff}).encode() for diff in (
            {"account": "bob"}, {"account_created_at": "expired"}, {"command": "analysis.build"},
            {"task_id": "task1_" + "e" * 16}, {"correlation": "b" * 32}, {"state": 2}))]:
        path.write_bytes(raw)
        denied = client.post("/api/tasks", json=signed, headers=auth)
        assert denied.status_code == 409 and path.read_bytes() == raw
        query = client.get("/api/tasks", headers=auth, params={"request_id": REQUEST})
        assert query.status_code == 409 and "task_id" not in query.text
    path.write_bytes(before)
    assert lookup(client, auth) == [final]
    assert sum(r["command"] == DEPLOY_ASSETS for r in ReceiptStore(accounts.data_root).list()) == 1


@pytest.mark.parametrize("change", ["different-request", "different-plan", "unbound", "generic"])
def test_one_approval_matches_only_the_unchanged_request(site, change):
    accounts, client, _ = site
    auth, request, doc, _ = material(site)
    signed = approve(site, request, auth)
    other = deepcopy(signed)
    if change == "different-request":
        other["request_id"] = "b" * 32
    elif change == "different-plan":
        other["plan_ref"]["content_sha256"] = "a" * 64
    elif change == "unbound":
        del other["request_id"], other["plan_ref"]
    else:
        other["ticket"] = accounts.issue_elevated("alice", DEPLOY_ASSETS)["token"]
    task = submit(client, auth, other)
    failed = _wait(client, auth, task["task_id"])
    assert failed["state"] == "failed" and failed["error"]["code"] == "ticket_binding_mismatch"
    assert not any((accounts.data_root / "assets/blobs" / entry["sha256"]).exists() for entry in doc["entries"])
    assert not any(row["used_at"] for row in accounts.list_elevated("alice"))
    if change in {"unbound", "different-request"}:
        accepted = submit(client, auth, signed)
        assert _wait(client, auth, accepted["task_id"])["state"] == "succeeded"


_SUBMIT = """
import json, sys, time
from pathlib import Path
from fastapi.testclient import TestClient
from src.web.v0 import create_app

client = TestClient(create_app(Path(sys.argv[1])))
print("ready", flush=True)
auth, request = json.loads(sys.stdin.readline())
answer = client.post("/api/tasks", json=request, headers=auth)
assert answer.status_code == 200, answer.status_code
task = answer.json()["task"]
deadline = time.monotonic() + 30
while task["state"] in {"queued", "running"}:
    assert time.monotonic() < deadline
    time.sleep(.02)
    task = client.get("/api/tasks/" + task["task_id"], headers=auth).raise_for_status().json()["task"]
print(json.dumps([task["task_id"], task["state"], task["receipt_id"]]))
"""


def test_different_processes_share_the_deployment_claim(site, tmp_path, record_property):
    from contextlib import ExitStack
    import os
    import subprocess
    import sys

    accounts, client, _ = site
    auth, request, doc, source = material(site)
    signed = approve(site, request, auth)
    body = json.dumps([auth, signed]).encode() + b"\n"
    with ExitStack() as stack:
        workers = [stack.enter_context(subprocess.Popen(
            [sys.executable, "-B", "-c", _SUBMIT, str(tmp_path)], cwd=Path(__file__).resolve().parents[1],
            env={k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )) for _ in range(4)]
        try:
            for worker in workers:
                assert worker.stdout.readline().strip() == b"ready"
            for worker in workers:
                worker.stdin.write(body)
                worker.stdin.flush()
            rows = []
            for worker in workers:
                out, err = worker.communicate(timeout=45)
                assert worker.returncode == 0, err.decode(errors="replace")[-600:]
                rows.append(json.loads(out))
        finally:
            for worker in workers:
                if worker.poll() is None:
                    worker.kill()
    assert all(row == rows[0] for row in rows) and rows[0][1] == "succeeded"
    data = accounts.data_root
    task, = command_tasks.list_tasks(data)
    receipt, = [item for item in ReceiptStore(data).list() if item["command"] == DEPLOY_ASSETS]
    assert rows[0] == [task["task_id"], "succeeded", receipt["receipt_id"]]
    assert source.samefile(data / "assets/blobs" / DIGEST)
    assert lookup(client, auth) == [task]
    record_property("deployment_processes", json.dumps(rows))

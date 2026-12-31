"""Exit an executor at real file boundaries and reopen the same mailbox."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

import pytest

from operonsi import root_loop
from operonsi.host import Host
from operonsi.mailbox import Mailbox, MailboxError
from operonsi.receipts import HistoryAccess, sha256_of
from operonsi.root_loop import RootLoop
from test_host import make_root


_CHILD = """
import os, sys, time
from pathlib import Path
from operonsi import root_loop
from operonsi.host import Host
from operonsi.receipts import ReceiptStore

root, phase, mode, account_created = sys.argv[1:]
root = Path(root)
signal = root / "paused"
write = ReceiptStore._write_json
replace = os.replace

def stop(at):
    if phase == at:
        signal.touch()
        if mode != 'wait':
            os._exit(41)
        while not (root / 'continue').exists():
            time.sleep(.01)

def publish(store, path, value):
    record = path.parent.name == "asset-remove"
    if record:
        stop("before-file")
    write(store, path, value)
    if record:
        stop("file")
    if path == store.index_path:
        stop("index")

def move(source, target, *args, **kwargs):
    if Path(target).parent.name == "running":
        stop("inbox")
    if Path(target).parent.name == "done":
        stop("published")
    replace(source, target, *args, **kwargs)
    if Path(target).parent.name == "done":
        stop("done")

def handler(plan, ctx):
    with (root / "actions").open("a") as f:
        f.write("1")
    stop("handler")
    return {"status":"succeeded", "module":"asset", "kind":"asset-remove", "removed":True}

root_loop.handle = handler
ReceiptStore._write_json = publish
os.replace = move
host = Host(root)
actor = {"account": "admin", "role":"owner", "account_created_at":account_created}
args = ("asset","1","asset-remove",{"sha256":"f"*64, "private_note":"private-example"})
if mode == "loop":
    host.submit(*args, actor=actor)
    assert host.loop.run_once() == 1
else:
    host.submit_and_run(*args,actor=actor)
"""


def _start(root, phase, mode="sync"):
    account = RootLoop(root).account("admin")
    return subprocess.Popen(
        [sys.executable, "-B", "-c", _CHILD, str(root), phase, mode, account["created_at"]],
        cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
    )


def _lost(root, phase="handler", mode="sync"):
    with _start(root, phase, mode) as process:
        assert process.wait(timeout=20) == 41
    assert (root / "paused").exists()
    return Mailbox(root / "data")


def _claims(box):
    return list((box.root / ".workers").glob("*.worker"))


def _settled(root, expected):
    box = Mailbox(root / "data")
    assert not box.list_all("inbox") and not box.list_all("running")
    item, = box.list_all("done")
    assert (root / "actions").read_bytes() == b"1"
    doc, = [r for r in box.receipts() if r["plan_id"] == item["plan_id"]]
    assert doc["state"] == expected and doc["command"] == item["plan_type"]
    assert doc["account_created_at"] == item["account_created_at"]
    assert doc["plan_sha256"] == item["payload_sha256"]
    assert doc["sha256"] == sha256_of({k: v for k, v in doc.items() if k != "sha256"})
    assert "private-example" not in json.dumps(doc)
    idx = box.receipts_store._read_index()
    row, = [r for r in idx if r["plan_id"] == item["plan_id"]]
    assert all(row[k] == doc[k] for k in ("receipt_id", "seq", "command", "state"))
    assert not _claims(box)
    if expected == "interrupted":
        assert doc["status"] == doc["detail"]["status"] == expected
        assert doc["error"]["code"] == doc["detail"]["code"] == "command_interrupted"
        assert "removed" not in doc["detail"]
    else:
        assert doc["status"] == "ok" and doc["detail"]["removed"] is True
    return doc


@pytest.mark.parametrize("phase", ["handler", "before-file", "file", "index", "published", "done"])
@pytest.mark.parametrize("mode", ["sync", "loop"])
def test_dead_claim_settles_once_without_replaying_an_action(tmp_path, mode, phase, record_property):
    root = make_root(tmp_path)
    box = _lost(root, phase, mode)
    first = box.receipts_store.list()
    # An unrelated writer may arrive before any recovery scan.
    box.receipts_store.write(command="analysis.list")
    assert RootLoop(root).run_once() == 0
    expected = "interrupted" if phase in ("handler", "before-file") else "succeeded"
    document = _settled(root, expected)
    if first:
        assert first == [document]
    assert RootLoop(root).run_once() == 0
    assert _settled(root, expected) == document
    idx = box.receipts_store._read_index()
    assert [row["seq"] for row in idx] == [1, 2]
    chain = [box.receipt(r["receipt_id"]) for r in idx]
    assert chain[1]["prev_sha256"] == chain[0]["sha256"]
    record_property("recovery_" + mode + "_" + phase, json.dumps({
        k: document[k] for k in ("plan_id", "receipt_id", "seq", "state", "sha256")
    }))


def test_another_service_never_settles_a_live_claim(tmp_path):
    root = make_root(tmp_path)
    box = Mailbox(root / "data")
    with _start(root, "handler", "wait") as child:
        try:
            deadline = time.monotonic() + 18
            while not (root / "paused").exists():
                assert time.monotonic() < deadline and child.poll() is None
                time.sleep(.03)
            before, = box.list_all("running")
            assert RootLoop(root).run_once() == 0
            assert box.list_all("running") == [before] and box.receipts() == []
            assert len(_claims(box)) == 1
            (root / "continue").touch()
            assert child.wait(timeout=18) == 0
        finally:
            if child.poll() is None:
                child.kill()
    _settled(root, "succeeded")


def test_parallel_recovery_observes_one_owner(tmp_path):
    root = make_root(tmp_path)
    _lost(root)
    ready = threading.Barrier(8)

    def recover(_):
        loop = RootLoop(root)
        ready.wait(timeout=15)
        return loop.run_once()

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(recover, range(8))) == [0] * 8
    _settled(root, "interrupted")


def test_raw_claim_without_execution_marker_is_never_taken_over(tmp_path):
    root = make_root(tmp_path)
    host = Host(root)
    env = host.submit("asset", "1", "asset-list", {}, actor={"account": "admin", "role": "owner"})
    assert host.mailbox.claim("asset", "1") == env
    assert RootLoop(root).run_once() == 0
    assert host.mailbox.list_all("running") == [env]
    assert not host.mailbox.receipts()


def test_same_process_execution_and_failed_handler_remain_owned(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    host = Host(root)

    def reject(*_):
        assert RootLoop(root).run_once() == 0
        assert not host.mailbox.receipts()
        return {"status": "failed", "code": "expected_failure"}

    monkeypatch.setattr(root_loop, "handle", reject)
    env, status, doc = host.submit_and_run("asset", "1", "asset-list", {},
                                           actor={"account": "admin", "role": "owner"})
    assert status == doc["state"] == "failed" and doc["detail"]["code"] == "expected_failure"
    assert not _claims(host.mailbox) and host.mailbox.list_all("done") == [env]
    assert host.mailbox.receipts() == [doc]


def _preserved(root):
    return {p.relative_to(root): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("alter", [
    "entry", "worker", "changed-id", "actor", "duplicate", "relocate", "root-id", "hardlink", "directory",
    "unrelated-receipt", "damaged-receipt", "missing-receipt", "damaged-index", "lost-index",
    "receipt-link", "index-link", "receipt-tree", "archive-tree", "archive-duplicate",
])
def test_inconsistent_claims_never_decide_an_outcome(tmp_path, alter):
    root = make_root(tmp_path)
    identity = root / "data/root_id"
    identity.write_text("0" * 64, encoding="ascii")
    published = {"damaged-receipt", "missing-receipt", "damaged-index", "lost-index", "receipt-link", "index-link"}
    phase = "published" if alter in published else "handler"
    box = _lost(root, phase)
    marker, = _claims(box)
    path, = (box.root / "asset/1/running").glob("*.json")
    doc = json.loads(path.read_bytes())
    assert b"private-example" not in marker.read_bytes()
    if alter in ("entry", "worker"):
        original = marker if alter == "worker" else path
        replacement = original.with_suffix(".replacement")
        shutil.copy2(original, replacement)
        os.replace(replacement, original)
    elif alter == "changed-id":
        info = json.loads(marker.read_bytes()[1:])
        info["receipt_id"] = "rcp1_" + "c" * 32
        marker.write_bytes(b" " + json.dumps(info).encode())
    elif alter == "actor":
        doc["actor"]["account"] = "other"
        path.write_text(json.dumps(doc), encoding="utf-8")
    elif alter == "duplicate":
        shutil.copy2(path, path.with_name("0" * 20 + path.name[20:]))
    elif alter == "relocate":
        root = tmp_path / "another root"
        shutil.copytree(box.data_root, root / "data")
    elif alter == "root-id":
        identity.write_text("b" * 64, encoding="ascii")
    elif alter == "hardlink":
        os.link(path, tmp_path / "other")
    elif alter == "directory":
        here = path.parent.parent
        other = tmp_path / "external"
        here.rename(other)
        try:
            here.symlink_to(other, target_is_directory=True)
        except OSError:
            pytest.skip("directory links unavailable")
    elif alter == "unrelated-receipt":
        box.receipts_store.write(command="analysis.list", plan_id=doc["plan_id"])
    elif alter in ("damaged-receipt", "missing-receipt"):
        receipt, = (box.receipt_root / "asset-remove").glob("*.json")
        if alter == "damaged-receipt":
            receipt.write_bytes(receipt.read_bytes().replace(b"succeeded", b"failed"))
        else:
            receipt.unlink()
    elif alter == "damaged-index":
        box.receipts_store.index_path.write_bytes(b"{}")
    elif alter == "lost-index":
        box.receipts_store.index_path.unlink()
    elif alter in {"receipt-link", "index-link"}:
        sealed, = (box.receipt_root / "asset-remove").glob("*.json")
        os.link(sealed if alter == "receipt-link" else box.receipts_store.index_path, tmp_path / "second")
    elif alter in {"receipt-tree", "archive-tree"}:
        alias = box.receipt_root if alter == "receipt-tree" else path.parent.parent / "done"
        external = tmp_path / "external"
        if alias.exists():
            alias.rename(external)
        else:
            external.mkdir()
        try:
            alias.symlink_to(external, target_is_directory=True)
        except OSError:
            pytest.skip("directory links unavailable")
        assert not list(external.iterdir())
    elif alter == "archive-duplicate":
        archive = path.parent.parent / "done"
        archive.mkdir(exist_ok=True)
        shutil.copy2(path, archive / path.name)
    before = _preserved(root)
    assert RootLoop(root).run_once() == 0
    assert _preserved(root) == before
    if alter in {"receipt-tree", "archive-tree"}:
        assert not list(external.iterdir())
    if alter != "archive-duplicate":
        assert not Mailbox(root / "data").list_all("done")


def test_raw_finisher_cannot_override_an_active_command(tmp_path):
    root = make_root(tmp_path)
    box = Mailbox(root / "data")
    item = box.submit("asset", "1", "asset-list", {}, actor={"account": "admin", "role": "owner"})
    with box.executing("asset", "1") as (claimed, worker):
        assert claimed == item
        with pytest.raises(MailboxError, match="claim_conflict"):
            Mailbox(root / "data").finish("asset", "1", claimed, status="failed")
        assert not box.receipts()
        box.finish("asset", "1", claimed, status="ok", worker=worker)
    assert box.list_all("done") == [item]
    assert box.receipts()[0]["status"] == "ok"


def test_recreated_caller_cannot_read_previous_interruption(tmp_path):
    root = make_root(tmp_path)
    loop = RootLoop(root)
    accounts = loop.accounts
    accounts.create("alice", role="agent")
    original = loop.account("alice")
    actor = {"account": "alice", "account_created_at": original["created_at"], "role": "agent"}
    loop.mailbox.submit("asset", "1", "asset-list", {}, actor=actor)
    with loop.mailbox.executing("asset", "1"):
        pass
    accounts.delete("alice")
    accounts.create("alice", role="agent")
    assert loop.run_once() == 0
    doc, = loop.mailbox.receipts()
    assert doc["state"] == "interrupted" and doc["account_created_at"] == original["created_at"]
    assert not HistoryAccess(accounts, loop.account("alice")).receipt(doc)
    assert HistoryAccess(accounts, loop.account("admin")).receipt(doc)


def test_plain_host_reopens_outstanding_commands_without_a_gateway(tmp_path):
    root = make_root(tmp_path)
    box = _lost(root)
    old, = box.list_all("running")
    host = Host(root)
    _, status, _ = host.submit_and_run("asset", "1", "asset-list", {}, actor={"account": "admin", "role": "owner"})
    assert status == "ok"
    assert not box.list_all("running")
    assert host.receipt_for(old["plan_id"])["state"] == "interrupted"
    assert (root / "actions").read_bytes() == b"1"


def test_failed_index_rename_rebuilds_only_while_its_publication_is_pending(tmp_path):
    root = make_root(tmp_path)
    box = _lost(root, "index")
    assert box.receipts_store.pending_path.is_file()
    original, = box.receipts()
    box.receipts_store.index_path.unlink()
    with box.receipts_store.capture_ids() as ids:
        assert RootLoop(root).run_once() == 0
    assert not ids
    assert _settled(root, "succeeded") == original


@pytest.mark.parametrize("failure", ["archive", "cleanup"])
def test_completed_action_keeps_its_one_receipt_when_cleanup_fails(tmp_path, monkeypatch, failure):
    from test_root_cli import bootstrap, invoke, login

    assert login(tmp_path, bootstrap(tmp_path)).code == 0
    box = Mailbox(tmp_path / "data")
    store = box.receipts_store
    before = store._read_index()
    unlink = Path.unlink

    def fail_archive(*_):
        raise PermissionError("busy archive")

    def fail_unlink(path, *args, **kwargs):
        if path == store.pending_path:
            raise PermissionError("busy pending marker")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        if failure == "archive":
            patch.setattr(Mailbox, "_archive", fail_archive)
        else:
            patch.setattr(Path, "unlink", fail_unlink)
        with store.capture_ids() as ids:
            response = invoke(tmp_path, ["--json", "asset", "list"])
        assert response.code == 0, response.err
        result = json.loads(response.out)
        assert ids == [result["receipt"]["id"]]
    assert RootLoop(tmp_path).run_once() == 0
    assert not _claims(box) and not store.pending_path.exists()
    assert not box.list_all("running")
    item, = box.list_all("done")
    assert item["plan_id"] == result["plan_id"]
    row, = store._read_index()[len(before):]
    assert row["state"] == "succeeded" and row["receipt_id"] == ids[0]


def test_same_plan_id_from_independent_clients_enters_mailbox_once(tmp_path):
    ready = threading.Barrier(8)

    def submit(_):
        box = Mailbox(tmp_path)
        ready.wait(timeout=10)
        try:
            return box.submit("asset", "1", "asset-list", {}, plan_id="shared",
                              actor={"account": "admin", "role": "owner"})["plan_id"]
        except MailboxError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(submit, range(8)))
    assert outcomes.count("shared") == 1 and outcomes.count("plan_id_exists") == 7
    assert len(Mailbox(tmp_path).list_all("inbox")) == 1


@pytest.mark.parametrize("failed_write", ["marker", "document", "index"])
@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("rejected", [False, True])
def test_receipt_io_failure_never_creates_a_second_cli_outcome(
        tmp_path, monkeypatch, persistent, failed_write, rejected, record_property):
    from operonsi.receipts import ReceiptError, ReceiptStore
    from test_root_cli import bootstrap, invoke, login

    assert login(tmp_path, bootstrap(tmp_path)).code == 0
    box = Mailbox(tmp_path / "data")
    store = box.receipts_store
    before = store._read_index()
    write = ReceiptStore._write_json
    handle = root_loop.handle
    attempts, commands = [], []

    def observe(plan, ctx):
        commands.append(plan["plan_id"])
        if rejected:
            return {"status": "failed", "code": "expected_failure", "message": "Rejected"}
        return handle(plan, ctx)

    def fail(self, path, value):
        if (persistent or not attempts) and (
                (failed_write == "index" and path == store.index_path) or
                (failed_write == "document" and path.parent.name == "asset-list") or
                (failed_write == "marker" and path == store.pending_path)):
            attempts.append(failed_write)
            raise ReceiptError("receipt_io_error", "private path")
        return write(self, path, value)

    with monkeypatch.context() as patch:
        patch.setattr(root_loop, "handle", observe)
        patch.setattr(ReceiptStore, "_write_json", fail)
        with store.capture_ids() as ids:
            result = invoke(tmp_path, ["--json", "asset", "list"])
        assert attempts and len(commands) == 1
        if persistent:
            assert result.code != 0 and not ids
            error = json.loads(result.err)["error"]
            assert error["code"] == "receipt_unavailable"
            assert commands[0] in error["message"]
            assert "private path" not in result.err
        else:
            assert (result.code != 0) == rejected
            receipt = json.loads(result.out)["receipt"]
            assert ids == [receipt["id"]]
            if rejected:
                assert receipt["status"] == "failed" and receipt["detail"]["code"] == "expected_failure"
            assert not _claims(box) and not box.list_all("running")
    assert RootLoop(tmp_path).run_once() == 0
    assert not _claims(box) and not store.pending_path.exists()
    assert not box.list_all("running")
    item, = box.list_all("done")
    assert commands == [item["plan_id"]]
    row, = store._read_index()[len(before):]
    assert row["plan_id"] == item["plan_id"] and row["command"] == "asset-list"
    expected = "failed" if rejected else "succeeded"
    if persistent and failed_write != "index":
        expected = "interrupted"
    assert row["state"] == expected
    assert len([r for r in store.list() if r["plan_id"] == item["plan_id"]]) == 1
    record_property(f"write_{'failure' if rejected else 'success'}_{'persistent' if persistent else 'once'}_{failed_write}",
                    json.dumps(dict(attempts=len(attempts), executions=len(commands), state=row["state"])))


@pytest.mark.parametrize("altered", [False, True])
def test_claim_interrupted_before_rename_preserves_a_damaged_marker(tmp_path, monkeypatch, altered):
    root = make_root(tmp_path)
    box = _lost(root, "inbox")
    marker, = _claims(box)
    pending, = box.list_all("inbox")
    assert not (root / "actions").exists()
    if altered:
        marker.write_bytes(b" broken")
    observed = []

    def action(item, ctx):
        observed.append(item["plan_id"])
        return {"status": "succeeded"}

    monkeypatch.setattr(root_loop, "handle", action)
    loop = RootLoop(root)
    assert loop.run_once() == int(not altered)
    assert loop.run_once() == 0
    if altered:
        assert not observed and not box.receipts()
        assert box.list_all("inbox") == [pending] and marker.read_bytes() == b" broken"
        other = box.submit("asset", "1", "asset-list", {}, actor={"account": "admin", "role": "owner"})
        assert loop.run_once() == 1
        assert observed == [other["plan_id"]] and box.list_all("inbox") == [pending]
        assert box.list_all("done") == [other] and marker.read_bytes() == b" broken"
    else:
        assert observed == [pending["plan_id"]] and not _claims(box)
        assert box.list_all("done") == [pending]
        doc, = box.receipts()
        assert doc["state"] == "succeeded" and doc["plan_id"] == pending["plan_id"]


@pytest.mark.parametrize("relative", [False, True])
def test_local_parent_reference_keeps_the_same_receipt_and_command(tmp_path, monkeypatch, relative):
    from test_root_cli import bootstrap, invoke, login

    root = tmp_path / "本机 工作根"
    root.mkdir()
    child = tmp_path / "客户端"
    child.mkdir()
    assert login(root, bootstrap(root)).code == 0
    monkeypatch.chdir(child)
    alias = (Path("..") if relative else child / "..") / root.name
    store = Mailbox(root / "data").receipts_store
    before = store._read_index()
    reply = invoke(alias, ["--json", "asset", "list"])
    assert reply.code == 0, reply.err
    result = json.loads(reply.out)
    row, = store._read_index()[len(before):]
    assert row["state"] == "succeeded" and row["receipt_id"] == result["receipt"]["id"]
    assert not _claims(Mailbox(root / "data"))
    old = _lost(root)
    planned, = old.list_all("running")
    assert RootLoop(alias).run_once() == 0
    assert not old.list_all("running") and not _claims(old)
    done, = [doc for doc in store.list() if doc["plan_id"] == planned["plan_id"]]
    assert done["state"] == "interrupted"

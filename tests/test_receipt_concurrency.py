"""Concurrent command receipts in one root, including active index readers."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from threading import Barrier

import pytest

from operonsi import root_maintenance
from operonsi.mailbox import Mailbox
from operonsi.receipts import ReceiptError, ReceiptStore


def test_empty_index_reads_leave_no_files(tmp_path):
    store = ReceiptStore(tmp_path)
    assert store._read_index() == []
    assert Mailbox(tmp_path)._read_index() == []
    assert not store.root.exists()


def test_index_queries_and_concurrent_writers_keep_success_and_failure_receipts(tmp_path):
    store = ReceiptStore(tmp_path)
    first = store.write(command='analysis.save')
    writers = 12
    attempts = 3
    gate = Barrier(writers + 3, timeout=15)

    def append(worker):
        receipts = ReceiptStore(tmp_path)
        gate.wait()
        with receipts.capture_ids() as ids:
            own = [receipts.write(command='analysis.save', state='succeeded' if i == 0 else 'failed',
                                  executor={'account': str(worker)})['receipt_id'] for i in range(attempts)]
        assert ids == own
        return ids

    def poll_index():
        receipts = ReceiptStore(tmp_path)
        mailbox = Mailbox(tmp_path)
        gate.wait()
        for _ in range(120):
            assert receipts._read_index()[0]['receipt_id'] == first['receipt_id']
            assert mailbox._read_index()[0]['receipt_id'] == first['receipt_id']

    def poll_receipts():
        receipts = ReceiptStore(tmp_path)
        gate.wait()
        for _ in range(20):
            assert receipts.families() == ['analysis']
            assert receipts.get(first['receipt_id']) == first
            assert first in receipts.list('analysis')

    def collect():
        gate.wait()
        for _ in range(4):
            assert root_maintenance.gc(tmp_path)['removed_files'] == 0

    with ThreadPoolExecutor(max_workers=writers + 3) as pool:
        pending = [pool.submit(append, index) for index in range(writers)]
        collector = pool.submit(collect)
        index_reader = pool.submit(poll_index)
        details_reader = pool.submit(poll_receipts)
        written = [first['receipt_id']] + [item for future in pending for item in future.result(timeout=30)]
        collector.result(timeout=30)
        index_reader.result(timeout=30)
        details_reader.result(timeout=30)
    rows = store._read_index()
    assert [row['seq'] for row in rows] == list(range(1, writers * attempts + 2))
    assert {row['receipt_id'] for row in rows} == set(written) == {r['receipt_id'] for r in store.list()}
    chain = [store.get(row['receipt_id']) for row in rows]
    assert all(b['prev_sha256'] == a['sha256'] for a, b in zip(chain, chain[1:]))


def test_retention_preserves_lock_and_live_receipts_before_next_append(tmp_path):
    store = ReceiptStore(tmp_path)
    old = store.write(command='analysis.save')
    fresh = store.write(command='analysis.save')
    lock = store.root / 'index.lock'
    for path in (store.root / 'analysis' / (old['receipt_id'] + '.json'), store.index_path, lock):
        os.utime(path, (1, 1))
    removed = root_maintenance.gc(tmp_path, retention_days=30)
    assert removed['pruned_receipts'] == 1 and lock.is_file()
    assert store.list() == [fresh]
    assert [row['receipt_id'] for row in store._read_index()] == [fresh['receipt_id']]
    latest = store.write(command='analysis.submit')
    assert latest['seq'] == 3 and latest['prev_sha256'] == fresh['sha256']
    before = store.index_path.read_bytes()
    assert root_maintenance.gc(tmp_path)['removed_files'] == 0
    assert store.index_path.read_bytes() == before


@pytest.mark.parametrize("prior", [False, True])
@pytest.mark.parametrize("phase", ["before", "file", "index"])
def test_next_writer_keeps_exactly_the_published_part_of_the_tail(tmp_path, monkeypatch, prior, phase):
    store = ReceiptStore(tmp_path)
    chain = [store.write(command="analysis.list")] if prior else []
    original = store._write_json

    def interrupted(path, contents):
        file = path.parent.name == "asset-remove"
        if phase == "before" and file:
            raise OSError("before file")
        original(path, contents)
        if (file and phase == "file") or (path == store.index_path and phase == "index"):
            raise OSError(phase)

    monkeypatch.setattr(store, "_write_json", interrupted)
    with pytest.raises(OSError):
        store.write(command="asset-remove", plan_id="old")
    if phase != "before":
        item, = store.list("asset-remove")
        chain.append(item)
    first_rows = store._read_index()
    assert len(first_rows) == int(prior) + int(phase == "index")
    chain.append(ReceiptStore(tmp_path).write(command="analysis.save"))
    assert [r["receipt_id"] for r in store._read_index()] == [r["receipt_id"] for r in chain]
    assert [r["seq"] for r in chain] == list(range(1, len(chain) + 1))
    assert all(a["sha256"] == b["prev_sha256"] for a, b in zip(chain, chain[1:]))
    assert all(store.get(r["receipt_id"]) == r for r in chain)


def test_unindexed_changed_receipt_cannot_become_the_next_predecessor(tmp_path, monkeypatch):
    store = ReceiptStore(tmp_path)
    old = store.write(command="analysis.list")
    original = store._write_json

    def halt(path, contents):
        if path == store.index_path:
            raise OSError("no index")
        original(path, contents)

    monkeypatch.setattr(store, "_write_json", halt)
    with pytest.raises(OSError):
        store.write(command="asset-remove", plan_id="unconfirmed")
    damaged, = (store.root / "asset-remove").glob("*.json")
    damaged.write_bytes(damaged.read_bytes().replace(b"succeeded", b"failed"))
    with pytest.raises(ReceiptError):
        ReceiptStore(tmp_path).write(command="analysis.save")
    assert [row["receipt_id"] for row in store._read_index()] == [old["receipt_id"]]
    assert store.list("analysis") == [old]


@pytest.mark.parametrize("verb, kind", [("status", "asset-query"), ("list", "asset-list")])
def test_cli_captures_only_the_real_receipt_for_this_module_invocation(tmp_path, verb, kind):
    from test_root_cli import bootstrap, invoke, login

    assert login(tmp_path, bootstrap(tmp_path)).code == 0
    store = ReceiptStore(tmp_path / "data")
    before = store._read_index()
    with store.capture_ids() as ids:
        result = invoke(tmp_path, ["--json", "asset", verb])
    assert result.code == 0, result.err
    summary = json.loads(result.out)
    assert ids == [summary["receipt"]["id"]]
    rows = store._read_index()
    assert rows[:-1] == before
    assert rows[-1]["command"] == kind and rows[-1]["plan_id"] == summary["plan_id"]
    assert store.get(ids[0])["detail"] == summary["receipt"]["detail"]


def test_another_invocation_cannot_suppress_a_module_failure_receipt(tmp_path, monkeypatch):
    from operonsi import module_cli
    from test_root_cli import bootstrap, invoke, login

    assert login(tmp_path, bootstrap(tmp_path)).code == 0
    store = ReceiptStore(tmp_path / "data")

    def dispatch(*args, **kwargs):
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(store.write, command="asset-list", plan_id="someone-else").result(timeout=10)
        return 1

    monkeypatch.setattr(module_cli, "dispatch", dispatch)
    with store.capture_ids() as ids:
        result = invoke(tmp_path, ["--json", "asset", "list"])
    assert result.code == 1
    own, = ids
    failed = store.get(own)
    assert failed["command"] == "asset.list" and failed["state"] == "failed"
    assert failed["plan_id"] != "someone-else"


def test_concurrent_manual_finishers_publish_once(tmp_path):
    box = Mailbox(tmp_path)
    item = box.submit("asset", "1", "asset-list", {}, actor={"account": "alice", "role": "agent"})
    assert box.claim("asset", "1") == item
    ready = Barrier(8)

    def finish(number):
        ready.wait(timeout=20)
        return Mailbox(tmp_path).finish("asset", "1", item, detail={"writer": number})

    with ThreadPoolExecutor(max_workers=8) as workers:
        results = list(workers.map(finish, range(8)))
    assert all(result == results[0] for result in results)
    assert box.receipts() == [results[0]]
    assert box.list_all("done") == [item]


@pytest.mark.parametrize("change", ["id", "family", "copied", "root-replaced", "index"])
def test_uncertain_pending_publication_is_preserved_for_review(tmp_path, monkeypatch, change):
    import shutil

    store = ReceiptStore(tmp_path)
    store.write(command="analysis.list")
    write = store._write_json

    def halt(path, contents):
        if path == store.index_path:
            raise OSError("lost index write")
        write(path, contents)

    monkeypatch.setattr(store, "_write_json", halt)
    with pytest.raises(OSError):
        store.write(command="asset-remove")
    if change == "copied":
        shutil.copytree(store.root, tmp_path / "other/receipts")
        store = ReceiptStore(tmp_path / "other")
    elif change == "root-replaced":
        moved = tmp_path / "other"
        store.root.rename(moved)
        shutil.copytree(moved, store.root)
    elif change == "index":
        os.link(store.index_path, tmp_path / "other-index")
    else:
        marker = json.loads(store.pending_path.read_bytes())
        if change == "id":
            marker["receipt_id"] = "rcp1_" + "f" * 32
        else:
            marker["family"] = "analysis"
        store.pending_path.write_text(json.dumps(marker), encoding="utf-8")
    before = store.index_path.read_bytes(), store.pending_path.read_bytes()
    with pytest.raises(ReceiptError):
        store.recover_publication()
    assert (store.index_path.read_bytes(), store.pending_path.read_bytes()) == before

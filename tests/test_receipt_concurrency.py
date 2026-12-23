"""Concurrent command receipts in one root, including active index readers."""

from concurrent.futures import ThreadPoolExecutor
import os
from threading import Barrier

from operon import root_maintenance
from operon.mailbox import Mailbox
from operon.receipts import ReceiptStore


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

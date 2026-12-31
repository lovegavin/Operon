"""Durable submission and recovery of frozen runs. See docs/protocol/capsule-run.md."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from operonsi import analysis_queue
from operonsi.analysis import AnalysisError
from operonsi.analysis_queue import LocalQueue, work_once
from test_analysis_queue import build, failure, local, snapshot, stored


def test_concurrent_identical_submissions_have_one_durable_identity(local):
    accounts, user, queue, ws, capsule = local
    gate = Barrier(16, timeout=10)

    def submit(_):
        client = LocalQueue(accounts, user)
        gate.wait()
        try:
            return client.submit(capsule, "shared")
        except AnalysisError as exc:
            assert exc.code == "request_in_progress"

    with ThreadPoolExecutor(max_workers=16) as pool:
        attempts = list(pool.map(submit, range(16)))
    job, = queue.jobs()["jobs"]
    assert job in attempts and all(item is None or item == job for item in attempts)
    assert len(list(queue.base.glob("requests/*/queue.json"))) == 1
    assert queue.submit(capsule, "shared") == job
    assert work_once(accounts) and not work_once(accounts)
    assert stored(ws, capsule, job["run_id"])["status"] == "succeeded"
    assert ws.list()["capsules"][0]["runs"] == [job["run_id"]]


@pytest.mark.parametrize("point", ["queue", "pending", "ticket"])
@pytest.mark.parametrize("published", [False, True], ids=["before-write", "lost-ack"])
def test_reopen_after_publication_error_never_duplicates_an_accepted_run(local, monkeypatch, point, published):
    accounts, user, queue, ws, capsule = local
    publish = analysis_queue._publish
    affected = []

    def fail_at(path, document):
        stage = "ticket" if path.name == "queue.json" else path.parent.name
        if stage != point:
            return publish(path, document)
        affected.append(path)
        if published:
            publish(path, document)
        raise OSError("interrupted publication")

    with monkeypatch.context() as patch:
        patch.setattr(analysis_queue, "_publish", fail_at)
        failure("storage_error", queue.submit, capsule, "lost")
    path, = affected
    assert path.is_file() == published
    reopened = LocalQueue(accounts, user)
    before = reopened.jobs()["jobs"]
    if published and point == "ticket":
        original, = before
        assert original["run_id"] == analysis_queue._read(path)["entry"]["run_id"]
    else:
        assert not before and not work_once(accounts)
    job = reopened.submit(capsule, "lost")
    if before:
        assert job == original
    assert reopened.jobs() == {"jobs": [job]}
    assert work_once(accounts) and not work_once(accounts)
    actual = stored(ws, capsule, job["run_id"])
    assert actual["status"] == "succeeded" and actual["capsule_id"] == capsule
    assert ws.list()["capsules"][0]["runs"] == [job["run_id"]]
    assert reopened.submit(capsule, "lost") == {**job, "state": "succeeded"}


def test_existing_request_with_unreadable_index_cannot_start_or_rebind(local, monkeypatch):
    accounts, user, queue, ws, capsule = local
    job = queue.submit(capsule, "reopen")
    index = queue.base / "queue" / (job["run_id"] + ".json")
    read = analysis_queue._read

    def unavailable(path):
        if path == index:
            raise OSError("index unavailable")
        return read(path)

    with monkeypatch.context() as patch:
        patch.setattr(analysis_queue, "_read", unavailable)
        failure("storage_error", LocalQueue(accounts, user).submit, capsule, "reopen")
        assert not work_once(accounts)
        assert not ws.list()["capsules"][0]["runs"]
    assert queue.submit(capsule, "reopen") == job
    assert work_once(accounts) and not work_once(accounts)
    assert stored(ws, capsule, job["run_id"])["status"] == "succeeded"


def test_different_capsule_for_the_same_request_is_a_conflict(local):
    accounts, user, queue, ws, capsule = local
    other = build(ws, csv="group,value\nother,2\n")
    assert other != capsule
    original = queue.submit(capsule, "conflict")
    before = snapshot(queue.base)
    failure("request_conflict", LocalQueue(accounts, user).submit, other, "conflict")
    assert snapshot(queue.base) == before
    assert queue.jobs() == {"jobs": [original]}
    assert work_once(accounts) and not work_once(accounts)
    assert stored(ws, capsule, original["run_id"])["status"] == "succeeded"

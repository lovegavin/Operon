"""Account-local resource admission around docs/protocol/capsule-run.md."""

from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys
from threading import Barrier, Event

import pytest

from operon import analysis
from operon.accounts import Accounts, AccountsError
from operon.analysis import AnalysisError, Workspace
from operon.analysis_delegation import Inbox, Outbox
from operon.capsules import interpreter


_LIMITS = dict(max_plan_bytes=4194304, max_runs=10, max_running=2, step_budget=30)


def _grant(accounts, user):
    accounts.create(user)
    accounts.set_compute_grant(user, "target", actor="owner", granted=True)
    session = accounts.issue_remote_session(user)["session_token"]
    return Inbox(accounts, "target", session)


def _set(peer, *, actor="owner", binding=None, **limits):
    return peer.accounts.set_compute_limits(
        peer.target["account"], peer.target["root_id"], actor=actor,
        binding=peer.target["binding"] if binding is None else binding, limits={**_LIMITS, **limits},
    )


def _job(out, peer, text="group,value\nA,4\nA,8\n"):
    workspace = out.workspace
    saved = workspace.save(json.dumps(analysis.discover()["example"]["graph"]))
    capsule = workspace.build(saved["revision"], json.dumps({"csv": text}))["capsule_id"]
    run = out.prepare(capsule, peer.target)
    return out.submission(run, peer.target)


@pytest.fixture
def pair(tmp_path):
    out = Outbox(Workspace(tmp_path / "source", {"username": "alice", "created_at": "test"}))
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("owner", "owner")
    accounts.create("admin", "admin")
    return out, _grant(accounts, "worker")


def _error(code, fn, *args, **kwargs):
    with pytest.raises((AnalysisError, AccountsError)) as caught:
        fn(*args, **kwargs)
    assert caught.value.code == code, str(caught.value)
    return caught.value


def test_quota_is_an_explicit_owner_decision_bound_to_the_grant(pair):
    out, peer = pair
    req, plan = _job(out, peer)
    assert peer.usage()["limits"] is peer.usage()["cost"] is None
    _error("quota_unavailable", peer.submit, req, plan)
    assert not peer.directory.exists()
    for user in ("worker", "admin"):
        _error("forbidden", _set, peer, actor=user)
    _error("account_changed", _set, peer, binding="0" * 64)
    _set(peer)
    assert peer.usage()["limits"] == _LIMITS
    assert peer.usage()["cost"] is None
    assert peer.accounts.verify_audit_chain()
    assert peer.submit(req, plan)["state"] == "queued"
    peer.accounts.set_compute_grant("worker", "target", granted=False, actor="owner")
    _error("permission_denied", peer.usage)
    _error("permission_denied", _set, peer)
    peer.accounts.set_compute_grant("worker", "target", granted=True, actor="owner")
    assert peer.usage()["limits"] is None
    _error("quota_unavailable", peer.execute, req)
    assert peer.status(req)["state"] == "queued"
    assert peer.cancel(req)["state"] == "cancelled"


@pytest.mark.parametrize("invalid", [None, {}, {"max_runs": 5}, {**_LIMITS, "price": 0},
                                     *({**_LIMITS, "step_budget": n} for n in
                                       (True, False, -1, 1.2, "5", 2 ** 64, None))])
def test_invalid_limits_cannot_replace_prior_budget(pair, invalid):
    _, peer = pair
    _set(peer)
    _error("invalid_argument", peer.accounts.set_compute_limits, "worker", "target", actor="owner",
           binding=peer.target["binding"], limits=invalid)
    assert peer.usage()["limits"] == _LIMITS


def test_storage_is_unique_and_steps_are_reserved_once_per_requested_run(pair):
    out, peer = pair
    req, plan = _job(out, peer)
    size = len(analysis._encode(plan))
    _set(peer, max_plan_bytes=size - 1)
    _error("quota_exceeded", peer.submit, req, plan)
    assert not peer.directory.exists()
    _set(peer, max_plan_bytes=size)
    assert peer.submit(req, plan) == peer.submit(req, plan)
    other = _job(out, peer, "group,value\nOther,1\n")
    _error("quota_exceeded", peer.submit, *other)
    assert not (peer.directory / "capsules" / other[0]["capsule_id"]).exists()
    _set(peer, max_plan_bytes=size, max_runs=2, step_budget=6)
    again = _job(out, peer)
    peer.submit(*again)
    assert peer.usage()["usage"] == dict(stored_plan_bytes=size, accepted_runs=2, queued=2,
                                         running=0, reserved_steps=6, recorded_steps=0, interrupted_steps=0)
    _error("quota_exceeded", peer.submit, *_job(out, peer))
    assert peer.execute(req)["state"] == "succeeded"
    assert peer.execute(req)["state"] == "succeeded"
    assert peer.cancel(again[0])["state"] == "cancelled"
    usage = peer.usage()["usage"]
    assert usage["recorded_steps"] == 3 and usage["reserved_steps"] == 0
    assert usage["accepted_runs"] == 2 and usage["stored_plan_bytes"] == size
    _error("quota_exceeded", peer.submit, *_job(out, peer))


def test_failed_steps_count_unused_steps_are_released_and_same_number_is_idempotent(pair):
    out, peer = pair
    _set(peer, step_budget=4)
    req, plan = _job(out, peer, "group,value\nA,bad\n")
    peer.submit(req, plan)
    _error("budget_exhausted", peer.submit, *_job(out, peer))
    assert peer.execute(req)["state"] == "failed"
    assert peer.usage()["usage"]["recorded_steps"] == 1
    success = _job(out, peer)
    peer.submit(*success)
    assert peer.execute(success[0])["state"] == "succeeded"
    assert peer.submit(req, plan)["state"] == "failed"
    assert peer.execute(req)["state"] == "failed"
    assert peer.usage()["usage"]["recorded_steps"] == 4
    _error("budget_exhausted", peer.submit, *_job(out, peer))


@pytest.mark.parametrize("change", [{"max_plan_bytes": 0}, {"max_runs": 0}, {"max_running": 0}, {"step_budget": 0}])
def test_reductions_prevent_new_claims_but_allow_retries_and_cancellation(pair, change):
    out, peer = pair
    req, plan = _job(out, peer)
    _set(peer)
    peer.submit(req, plan)
    _set(peer, **change)
    code = "budget_exhausted" if "step_budget" in change else "quota_exceeded"
    _error(code, peer.submit, *_job(out, peer))
    _error(code, peer.execute, req)
    assert peer.submit(req, plan)["state"] == "queued"
    assert peer.cancel(req)["state"] == "cancelled"
    assert peer.fetch(req)["envelope"]["record"]["steps"] == []
    assert peer.usage()["usage"]["reserved_steps"] == 0


def test_reduced_budget_stops_at_next_boundary_without_dropping_completed_step(pair, monkeypatch):
    out, peer = pair
    req, plan = _job(out, peer)
    _set(peer, step_budget=3)
    peer.submit(req, plan)
    original = interpreter._run
    admin = Accounts(peer.accounts.data_root, peer.accounts.secrets_root)

    def lower(*args):
        outputs = original(*args)
        admin.set_compute_limits("worker", "target", actor="owner", binding=peer.target["binding"],
                                 limits={**_LIMITS, "step_budget": 1})
        return outputs

    monkeypatch.setattr(interpreter, "_run", lower)
    assert peer.execute(req)["state"] == "cancelled"
    record = peer.fetch(req)["envelope"]["record"]
    assert [step["id"] for step in record["steps"]] == ["grouped"]
    used = peer.usage()["usage"]
    assert used["recorded_steps"] == 1 and used["reserved_steps"] == used["running"] == 0
    assert not list((peer.directory / "cache").iterdir())
    _error("budget_exhausted", peer.submit, *_job(out, peer))


def test_parallel_slots_are_shared_between_sessions_not_separate_accounts(pair, monkeypatch):
    out, peer = pair
    _set(peer, max_running=1)
    worker = peer.accounts.issue_remote_session("worker")["session_token"]
    another = Inbox(Accounts(peer.accounts.data_root, peer.accounts.secrets_root), "target", worker)
    other = _grant(peer.accounts, "sibling")
    _set(other, max_running=1)
    first, second, third = [_job(out, engine) for engine in (peer, another, other)]
    for engine, job in zip((peer, another, other), (first, second, third), strict=True):
        engine.submit(*job)
    started, proceed = Event(), Event()
    original = interpreter._run

    def pause(*args):
        if not started.is_set():
            started.set()
            assert proceed.wait(20)
        return original(*args)

    monkeypatch.setattr(interpreter, "_run", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(peer.execute, first[0])
        try:
            assert started.wait(20)
            used = another.usage()["usage"]
            assert used["running"] == used["queued"] == 1 and used["reserved_steps"] == 6
            assert another.execute(first[0])["state"] == "started"
            _error("quota_exceeded", another.execute, second[0])
            assert another.status(second[0])["state"] == "queued"
            assert other.execute(third[0])["state"] == "succeeded"
        finally:
            proceed.set()
        assert task.result(timeout=20)["state"] == "succeeded"
    assert another.execute(second[0])["state"] == "succeeded"
    assert peer.usage()["usage"]["recorded_steps"] == 6
    assert other.usage()["usage"]["recorded_steps"] == 3


def test_concurrent_reservations_cannot_exceed_budget(pair):
    out, peer = pair
    _set(peer, step_budget=3)
    jobs = [_job(out, peer) for _ in range(4)]
    ready = Barrier(len(jobs), timeout=20)

    def submit(job):
        ready.wait()
        try:
            return peer.submit(*job)["state"]
        except AnalysisError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        results = list(pool.map(submit, jobs))
    assert sorted(results) == ["budget_exhausted"] * 3 + ["queued"]
    assert peer.usage()["usage"]["accepted_runs"] == 1
    assert len(list((peer.directory / "jobs").glob("*/request.json"))) == 1


def test_recreated_account_cannot_reuse_previous_allocation(pair):
    out, peer = pair
    _set(peer)
    peer.submit(*_job(out, peer))
    accounts = peer.accounts
    accounts.delete("worker")
    new = _grant(accounts, "worker")
    assert new.directory != peer.directory
    assert new.usage()["limits"] is None and new.usage()["usage"]["accepted_runs"] == 0
    _error("quota_unavailable", new.submit, *_job(out, new))
    _error("account_changed", _set, new, binding=peer.target["binding"])
    _error("remote_session_invalid", peer.usage)


def test_damaged_allocation_denies_work_without_blocking_cancel_or_fetch(pair):
    out, peer = pair
    _set(peer)
    req, plan = _job(out, peer)
    peer.submit(req, plan)
    path = peer.accounts._limits_path(peer.target["binding"])
    path.write_bytes(path.read_bytes().replace(b'"step_budget": 30', b'"step_budget": 300'))
    _error("state_corrupt", peer.execute, req)
    _error("state_corrupt", peer.submit, *_job(out, peer))
    assert peer.status(req)["state"] == "queued"
    assert peer.cancel(req)["state"] == "cancelled"
    assert peer.fetch(req)["envelope"]["record"]["status"] == "failed"


_PROCESS = """
import json, os, sys
from operon.accounts import Accounts
from operon.analysis import AnalysisError
from operon.analysis_delegation import Inbox
from operon.capsules import interpreter

args = json.load(sys.stdin)
peer = Inbox(Accounts(args['data'], args['secrets']), 'target', args['session'])
if args['crash']:
    original = interpreter._run
    def stop(*params):
        original(*params)
        os._exit(71)
    interpreter._run = stop
    peer.execute(args['request'])
else:
    try:
        print(peer.submit(args['request'], args['plan'])['state'])
    except AnalysisError as exc:
        print(exc.code)
"""


def _process(peer, job, crash=False):
    request, plan = job
    data = dict(request=request, plan=plan, crash=crash, data=str(peer.accounts.data_root),
                secrets=str(peer.accounts.secrets_root), session=peer.session)
    result = subprocess.run([sys.executable, "-B", "-c", _PROCESS], text=True,
                            input=json.dumps(data), capture_output=True, timeout=60)
    assert result.returncode == (71 if crash else 0), result.stderr
    return result.stdout.strip()


def test_cross_process_submissions_and_post_crash_accounting(pair):
    out, peer = pair
    _set(peer, step_budget=3)
    jobs = [_job(out, peer) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        states = list(pool.map(lambda job: _process(peer, job), jobs))
    assert sorted(states) == ["budget_exhausted", "queued"]
    job = jobs[states.index("queued")]
    assert _process(peer, job) == "queued"
    _process(peer, job, crash=True)
    restarted = Inbox(Accounts(peer.accounts.data_root, peer.accounts.secrets_root), "target", peer.session)
    _error("budget_exhausted", restarted.submit, *_job(out, restarted))
    usage = restarted.usage()["usage"]
    assert usage["accepted_runs"] == 1 and usage["interrupted_steps"] == 3
    assert usage["reserved_steps"] == usage["recorded_steps"] == usage["running"] == 0
    assert restarted.execute(job[0])["state"] == "failed"
    assert restarted.fetch(job[0])["envelope"]["record"]["error"]["code"] == "worker_interrupted"
    assert not list((restarted.directory / "cache").iterdir())
    _set(restarted, step_budget=6)
    another = _job(out, restarted)
    restarted.submit(*another)
    assert restarted.execute(another[0])["state"] == "succeeded"
    assert restarted.usage()["usage"]["interrupted_steps"] == 3


def test_plan_publication_before_request_counts_bytes_without_double_charging(pair, monkeypatch):
    from operon import analysis_delegation

    out, peer = pair
    req, plan = _job(out, peer)
    size = len(analysis._encode(plan))
    _set(peer, max_plan_bytes=size, max_runs=1, step_budget=3)
    with monkeypatch.context() as patch:
        def interrupted(*_):
            raise OSError("interrupted before publishing the job")

        patch.setattr(analysis_delegation, "_create", interrupted)
        with pytest.raises(OSError):
            peer.submit(req, plan)
    usage = peer.usage()["usage"]
    assert usage["stored_plan_bytes"] == size and usage["accepted_runs"] == 0 and usage["reserved_steps"] == 0
    _error("quota_exceeded", peer.submit, *_job(out, peer, "group,value\nC,9\n"))
    assert peer.submit(req, plan)["state"] == "queued"
    assert peer.execute(req)["state"] == "succeeded"
    assert peer.usage()["usage"]["stored_plan_bytes"] == size


def test_completed_record_without_queue_cannot_release_consumed_budget(pair):
    out, peer = pair
    _set(peer, step_budget=3)
    req, plan = _job(out, peer)
    peer.submit(req, plan)
    assert peer.execute(req)["state"] == "succeeded"
    job = peer.directory / "jobs" / req["run_id"]
    job.rename(peer.directory / "lost-request")
    _error("integrity_error", peer.submit, *_job(out, peer))
    assert not list((peer.directory / "jobs").iterdir())


def test_unreadable_queue_cannot_be_counted_as_empty(pair, monkeypatch):
    out, peer = pair
    _set(peer, step_budget=3)
    peer.submit(*_job(out, peer))
    queued = peer.directory / "jobs"
    original = type(queued).iterdir

    def denied(path):
        if path == queued:
            raise PermissionError("cannot inspect submitted jobs")
        return original(path)

    monkeypatch.setattr(type(queued), "iterdir", denied)
    _error("integrity_error", peer.usage)

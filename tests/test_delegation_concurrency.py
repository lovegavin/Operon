"""Cross-process queue publication and recovery without per-account allowances."""

from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.analysis import Workspace
from operonsi.analysis_delegation import Inbox, Outbox
from runtime_assets import install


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
    install(accounts.data_root)
    accounts.create("worker")
    session = accounts.issue_remote_session("worker")["session_token"]
    return out, Inbox(accounts, "target", session)


_PROCESS = """
import json, os, sys
from operonsi.accounts import Accounts
from operonsi.analysis import AnalysisError
from operonsi.analysis_delegation import Inbox
from operonsi.capsules import interpreter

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


def test_cross_process_retries_and_independent_jobs_after_crash(pair):
    out, peer = pair
    job = _job(out, peer)
    other = _job(out, peer)
    assert job[0]["run_id"] != other[0]["run_id"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(lambda item: _process(peer, item), [job, job, other])) == ["queued"] * 3
    assert len(list((peer.directory / "jobs").glob("*/request.json"))) == 2
    _process(peer, job, crash=True)
    restarted = Inbox(Accounts(peer.accounts.data_root, peer.accounts.secrets_root), "target", peer.session)
    assert restarted.execute(job[0])["state"] == "failed"
    assert restarted.fetch(job[0])["envelope"]["record"]["error"]["code"] == "worker_interrupted"
    assert not list((restarted.directory / "cache").iterdir())
    assert restarted.execute(other[0])["state"] == "succeeded"
    assert restarted.submit(*other)["state"] == "succeeded"


def test_plan_publication_can_resume_after_interruption(pair, monkeypatch):
    from operonsi import analysis_delegation

    out, peer = pair
    req, plan = _job(out, peer)
    with monkeypatch.context() as patch:
        def interrupted(*_):
            raise OSError("interrupted before publishing the job")
        patch.setattr(analysis_delegation, "_create", interrupted)
        with pytest.raises(OSError):
            peer.submit(req, plan)
    archived = peer.directory / "capsules" / req["capsule_id"] / "plan.json"
    assert archived.read_bytes() == analysis._encode(plan)
    assert not (peer.directory / "jobs" / req["run_id"] / "request.json").exists()
    assert peer.submit(req, plan)["state"] == "queued"
    assert peer.execute(req)["state"] == "succeeded"
    assert archived.read_bytes() == analysis._encode(plan)

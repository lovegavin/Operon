"""Isolated handoff and local execution of docs/protocol/capsule-run.md plans."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import subprocess
import sys
from threading import Barrier

import pytest

from operon import analysis
from operon.accounts import Accounts, AccountsError
from operon.analysis import AnalysisError, Workspace
from operon.analysis_delegation import Inbox, Outbox
from operon.capsules import frozen, interpreter
from runtime_assets import install as install_runtime


def build(workspace, csv='group,value\nA,1\nA,7\nB,-2\n'):
    example = analysis.discover()['example']
    rev = workspace.save(json.dumps(example['graph']))['revision']
    return workspace.build(rev, json.dumps({'csv': csv}))['capsule_id']


@pytest.fixture
def pair(tmp_path):
    workspace = Workspace(tmp_path / 'a', {'username': 'alice', 'created_at': 'test'})
    accounts = Accounts(tmp_path / 'b/data', tmp_path / 'b/secrets')
    install_runtime(workspace.data)
    install_runtime(accounts.data_root)
    accounts.create('worker')
    token = accounts.issue_remote_session('worker')['session_token']
    accounts.create('owner', 'owner')
    accounts.set_compute_grant('worker', 'root-b', granted=True, actor='owner')
    accounts.set_compute_limits('worker', 'root-b', actor='owner',
                                binding=accounts.compute_binding('worker', 'root-b'),
                                limits=dict(max_plan_bytes=4194304, max_runs=10, max_running=2, step_budget=30))
    inbox = Inbox(accounts, 'root-b', token)
    outbox = Outbox(workspace)
    run = outbox.prepare(build(workspace), inbox.target)
    return outbox, inbox, outbox.submission(run, inbox.target)


def check(code, function, *args):
    with pytest.raises(AnalysisError) as exc:
        function(*args)
    assert exc.value.code == code


_PREPARE = """
import json, os, sys
from pathlib import Path
from operon.analysis import Workspace
from operon import analysis_delegation as delegation

data, capsule, target, key, stop = json.load(sys.stdin)
out = delegation.Outbox(Workspace(Path(data), {'username': 'alice', 'created_at': 'test'}))
publish = delegation._publish

def interrupt(path, obj):
    publish(path, obj)
    if (path.name == 'claim.json' and stop == 'claim') or (path.parent.name == 'outgoing' and stop == 'outgoing'):
        os._exit(78)

delegation._publish = interrupt
out.prepare(capsule, target, request_id=key)
"""


@pytest.mark.parametrize('stop', ['claim', 'outgoing'])
def test_prepare_recovers_first_receipt_after_exit(pair, stop, record_property):
    out, peer, (legacy, plan) = pair
    capsule, key = legacy['capsule_id'], 'private-retry_71'
    args = [str(out.workspace.data), capsule, peer.target, key, stop]
    proc = subprocess.run([sys.executable, '-B', '-c', _PREPARE], capture_output=True, text=True,
                          input=json.dumps(args), timeout=20)
    assert proc.returncode == 78 and not proc.stdout, proc.stderr
    claim, = (out.workspace.base / 'requests').glob('*/claim.json')
    first = analysis._read(claim)['run_id']
    submitted = out._submission_path(first).read_bytes()
    assert (out.directory / (first + '.json')).exists() == (stop == 'outgoing')
    assert not peer.directory.exists()
    reopened = Outbox(Workspace(out.workspace.data, {'username': 'alice', 'created_at': 'test'}))
    run = reopened.prepare(capsule, peer.target, request_id=key)
    assert run == first and run != legacy['run_id']
    assert reopened.submission(legacy['run_id'], peer.target) == (legacy, plan)
    request, same = reopened.submission(run, peer.target)
    assert same == plan and set(request) == {'target', 'capsule_id', 'run_id'}
    assert peer.submit(request, same)['state'] == 'queued'
    assert peer.execute(request)['state'] == 'succeeded'
    assert reopened.prepare(capsule, peer.target, request_id=key) == run
    assert peer.submit(*reopened.submission(run, peer.target))['state'] == 'succeeded'
    assert reopened.collect(run, peer.target, peer.fetch(request))['run_id'] == run
    assert peer.usage()['usage']['accepted_runs'] == 1
    assert reopened._submitted(request) > 0 and reopened._submission_path(run).read_bytes() == submitted
    assert reopened.workspace.list()['capsules'][0]['runs'] == [run]
    for path in reopened.workspace.base.rglob('*'):
        assert key not in path.name
        if path.is_file():
            data = path.read_bytes()
            assert key.encode() not in data and peer.session.encode() not in data
    record_property('prepare_recovery', json.dumps(dict(
        stopped_after=stop, exit_code=proc.returncode, reserved=first, recovered=run, accepted_runs=1,
        plan_sha256=analysis._digest(plan), request_sha256=analysis._digest(request))))


def test_prepare_rejects_changed_destination_capsule_and_damaged_binding(pair):
    out, peer, (legacy, plan) = pair
    capsule, key = legacy['capsule_id'], 'dispatch-7'
    for value in ('', '../key', 'X\n', '_bad', 'k' * 65, False, 1):
        check('invalid_argument', out.prepare, capsule, peer.target, value)
    check('invalid_argument', out.prepare, capsule, dict(peer.target, session=peer.session), key)
    assert not (out.workspace.base / 'requests').exists()
    run = out.prepare(capsule, peer.target, key)
    for field in ('root_id', 'account', 'binding'):
        check('request_conflict', out.prepare, capsule, {**peer.target, field: 'changed'}, key)
    other = build(out.workspace, 'group,value\nB,3\n')
    check('request_conflict', out.prepare, other, peer.target, key)
    assert out.prepare(capsule, peer.target, key) == run
    another = out.prepare(capsule, peer.target, 'dispatch-8')
    assert len({legacy['run_id'], run, another}) == 3
    assert out.submission(another, peer.target)[1] == plan
    path = out.workspace._request_directory(analysis._digest([out.workspace.base.name, key])) / 'claim.json'
    path.write_bytes(b'{}')
    check('integrity_error', out.prepare, capsule, peer.target, key)
    assert path.read_bytes() == b'{}' and not peer.directory.exists()
    assert {p.stem for p in out.directory.glob('*.json')} == {legacy['run_id'], run, another}


def test_prepare_same_name_and_creation_time_on_independent_roots(pair, tmp_path):
    out, peer, (req, _) = pair
    other = Outbox(Workspace(tmp_path / 'second-source', {'username': 'alice', 'created_at': 'test'}))
    assert other.workspace.base.name == out.workspace.base.name
    capsule = build(other.workspace)
    assert capsule == req['capsule_id']
    runs = set()
    for source in (out, other):
        run = source.prepare(capsule, peer.target, 'same-key')
        assert peer.submit(*source.submission(run, peer.target))['state'] == 'queued'
        runs.add(run)
    assert len(runs) == peer.usage()['usage']['accepted_runs'] == 2


def test_concurrent_prepare_reserves_one_run(pair):
    out, peer, (legacy, _) = pair
    capsule, key = legacy['capsule_id'], 'competing'
    barrier = Barrier(6, timeout=10)

    def prepare(_):
        independent = Outbox(out.workspace)
        barrier.wait()
        try:
            return independent.prepare(capsule, peer.target, key)
        except AnalysisError as exc:
            assert exc.code == 'request_in_progress'

    with ThreadPoolExecutor(max_workers=6) as pool:
        attempts = list(pool.map(prepare, range(6)))
    winner = out.prepare(capsule, peer.target, key)
    assert winner in attempts and set(attempts) <= {None, winner}
    assert {p.stem for p in out.directory.glob('*.json')} == {legacy['run_id'], winner}
    assert not peer.directory.exists()


_STOP_LOCAL_STEP = """
import json, os, sys
from operon.accounts import Accounts
from operon.analysis_queue import LocalQueue, work_once
from operon.capsules import interpreter

data, secrets, capsule, key, queued = json.load(sys.stdin)
accounts = Accounts(data, secrets)
original = interpreter._run

def stop(*args):
    original(*args)
    os._exit(76)

interpreter._run = stop
if queued:
    work_once(accounts)
else:
    LocalQueue(accounts, accounts._peer_account('author')).workspace.run(capsule, key)
"""


@pytest.mark.parametrize('first', ['sync', 'queued', 'started', 'delegated'])
def test_local_recovery_keeps_delegation_separate(pair, tmp_path, monkeypatch, first, record_property):
    from operon.analysis_queue import LocalQueue, work_once

    _, peer, _ = pair
    accounts = Accounts(tmp_path / 'source/data', tmp_path / 'source/secrets')
    author = accounts.create('author')['account']
    install_runtime(accounts.data_root)
    queue = LocalQueue(accounts, author)
    ws = queue.workspace
    capsule = build(ws)
    original = (ws.capsules / capsule / 'plan.json').read_bytes()
    calls, local_runs = [], set()
    execute = analysis._RunStorage._execute

    def counted(storage, cid, run, *args, **kwargs):
        calls.append((kwargs['data'], run))
        return execute(storage, cid, run, *args, **kwargs)

    monkeypatch.setattr(analysis._RunStorage, '_execute', counted)
    key = 'shared'
    if first != 'delegated':
        if first != 'sync':
            run = queue.submit(capsule, key)['run_id']
        if first != 'queued':
            payload = [str(accounts.data_root), str(accounts.secrets_root), capsule, key, first == 'started']
            child = subprocess.run([sys.executable, '-B', '-c', _STOP_LOCAL_STEP], input=json.dumps(payload),
                                   text=True, capture_output=True, timeout=20)
            assert child.returncode == 76, child.stderr
            if first == 'sync':
                marker, = (ws.base / 'running').glob('*.json')
                run = analysis._read(marker)['run_id']
            else:
                assert queue.status(run)['state'] == 'started'
            assert any((ws.base / 'cache' / run).iterdir())
        out = Outbox(ws)
        check('request_conflict', out.prepare, capsule, peer.target, key)
        check('request_conflict', queue.submit if first == 'sync' else ws.run, capsule, key)
        assert calls == [] and not out.directory.exists() and not peer.directory.exists()
        assert ws.list()['capsules'][0]['runs'] == []
        assert ws._recover_one() is (first == 'sync')
        assert work_once(accounts) is (first != 'sync')
        if first == 'queued':
            assert calls == [(accounts.data_root, run)] and queue.status(run)['state'] == 'succeeded'
        else:
            assert not calls and not (ws.base / 'cache' / run).exists()
            check('worker_interrupted', ws.result, capsule, run)
        check('request_conflict', out.prepare, capsule, peer.target, key)
        assert not out.directory.exists() and not work_once(accounts)
        local_runs.add(run)
        key = 'independent'

    queue = LocalQueue(Accounts(accounts.data_root, accounts.secrets_root), author)
    ws, out = queue.workspace, Outbox(queue.workspace)

    def lose_outgoing(path, obj):
        if path.parent == out.directory:
            raise OSError('outgoing unavailable')
        analysis._publish(path, obj)

    with monkeypatch.context() as patch:
        patch.setattr('operon.analysis_delegation._publish', lose_outgoing)
        with pytest.raises(OSError, match='outgoing unavailable'):
            out.prepare(capsule, peer.target, key)
    job = ws._request_directory(analysis._digest([ws.base.name, key]))
    claim = ws._claim(job)
    delegated = claim['run_id']
    published = set(local_runs)
    jobs = set(local_runs) if first in ('queued', 'started') else set()
    probes = []

    def probe(stage):
        previous = list(calls)
        check('request_conflict', ws.run, capsule, key)
        check('request_conflict', queue.submit, capsule, key)
        check('not_found', queue.status, delegated)
        assert not ws._recover_one() and not work_once(queue.accounts)
        listing = queue.jobs()
        assert 'unavailable_count' not in listing and {row['run_id'] for row in listing['jobs']} == jobs
        assert ws._claim(job) == claim
        assert set(ws.list()['capsules'][0]['runs']) == published and calls == previous
        probes.append(stage)

    probe('reserved')
    assert not out.directory.exists()
    assert out.prepare(capsule, peer.target, key) == delegated
    request, plan = out.submission(delegated, peer.target)
    probe('outgoing')
    check('not_found', ws.result, capsule, delegated)
    assert peer.submit(request, plan)['state'] == 'queued'
    assert peer.execute(request)['state'] == 'succeeded'
    reply = peer.fetch(request)
    assert out.collect(delegated, peer.target, reply) == reply['envelope']['record']
    published.add(delegated)
    probe('collected')
    sync = ws.run(capsule, 'another-sync')['run_id']
    queued = queue.submit(capsule, 'another-job')['run_id']
    assert work_once(queue.accounts) and queue.status(queued)['state'] == 'succeeded'
    published.update([sync, queued])
    jobs.add(queued)
    probe('after_local_runs')
    assert out.prepare(capsule, peer.target, key) == delegated
    assert peer.execute(request)['state'] == 'succeeded' and peer.usage()['usage']['accepted_runs'] == 1
    assert peer.fetch(request) == reply and ws.result(capsule, delegated) == reply['envelope']['record']
    assert calls[-3:] == [(peer.accounts.data_root, delegated), (accounts.data_root, sync),
                          (accounts.data_root, queued)]
    assert len(calls) == 3 + (first == 'queued') and len(published) == 3 + len(local_runs)
    assert (ws.capsules / capsule / 'plan.json').read_bytes() == original
    record_property('delegation_isolation', json.dumps(dict(
        first=first, delegated=delegated, probes=probes, prior_local_runs=sorted(local_runs),
        peer_executions=[run for root, run in calls if root == peer.accounts.data_root],
        local_executions=[run for root, run in calls if root == accounts.data_root],
        runs=sorted(published), plan_sha256=analysis._digest(plan))))


def test_retry_after_lost_responses_and_explicit_rerun(pair, monkeypatch):
    out, peer, (request, plan) = pair
    capsule, run = request['capsule_id'], request['run_id']
    workspace = out.workspace
    local = workspace.run(capsule)
    original = (workspace.capsules / capsule / 'plan.json').read_bytes()
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('must use frozen operators'))
    assert peer.submit(request, plan)['state'] == 'queued'
    assert local['run_id'] not in json.dumps(plan)
    assert not (peer.directory / 'capsules' / capsule / 'runs').exists()
    check('not_found', peer.fetch, request)
    # Reopen A after losing B's acknowledgement. No local fallback or new run number.
    out = Outbox(workspace)
    assert peer.submit(*out.submission(run, peer.target))['state'] == 'queued'
    assert peer.execute(request)['state'] == 'succeeded'
    assert peer.submit(request, plan)['state'] == 'succeeded'
    assert peer.cancel(request)['state'] == 'succeeded'
    check('not_found', workspace.result, capsule, run)
    reply = peer.fetch(request)
    assert out.collect(run, peer.target, reply)['result'] == local['result']
    assert out.collect(run, peer.target, reply) == workspace.result(capsule, run)
    assert workspace.export(capsule, run)['files'] == workspace.export(capsule, local['run_id'])['files']
    another = out.prepare(capsule, peer.target)
    req, same = out.submission(another, peer.target)
    assert same == plan and another != run
    assert peer.submit(req, same)['state'] == 'queued'
    assert peer.execute(req)['state'] == 'succeeded'
    out.collect(another, peer.target, peer.fetch(req))
    assert set(workspace.list()['capsules'][0]['runs']) == {local['run_id'], run, another}
    assert (workspace.capsules / capsule / 'plan.json').read_bytes() == original
    assert (peer.directory / 'capsules' / capsule / 'plan.json').read_bytes() == original
    assert not list((peer.directory / 'cache').iterdir())
    assert not (peer.accounts.data_root / 'analysis').exists()
    for document in (request, reply, peer.status(request)):
        assert peer.session not in json.dumps(document) and peer.accounts.peer_generation('worker') not in json.dumps(document)


def test_concurrent_submit_and_execute_once(pair, monkeypatch):
    _, peer, (req, plan) = pair
    calls = []
    original = interpreter.execute

    def count(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(interpreter, 'execute', count)
    barrier = Barrier(6, timeout=10)

    def compete(_):
        peer.submit(req, plan)
        barrier.wait()
        return peer.execute(req)['state']

    with ThreadPoolExecutor(max_workers=6) as pool:
        states = list(pool.map(compete, range(6)))
    assert 'succeeded' in states and set(states) <= {'queued', 'started', 'succeeded'}
    assert calls == [True]


def test_grant_lifetime_is_not_login_or_account_name(pair):
    out, peer, (req, plan) = pair
    accounts = peer.accounts
    peer.submit(req, plan)
    peer.execute(req)
    accounts.set_compute_grant('worker', 'root-b', granted=False, actor='owner')
    for method in (peer.execute, peer.fetch, peer.cancel, peer.status):
        check('permission_denied', method, req)
    check('permission_denied', peer.submit, req, plan)
    accounts.set_compute_grant('worker', 'root-b', granted=True, actor='owner')
    accounts.revoke_remote_session(peer.session)
    with pytest.raises(AccountsError, match='revoked'):
        peer.fetch(req)
    token = accounts.issue_remote_session('worker')['session_token']
    renewed = Inbox(accounts, 'root-b', token)
    assert renewed.fetch(req)['request'] == req
    accounts.delete('worker')
    accounts.create('worker')
    token = accounts.issue_remote_session('worker')['session_token']
    with pytest.raises(AnalysisError) as exc:
        Inbox(accounts, 'root-b', token)
    assert exc.value.code == 'permission_denied'
    accounts.set_compute_grant('worker', 'root-b', granted=True, actor='owner')
    other = Inbox(accounts, 'root-b', token)
    check('target_changed', out.submission, req['run_id'], other.target)
    check('target_changed', other.fetch, req)
    check('not_found', other.fetch, dict(req, target=other.target))


def test_reject_unapproved_source_before_parse_and_request_conflict(pair, monkeypatch):
    out, peer, (req, plan) = pair
    graph, inputs, operators = frozen.verify(plan)
    key = next(iter(operators))
    metadata, source = operators[key]
    operators[key] = (metadata, source + '\n# different implementation')
    with pytest.raises(ValueError, match="validation evidence"):
        frozen.freeze(graph, inputs, operators)
    from test_frozen import repack
    changed = repack({**plan["files"], frozen._operator_dir(key) + "/operator.py": operators[key][1]})
    with monkeypatch.context() as patch:
        patch.setattr(frozen, '_check_source', lambda *_: pytest.fail('parsed unapproved source'))
        check('invalid_plan', peer.submit, dict(req, capsule_id=changed['capsule_id']), changed)
    check('invalid_plan', peer.submit, req, dict(plan, runs=[]))
    check('invalid_argument', peer.submit, dict(req, run_id='../'), plan)
    assert not peer.directory.exists()
    peer.submit(req, plan)
    different = build(out.workspace, 'group,value\nB,65\n')
    another = out.workspace._plan(different)[0]
    check('request_conflict', peer.submit, dict(req, capsule_id=different), another)
    assert not (peer.directory / 'capsules' / different).exists()
    assert peer.status(req)['state'] == 'queued'


def test_cancel_before_start_and_between_steps(pair, monkeypatch):
    out, peer, (req, plan) = pair
    peer.submit(req, plan)
    assert peer.cancel(req)['state'] == peer.execute(req)['state'] == 'cancelled'
    assert not (peer.directory / 'cache').exists()
    reply = peer.fetch(req)
    assert reply['envelope']['record']['steps'] == []
    check('cancelled', out.collect, req['run_id'], peer.target, reply)
    check('cancelled', out.workspace.result, req['capsule_id'], req['run_id'])
    run = out.prepare(req['capsule_id'], peer.target)
    req = out.request(run, peer.target)
    peer.submit(req, plan)
    original = interpreter._run

    def cancel(*args):
        result = original(*args)
        assert peer.cancel(req)['state'] == 'cancel_requested'
        return result

    monkeypatch.setattr(interpreter, '_run', cancel)
    assert peer.execute(req)['state'] == 'cancelled'
    reply = peer.fetch(req)
    assert len(reply['envelope']['record']['steps']) == 1
    check('cancelled', out.collect, run, peer.target, reply)
    check('cancelled', out.workspace.export, req['capsule_id'], run)
    assert not list((peer.directory / 'cache').iterdir())


@pytest.mark.parametrize('retain_forms', [False, True])
def test_receiver_rechecks_resume_parent_quota_and_actual_reused_outputs(pair, monkeypatch, retain_forms):
    out, peer, (request, plan) = pair
    capsule, parent = request['capsule_id'], request['run_id']
    other = build(out.workspace, 'group,value\nA,1\nA,9\nB,-2\n')
    different = out.workspace.run(other, retain_forms=retain_forms)
    calls = []
    execute = interpreter._run

    def count(*args):
        calls.append(args[1][0]['operator_id'])
        result = execute(*args)
        if len(calls) == 1:
            assert peer.cancel(request)['state'] == 'cancel_requested'
        return result

    monkeypatch.setattr(interpreter, '_run', count)
    peer.submit(request, plan)
    assert peer.execute(request)['state'] == 'cancelled'
    with pytest.raises(AnalysisError) as missing:
        out.prepare(capsule, peer.target, 'resume', resume_from=parent)
    assert missing.value.code == 'resume_unavailable'
    reply = peer.fetch(request)
    check('cancelled', out.collect, parent, peer.target, reply)
    inspected = out.workspace.result(capsule, parent, include_failed=True)['record']
    assert inspected['checkpoint'] == dict(completed=1, total=3, remote=True)
    assert not {'checkpoint_scope', 'checkpoint_sha256', 'result', 'resume_from'} & inspected.keys()
    original = analysis._encode(reply['envelope'])
    with pytest.raises(AnalysisError) as changed:
        out.prepare(capsule, dict(peer.target, binding='f' * 64), 'resume', resume_from=parent)
    assert changed.value.code == 'target_changed'
    run = out.prepare(capsule, peer.target, 'resume', resume_from=parent, retain_forms=retain_forms)
    assert run != parent and out.prepare(capsule, peer.target, 'resume', resume_from=parent,
                                        retain_forms=retain_forms) == run
    check('request_conflict', out.prepare, capsule, peer.target, 'resume')
    req, frozen_again = out.submission(run, peer.target)
    assert frozen_again == plan
    assert req['resume'] == dict(run_id=parent, count=1, sha256=reply['envelope']['sha256'])
    for reused in (0, 1):
        invalid = dict(completed=0, total=3, current=1, reused=reused,
                       operator={'library_id': 'tables', 'library_version': '1.4.0', 'operator_id': 'table.group'})
        check('integrity_error', out._observe, req, dict(req, state='started', progress=invalid))
    for fields, code in ((dict(count=True), 'invalid_argument'), (dict(count=2), 'resume_unavailable'),
                         (dict(sha256='f' * 64), 'resume_unavailable'), (dict(run_id=run), 'invalid_argument')):
        check(code, peer.submit, dict(req, resume={**req['resume'], **fields}), plan)
    assert peer.usage()['usage']['accepted_runs'] == 1
    peer.accounts.set_compute_limits('worker', 'root-b', actor='owner', binding=peer.target['binding'],
                                     limits=dict(max_plan_bytes=4194304, max_runs=3, max_running=1, step_budget=3))
    fresh = out.prepare(capsule, peer.target, 'full')
    check('budget_exhausted', peer.submit, out.request(fresh, peer.target), plan)
    assert peer.submit(req, plan)['state'] == 'queued'
    assert peer.usage()['usage']['reserved_steps'] == 2
    assert peer.execute(req)['state'] == peer.submit(req, plan)['state'] == 'succeeded'
    assert calls == ['table.group', 'chart.bar', 'report.summary']
    assert peer.usage()['usage']['recorded_steps'] == 3
    fetched = peer.fetch(req)
    altered = deepcopy(fetched)
    altered['request']['resume']['count'] = True
    check('integrity_error', out.collect, run, peer.target, altered)
    altered = deepcopy(fetched)
    altered['envelope']['record']['resume_sha256'] = 'f' * 64
    altered['envelope']['sha256'] = analysis._digest(altered['envelope']['record'])
    check('integrity_error', out.collect, run, peer.target, altered)
    altered = deepcopy(fetched)
    record = altered['envelope']['record']
    # Use complete, internally consistent outputs from a different real input.
    assert different['revision'] == record['revision'] and different['capsule_id'] != capsule
    assert different['steps'][0]['port_sha256']['form'] != record['steps'][0]['port_sha256']['form']
    assert different['steps'][0]['outputs']['groups'] != record['steps'][0]['outputs']['groups']
    for key in ('steps', 'result', 'result_sha256'):
        record[key] = different[key]
    graph, _, operators = frozen.verify(plan)
    with pytest.raises(ValueError, match="file digest mismatch"):
        interpreter.verify_record(record, graph, operators)
    record['file_sha256'] = different['file_sha256']
    altered['envelope']['sha256'] = analysis._digest(record)
    interpreter.verify_record(record, graph, operators)
    check('integrity_error', out.collect, run, peer.target, altered)
    assert not (out.workspace.capsules / capsule / 'runs' / (run + '.json')).exists()
    result = out.collect(run, peer.target, fetched)
    assert result['resume_from'] == parent and result['reused_steps'] == 1
    assert result['resume_sha256'] == reply['envelope']['sha256']
    prior = reply['envelope']['record']['steps'][0]
    assert prior['outputs'].keys() == prior['port_sha256'].keys() == {'groups', 'form'}
    assert prior['outputs_sha256'] == analysis._digest(prior['outputs'])
    assert prior['port_sha256'] == {key: analysis._digest(v) for key, v in prior['outputs'].items()}
    assert result['result'].keys() == {'chart', 'report'}
    assert result['steps'][0] == (prior if retain_forms else dict(prior, outputs={'groups': prior['outputs']['groups']}))
    assert analysis._encode(peer.fetch(request)['envelope']) == original
    assert (out.workspace.capsules / capsule / 'runs' / (parent + '.json')).read_bytes() == original


@pytest.mark.parametrize('defect', ['changed', 'missing', 'damaged', 'publication', 'after_claim', 'cancel'])
def test_admitted_resume_losing_source_fails_once_before_execution(pair, monkeypatch, record_property, defect):
    from operon import analysis_delegation as delegation

    out, peer, (request, plan) = pair
    capsule, parent = request['capsule_id'], request['run_id']
    original = interpreter._run

    def stop(*args):
        outputs = original(*args)
        assert peer.cancel(request)['state'] == 'cancel_requested'
        return outputs

    monkeypatch.setattr(interpreter, '_run', stop)
    peer.submit(request, plan)
    assert peer.execute(request)['state'] == 'cancelled'
    check('cancelled', out.collect, parent, peer.target, peer.fetch(request))
    audit = defect == 'publication'
    child = out.prepare(capsule, peer.target, resume_from=parent, retain_forms=audit)
    req = out.request(child, peer.target)
    assert peer.submit(req, plan)['state'] == 'queued'
    before = peer.usage()['usage']
    assert before['reserved_steps'] == 2 and before['recorded_steps'] == 1
    assert before['queued'] == 1 and before['accepted_runs'] == 2
    directory = peer.directory / 'capsules' / capsule / 'runs'
    source = directory / (parent + '.json')
    path = directory / (child + '.json')
    saved = source.read_bytes()
    if defect == 'changed':
        allocation = peer.usage()['limits']
        peer.accounts.set_compute_limits('worker', 'root-b', actor='owner', binding=peer.target['binding'],
                                         limits=dict(allocation, step_budget=2))
        check('budget_exhausted', peer.execute, req)
        assert peer.status(req)['state'] == 'queued' and not path.exists()
        peer.accounts.set_compute_limits('worker', 'root-b', actor='owner', binding=peer.target['binding'],
                                         limits=allocation)
    if defect == 'missing':
        source.unlink()
    elif defect == 'damaged':
        source.write_bytes(b'{}')
    else:
        obj = analysis._read(source)
        obj['record']['error']['message'] = 'changed after admission'
        obj['sha256'] = analysis._digest(obj['record'])
        source.write_bytes(analysis._encode(obj))
        assert peer.fetch(request)['envelope'] == obj and obj['sha256'] != req['resume']['sha256']
        assert delegation.compute_usage(peer.accounts, 'root-b', 'worker')['usage'] == before
    changed = source.read_bytes() if source.exists() else None
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('entered the interpreter'))
    if defect == 'after_claim':
        source.write_bytes(saved)
        execute = peer._runs._execute

        def change_again(*args, **kwargs):
            source.write_bytes(changed)
            return execute(*args, **kwargs)

        monkeypatch.setattr(peer._runs, '_execute', change_again)
    if defect == 'cancel':
        destination = peer._runs._check_destination

        def cancel_first(target, binding):
            assert peer.cancel(req)['state'] == 'cancelled'
            destination(target, binding)

        monkeypatch.setattr(peer._runs, '_check_destination', cancel_first)
    if defect == 'publication':
        def deny(target, obj):
            assert target == path
            raise OSError('lost after claim')

        with monkeypatch.context() as patch:
            patch.setattr(delegation, '_publish', deny)
            with pytest.raises(OSError, match='lost after claim'):
                peer.dispatch(req)
        assert not path.exists()
        assert delegation.compute_usage(peer.accounts, 'root-b', 'worker')['usage'] == dict(
            before, queued=0, reserved_steps=0)
        peer = Inbox(peer.accounts, 'root-b', peer.session)
    else:
        peer.dispatch(req)
    state = 'cancelled' if defect == 'cancel' else 'failed'
    error = 'cancelled' if defect == 'cancel' else 'resume_unavailable'
    assert peer.status(req)['state'] == state
    reply = peer.fetch(req)
    record = reply['envelope']['record']
    assert record['error']['code'] == error and record['status'] == 'failed'
    assert record.get('retain_forms', False) is audit
    assert record['run_id'] == child and record['resume_from'] == parent
    assert record['resume_sha256'] == req['resume']['sha256'] and record['reused_steps'] == 0
    assert not record['steps'] and not {'result', 'checkpoint_sha256'} & record.keys()
    assert not (peer.directory / 'cache' / child).exists()
    check(error, out.collect, child, peer.target, reply)
    check(error, out.workspace.export, capsule, child)
    if defect == 'damaged':
        check('usage_unavailable', delegation.compute_usage, peer.accounts, 'root-b', 'worker')
        after = None
    else:
        after = peer.usage()['usage']
        assert after == delegation.compute_usage(peer.accounts, 'root-b', 'worker')['usage']
        assert after == dict(before, queued=0, reserved_steps=0,
                             **({'interrupted_steps': 3, 'recorded_steps': 0} if defect == 'missing' else {}))
    assert (source.read_bytes() if source.exists() else None) == changed
    assert (out.workspace.capsules / capsule / 'runs' / source.name).read_bytes() == saved
    source.write_bytes(saved)
    assert peer.submit(req, plan)['state'] == peer.execute(req)['state'] == peer.cancel(req)['state'] == state
    assert peer.fetch(req) == reply and path.read_bytes() == analysis._encode(reply['envelope'])
    assert peer.usage()['usage'] == dict(before, queued=0, reserved_steps=0)
    record_property('lost_source', json.dumps(dict(defect=defect, before=before, after=after,
                                                  record=record, restored=peer.usage()['usage'])))


@pytest.mark.parametrize('case', ['parent', 'old-parent', 'failed', 'succeeded', 'cancelled', 'interrupted'])
def test_missing_published_record_never_becomes_an_interruption(pair, monkeypatch, record_property, case):
    from operon.analysis_delegation import compute_usage

    out, peer, (request, plan) = pair
    cap, run = request['capsule_id'], request['run_id']
    job = peer.directory / 'jobs' / run
    path = peer.directory / 'capsules' / cap / 'runs' / (run + '.json')
    assert peer.submit(request, plan)['state'] == 'queued'
    if case == 'cancelled':
        assert peer.cancel(request)['state'] == 'cancelled'
    elif case == 'interrupted':
        analysis._publish(job / 'claim.json', {'action': 'execute'})
        assert peer.status(request)['state'] == 'failed'
    else:
        execute = interpreter._run

        def fail_chart(env, op, inputs, params):
            if case != 'succeeded' and op[0]['operator_id'] == 'chart.bar':
                raise ValueError('chart failure')
            return execute(env, op, inputs, params)

        monkeypatch.setattr(interpreter, '_run', fail_chart)
        peer.dispatch(request)
    before = path.read_bytes()
    obj = json.loads(before)
    row = obj['record']
    if case in ('parent', 'old-parent', 'failed'):
        assert row['error']['code'] == 'step_failed' and row['checkpoint_count'] == 1
    if case in ('parent', 'old-parent'):
        check('step_failed', out.collect, run, peer.target, peer.fetch(request))
        child = out.prepare(cap, peer.target, resume_from=run)
        assert peer.submit(*out.submission(child, peer.target))['state'] == 'queued'
        if case == 'old-parent':
            # Older receivers stored only the claim and request in the job directory.
            (job / 'published.json').unlink(missing_ok=True)
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('replayed run'))
    saved = peer.directory / 'unavailable'
    path.rename(saved)
    peer = Inbox(peer.accounts, 'root-b', peer.session)
    usage = peer.usage()['usage']
    assert not path.exists() and usage == compute_usage(peer.accounts, 'root-b', 'worker')['usage']
    assert usage['running'] == 0 and usage['interrupted_steps'] == (0 if case == 'cancelled' else 3)
    for read in (peer.status, peer.fetch, peer.execute, peer.cancel):
        check('integrity_error', read, request)
        assert not path.exists() and saved.read_bytes() == before
    check('integrity_error', peer.submit, request, plan)
    assert not path.exists() and peer.usage()['usage'] == usage
    saved.rename(path)
    assert peer.fetch(request)['envelope'] == obj and path.read_bytes() == before
    record_property('missing_publication', json.dumps(dict(
        case=case, status=row['status'], error=row.get('error', {}).get('code'), steps=len(row['steps']),
        checkpoint_count=row.get('checkpoint_count'), usage=usage, original_sha256=obj['sha256'],
        restored_sha256=analysis._read(path)['sha256'], recreated=False)))


def test_publish_receipt_failure_and_stale_stage_preserve_first_outcome(pair, monkeypatch, record_property):
    from operon import analysis_delegation as delegation

    _, peer, (request, plan) = pair
    cap, run = request['capsule_id'], request['run_id']
    job = peer.directory / 'jobs' / run
    path = peer.directory / 'capsules' / cap / 'runs' / (run + '.json')
    pending = peer._runs._staging(run)
    receipt = job / 'published.json'
    peer.submit(request, plan)
    publish = delegation._publish

    def interrupted(target, obj):
        if target == receipt:
            raise OSError('lost after result publication')
        publish(target, obj)

    with monkeypatch.context() as patch:
        patch.setattr(delegation, '_publish', interrupted)
        with pytest.raises(OSError, match='lost after result publication'):
            peer.dispatch(request)
    before = path.read_bytes(), path.stat().st_mtime_ns
    saved = pending.read_bytes()
    assert not receipt.exists()
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('replayed run'))
    peer = Inbox(peer.accounts, 'root-b', peer.session)
    assert peer.fetch(request)['envelope'] == json.loads(before[0])
    assert before == (path.read_bytes(), path.stat().st_mtime_ns)
    assert not pending.exists() and analysis._read(receipt) == {'request_sha256': analysis._digest(request)}
    # A leftover matching stage is not permission to republish a removed original.
    pending.write_bytes(saved)
    path.rename(peer.directory / 'unavailable')
    for read in (peer.status, peer.fetch):
        check('integrity_error', read, request)
    assert peer.usage()['usage']['interrupted_steps'] == 3
    assert not path.exists() and pending.read_bytes() == saved
    receipt.write_bytes(analysis._encode({'request_sha256': '0' * 64}))
    check('integrity_error', peer.status, request)
    check('integrity_error', peer.usage)
    assert not path.exists() and pending.read_bytes() == saved
    record_property('publication_recovery', json.dumps(dict(
        run=run, record_sha256=json.loads(before[0])['sha256'], original_unchanged=True,
        stale_stage_republished=False, mismatched_receipt_accepted=False)))


@pytest.mark.parametrize('early', ['cancelled', 'worker_interrupted'])
def test_resume_preserves_source_before_first_checkpoint(pair, monkeypatch, early):
    out, peer, (request, plan) = pair
    capsule, parent = request['capsule_id'], request['run_id']
    execute = interpreter._run

    def stop(*args):
        value = execute(*args)
        peer.cancel(request)
        return value

    monkeypatch.setattr(interpreter, '_run', stop)
    peer.submit(request, plan)
    assert peer.execute(request)['state'] == 'cancelled'
    check('cancelled', out.collect, parent, peer.target, peer.fetch(request))
    run = out.prepare(capsule, peer.target, resume_from=parent)
    req = out.request(run, peer.target)
    peer.submit(req, plan)
    if early == 'cancelled':
        assert peer.cancel(req)['state'] == 'cancelled'
    else:
        analysis._publish(peer.directory / 'jobs' / run / 'claim.json', {'action': 'execute'})
        assert peer.status(req)['state'] == 'failed'
    reply = peer.fetch(req)
    record = reply['envelope']['record']
    assert record['resume_from'] == parent and record['resume_sha256'] == req['resume']['sha256']
    assert not record['steps'] and not record['reused_steps'] and record['error']['code'] == early
    check(early, out.collect, run, peer.target, reply)


def test_checkpoint_progress_between_remote_steps(pair, monkeypatch, record_property):
    out, peer, (request, plan) = pair
    run = request['run_id']
    path = out.directory / (run + '.progress')
    execute, samples = interpreter.execute, []

    def observe(*args, checkpoint, **kwargs):
        def poll(steps, *, running):
            checkpoint(steps, running=running)
            remote = peer.status(request)
            local = Outbox(out.workspace)._observe(request, remote)
            saved = analysis._read(path)
            samples.append(dict(completed=len(steps), running=running, remote=remote.get('progress'),
                                local=local.get('progress'), stored=saved['progress']))
            assert remote['state'] == local['state'] == saved['state'] == 'started'
            assert saved['sha256'] == analysis._digest([request, saved['state'], saved['progress']])

        return execute(*args, checkpoint=poll, **kwargs)

    monkeypatch.setattr(interpreter, 'execute', observe)
    peer.submit(request, plan)
    try:
        assert peer.execute(request)['state'] == 'succeeded'
    finally:
        record_property('checkpoint_progress', json.dumps(dict(run=run, samples=samples)))
    expected = []
    for done, current, operator in ((0, 1, 'table.group'), (1, None, None), (1, 2, 'chart.bar'),
                                    (2, None, None), (2, 3, 'report.summary'), (3, None, None)):
        ref = None if operator is None else dict(library_id='tables', library_version='1.4.0', operator_id=operator)
        value = dict(completed=done, total=3, current=current, operator=ref, reused=0)
        expected.append(dict(completed=done, running=current is not None, remote=value, local=value, stored=value))
    assert samples == expected
    assert out.collect(run, peer.target, peer.fetch(request))['status'] == 'succeeded'
    assert not path.exists() and peer.usage()['usage']['accepted_runs'] == 1


def test_late_progress_cannot_replace_newer_progress_or_a_collected_result(pair):
    out, peer, (request, plan) = pair
    run = request['run_id']
    path = out.directory / (run + '.progress')
    first = dict(completed=0, total=3, current=1, reused=0,
                 operator={'library_id': 'tables', 'library_version': '1.4.0', 'operator_id': 'table.group'})
    next_step = dict(completed=1, total=3, current=2, reused=0,
                     operator={'library_id': 'tables', 'library_version': '1.4.0', 'operator_id': 'chart.bar'})
    late = dict(request, state='started', progress=first)
    latest = dict(request, state='started', progress=next_step)
    gap = dict(latest, progress=dict(next_step, current=None, operator=None))
    assert out._observe(request, latest) == latest
    saved = path.read_bytes()
    reopened = Outbox(out.workspace)
    assert reopened._observe(request, late) == latest
    assert reopened._observe(request, gap) == latest
    assert reopened._observe(request, dict(request, state='queued')) == latest
    assert saved == path.read_bytes() and b'outputs' not in saved
    for invalid in (dict(next_step, completed=True), dict(next_step, operator='unexpected'),
                    dict(next_step, operator=dict(next_step['operator'], library_id='other')),
                    dict(next_step, operator=dict(next_step['operator'], library_version='1.0.1')),
                    dict(next_step, operator=dict(next_step['operator'], version='1.4.0')),
                    dict(first, current=None, operator=None), dict(next_step, completed=3, current=4),
                    dict(next_step, operator=''), dict(next_step, current=None), dict(next_step, operator=None),
                    dict(next_step, outputs={}), dict(next_step, current=1), dict(next_step, reused=1)):
        check('integrity_error', reopened._observe, request, dict(latest, progress=invalid))
    cancelling = dict(latest, state='cancel_requested')
    assert reopened._observe(request, dict(gap, state='cancel_requested')) == cancelling
    assert reopened._observe(request, gap) == cancelling
    assert reopened._observe(request, dict(latest, state='cancel_requested'))['state'] == 'cancel_requested'
    assert reopened._observe(request, late)['state'] == 'cancel_requested'
    peer.submit(request, plan)
    assert peer.execute(request)['state'] == 'succeeded'
    reopened.collect(run, peer.target, peer.fetch(request))
    assert reopened._observe(request, late) == dict(request, state='succeeded')
    assert reopened._observe(request, gap) == dict(request, state='succeeded')
    assert not path.exists()


def test_revoke_from_another_instance_while_executing(pair, monkeypatch):
    out, peer, (req, plan) = pair
    peer.submit(req, plan)
    admin = Accounts(peer.accounts.data_root, peer.accounts.secrets_root)
    original = interpreter._run

    def revoke(*args):
        result = original(*args)
        admin.set_compute_grant('worker', 'root-b', granted=False, actor='owner')
        return result

    monkeypatch.setattr(interpreter, '_run', revoke)
    check('permission_denied', peer.execute, req)
    check('permission_denied', peer.fetch, req)
    assert admin.verify_remote_session(peer.session)['sub'] == 'worker'
    assert not list((peer.directory / 'cache').iterdir())
    admin.set_compute_grant('worker', 'root-b', granted=True, actor='owner')
    assert peer.execute(req)['state'] == 'cancelled'
    reply = peer.fetch(req)
    record = reply['envelope']['record']
    assert len(record['steps']) == 1 and 'result' not in record
    check('cancelled', out.collect, req['run_id'], peer.target, reply)


def test_reject_damaged_return_before_append(pair):
    out, peer, (req, plan) = pair
    peer.submit(req, plan)
    peer.execute(req)
    reply = peer.fetch(req)
    run = req['run_id']
    wrong = deepcopy(reply)
    wrong['request']['target']['root_id'] = 'different'
    check('integrity_error', out.collect, run, peer.target, wrong)
    broken = deepcopy(reply)
    obj = broken['envelope']
    obj['record']['steps'].pop()
    obj['sha256'] = analysis._digest(obj['record'])
    check('integrity_error', out.collect, run, peer.target, broken)
    check('not_found', out.workspace.result, req['capsule_id'], run)
    out.collect(run, peer.target, reply)
    stored = peer.directory / 'capsules' / req['capsule_id'] / 'runs' / (run + '.json')
    stored.write_bytes(analysis._encode(obj))
    check('integrity_error', peer.status, req)
    check('integrity_error', peer.fetch, req)
    assert out.workspace.result(req['capsule_id'], run)['status'] == 'succeeded'


_WORKER = """
import json, sys
from operon import analysis
from operon.accounts import Accounts
from operon.analysis_delegation import Inbox
from operon.capsules import interpreter

def unavailable(*args, **kwargs):
    raise AssertionError('unexpected execution or catalog access')

analysis._catalog = unavailable
args = json.loads(sys.stdin.readline())
if not args['allow_execution']:
    interpreter.execute = unavailable
accounts = Accounts(args['data'], args['secrets'])
peer = Inbox(accounts, 'root-b', args['session'])
if args.get('pause'):
    import os
    from operon import analysis_delegation
    run_step = interpreter._run
    publish = analysis_delegation._publish

    def stop():
        print('ready', flush=True)
        sys.stdin.readline()
        os._exit(77)

    def after_step(*args):
        run_step(*args)
        stop()

    def after_publish(path, obj):
        publish(path, obj)
        if path.parent.name == 'runs':
            stop()

    def after_staging(path, obj):
        publish(path, obj)
        if path.suffix == '.pending':
            stop()

    if args['pause'] == 'step':
        interpreter._run = after_step
    elif args['pause'] == 'staged':
        analysis._publish = after_staging
    else:
        analysis_delegation._publish = after_publish
reply = getattr(peer, args['method'])(*args['params'])
if not args['drop']:
    print(json.dumps(reply))
"""


def test_process_restart_after_lost_ack_and_result(pair, monkeypatch):
    out, peer, (req, plan) = pair
    run, capsule = req['run_id'], req['capsule_id']

    def invoke(method, *params, drop=False, allow_execution=False):
        payload = dict(method=method, params=params, drop=drop, allow_execution=allow_execution,
                       data=str(peer.accounts.data_root), secrets=str(peer.accounts.secrets_root),
                       session=peer.session)
        result = subprocess.run([sys.executable, '-B', '-c', _WORKER], input=json.dumps(payload),
                                timeout=15, capture_output=True, text=True, check=True)
        if drop:
            assert result.stdout == ''
            return None
        return json.loads(result.stdout)

    def refuse(*args, **kwargs):
        pytest.fail('initiator must not execute or load operators during recovery')

    monkeypatch.setattr(analysis, '_catalog', refuse)
    monkeypatch.setattr(interpreter, 'execute', refuse)
    invoke('submit', req, plan, drop=True)
    out = Outbox(Workspace(out.workspace.base.parents[1], {'username': 'alice', 'created_at': 'test'}))
    assert invoke('submit', *out.submission(run, peer.target))['state'] == 'queued'
    invoke('execute', req, drop=True, allow_execution=True)
    assert invoke('execute', req)['state'] == 'succeeded'
    assert invoke('status', req)['state'] == 'succeeded'
    invoke('fetch', req, drop=True)
    check('not_found', out.workspace.result, capsule, run)
    record = out.collect(run, peer.target, invoke('fetch', req))
    assert record['result'].keys() == {'chart', 'report'}
    assert record['steps'][0]['outputs'].keys() == {'groups'}
    assert record['steps'][0]['outputs']['groups'] == [
        {'group': 'A', 'count': 2, 'sum': 8, 'mean': 4},
        {'group': 'B', 'count': 1, 'sum': -2, 'mean': -2},
    ]
    assert out.workspace.list()['capsules'][0]['runs'] == [run]
    assert not list((peer.directory / 'cache').iterdir())


def test_cancel_claim_recovery_and_damaged_requests(pair):
    out, peer, (req, plan) = pair
    run = req['run_id']
    peer.submit(req, plan)
    job = peer.directory / 'jobs' / run
    # Stop after claiming cancellation but before writing its record.
    analysis._publish(job / 'claim.json', {'action': 'cancel'})
    reply = peer.fetch(req)
    assert peer.cancel(req)['state'] == 'cancelled'
    assert peer.fetch(req) == reply
    check('cancelled', out.collect, run, peer.target, reply)
    for path in (job / 'request.json', out.directory / (run + '.json')):
        obj = analysis._read(path)
        obj['request']['target']['account'] = 'other'
        path.write_bytes(analysis._encode(obj))
    check('integrity_error', peer.fetch, req)
    check('integrity_error', out.submission, run, peer.target)


def test_failure_is_retrievable_but_not_exportable(pair):
    out, peer, _ = pair
    capsule = build(out.workspace, 'group,value\nX,bad\n')
    run = out.prepare(capsule, peer.target)
    req, plan = out.submission(run, peer.target)
    peer.submit(req, plan)
    assert peer.execute(req)['state'] == 'failed'
    reply = peer.fetch(req)
    check('step_failed', out.collect, run, peer.target, reply)
    check('step_failed', out.workspace.export, capsule, run)
    assert not list((peer.directory / 'cache').iterdir())


@pytest.mark.parametrize('pause', ['step', 'staged', 'published'])
def test_worker_exit_before_or_after_publication(pair, monkeypatch, pause):
    out, peer, (req, plan) = pair
    run, capsule = req['run_id'], req['capsule_id']
    peer.submit(req, plan)
    payload = dict(method='execute', params=[req], pause=pause, allow_execution=True,
                   data=str(peer.accounts.data_root), secrets=str(peer.accounts.secrets_root),
                   session=peer.session)
    cache = peer.directory / 'cache' / run
    sibling = cache.with_name('run_' + '1' * 32)
    sibling.mkdir(parents=True)
    marker = sibling / 'untouched'
    marker.write_bytes(b'other run')
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('replayed run'))
    with subprocess.Popen([sys.executable, '-B', '-c', _WORKER], text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child, \
            ThreadPoolExecutor(max_workers=1) as reader:
        try:
            child.stdin.write(json.dumps(payload) + '\n')
            child.stdin.flush()
            assert reader.submit(child.stdout.readline).result(timeout=15).strip() == 'ready'
            if pause == 'step':
                assert peer.status(req)['state'] == peer.execute(req)['state'] == 'started'
                assert peer.cancel(req)['state'] == 'cancel_requested'
                check('not_found', peer.fetch, req)
                assert any(cache.iterdir())
            elif pause == 'staged':
                pending = peer.directory / 'running' / (run + '.pending')
                before = {'request': req, 'envelope': analysis._read(pending)['outcome']}
                assert peer.status(req)['state'] == 'started'
                check('not_found', peer.fetch, req)
                assert pending.exists() and cache.exists()
            else:
                assert peer.status(req)['state'] == 'succeeded'
                before = peer.fetch(req)
                assert not cache.exists()
            child.stdin.write('exit\n')
            child.stdin.flush()
            assert child.wait(timeout=10) == 77
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
    # The first fetch after a crash must work without a prior status request.
    reply = peer.fetch(req)
    assert not cache.exists() and marker.read_bytes() == b'other run'
    assert not list((peer.directory / 'running').glob('*.pending'))
    expected = 'failed' if pause == 'step' else 'succeeded'
    assert peer.submit(req, plan)['state'] == peer.execute(req)['state'] == expected
    assert peer.cancel(req)['state'] == expected
    assert peer.fetch(req) == reply
    if pause == 'step':
        assert reply['envelope']['record']['steps'] == []
        check('worker_interrupted', out.collect, run, peer.target, reply)
        check('worker_interrupted', out.workspace.export, capsule, run)
    else:
        assert reply == before
        assert out.collect(run, peer.target, reply)['status'] == 'succeeded'
    assert out.workspace.list()['capsules'][0]['runs'] == [run]


@pytest.mark.parametrize('completed', [0, 1])
def test_cleanup_failure_during_cancellation(pair, monkeypatch, completed):
    out, peer, (req, plan) = pair
    peer.submit(req, plan)
    original = interpreter.execute
    cleanup = interpreter._cleanup
    checks = iter([False] * completed + [True])

    def cancel(*args, **kwargs):
        kwargs['cancelled'] = lambda: next(checks)
        return original(*args, **kwargs)

    def cleanup_error(cache):
        cleanup(cache)
        raise OSError('cleanup failed during cancellation')

    monkeypatch.setattr(interpreter, 'execute', cancel)
    monkeypatch.setattr(interpreter, '_cleanup', cleanup_error)
    assert peer.execute(req)['state'] == 'failed'
    reply = peer.fetch(req)
    record = reply['envelope']['record']
    assert len(record['steps']) == completed
    assert all(step['status'] == 'succeeded' for step in record['steps'])
    assert 'result' not in record
    check('cancellation_cleanup_failed', out.collect, req['run_id'], peer.target, reply)
    check('cancellation_cleanup_failed', out.workspace.export, req['capsule_id'], req['run_id'])
    assert not list((peer.directory / 'cache').iterdir())


def test_unwritable_run_destination_does_not_claim_or_start(pair, monkeypatch):
    _, peer, (req, plan) = pair
    peer.submit(req, plan)
    runs = peer.directory / 'capsules' / req['capsule_id'] / 'runs'
    runs.mkdir(exist_ok=True)
    job = peer.directory / 'jobs' / req['run_id']
    original = analysis.tempfile.NamedTemporaryFile

    def deny(*args, **kwargs):
        if kwargs.get('dir') == runs:
            raise PermissionError('result directory unavailable')
        return original(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(analysis.tempfile, 'NamedTemporaryFile', deny)
        patch.setattr(interpreter, '_prepare', lambda *args: pytest.fail('unexpected preparation'))
        with pytest.raises(PermissionError):
            peer.execute(req)
    assert not (job / 'claim.json').exists()
    assert peer.status(req)['state'] == 'queued'
    assert peer.usage()['usage']['queued'] == 1
    assert peer.execute(req)['state'] == 'succeeded'


@pytest.mark.parametrize('first', ['fetch', 'status', 'submit', 'execute', 'usage'])
@pytest.mark.parametrize('bad_input', [False, True])
def test_recover_delegated_outcome_without_replaying_or_changing_usage(
        pair, monkeypatch, first, bad_input, record_property):
    from operon import analysis_delegation as delegation

    out, peer, (req, plan) = pair
    if bad_input:
        cid = build(out.workspace, 'group,value\nA,bad\n')
        req, plan = out.submission(out.prepare(cid, peer.target), peer.target)
    cid, run = req['capsule_id'], req['run_id']
    peer.submit(req, plan)
    directory = peer.directory / 'capsules' / cid
    path = directory / 'runs' / (run + '.json')
    before = (directory / 'plan.json').read_bytes()
    original = delegation._publish
    outcomes = []

    def unavailable(target, obj):
        if target == path:
            outcomes.append(deepcopy(obj))
            raise OSError('result publication unavailable')
        original(target, obj)

    with monkeypatch.context() as patch:
        patch.setattr(delegation, '_publish', unavailable)
        with pytest.raises(OSError):
            peer.execute(req)
    expected, = outcomes
    assert not path.exists() and not (peer.directory / 'cache' / run).exists()
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('replayed run'))
    peer = Inbox(peer.accounts, peer.target['root_id'], peer.session)
    budget = delegation.compute_usage(peer.accounts, peer.target['root_id'], 'worker')['usage']
    assert not path.exists() and budget['running'] == 1 and budget['reserved_steps'] == 3
    assert budget['interrupted_steps'] == budget['recorded_steps'] == 0
    {'fetch': lambda: peer.fetch(req), 'status': lambda: peer.status(req),
     'execute': lambda: peer.execute(req), 'submit': lambda: peer.submit(req, plan),
     'usage': peer.usage}[first]()
    assert path.read_bytes() == analysis._encode(expected)
    assert not list(peer.directory.rglob('*.pending'))
    assert peer.submit(req, plan)['state'] == peer.execute(req)['state'] == expected['record']['status']
    reply = peer.fetch(req)
    assert reply['envelope'] == expected
    if bad_input:
        check('step_failed', out.collect, run, peer.target, reply)
        check('step_failed', out.workspace.export, cid, run)
    else:
        assert out.collect(run, peer.target, reply) == expected['record']
    usage = peer.usage()['usage']
    assert usage['accepted_runs'] == 1 and usage['recorded_steps'] == len(expected['record']['steps'])
    assert usage['running'] == usage['interrupted_steps'] == usage['reserved_steps'] == 0
    assert (directory / 'plan.json').read_bytes() == before
    assert (out.workspace.capsules / cid / 'runs' / path.name).read_bytes() == path.read_bytes()
    record_property('incoming_recovery', json.dumps(dict(
        first=first, status=expected['record']['status'], capsule=cid, run=run,
        before=budget, after=usage, record_sha256=expected['sha256'], plan_sha256=analysis._digest(plan))))


def test_pending_incoming_outcome_requires_claim_plan_and_matching_publication(pair, monkeypatch):
    from operon import analysis_delegation as delegation

    _, peer, (req, plan) = pair
    run, cid = req['run_id'], req['capsule_id']
    peer.submit(req, plan)
    directory = peer.directory / 'capsules' / cid
    path = directory / 'runs' / (run + '.json')
    job = peer.directory / 'jobs' / run
    claim = job / 'claim.json'
    original = delegation._publish

    def deny(target, obj):
        if target == path:
            raise OSError('cannot publish')
        original(target, obj)

    with monkeypatch.context() as patch:
        patch.setattr(delegation, '_publish', deny)
        with pytest.raises(OSError):
            peer.execute(req)
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('replayed run'))
    pending = peer.directory / 'running' / (run + '.pending')
    data = pending.read_bytes()
    outcome = analysis._read(pending)['outcome']
    old_claim = claim.read_bytes()
    claim.unlink()
    for action in (peer.status, peer.fetch, peer.execute, peer.cancel):
        check('integrity_error', action, req)
    check('integrity_error', peer.usage)
    job.rename(peer.directory / 'hidden')
    check('integrity_error', peer.usage)
    (peer.directory / 'hidden').rename(job)
    claim.write_bytes(analysis._encode({'action': 'cancel'}))
    check('integrity_error', peer.status, req)
    claim.write_bytes(old_claim)
    assert pending.read_bytes() == data
    (directory / 'plan.json').write_bytes(b'{}')
    check('invalid_plan', peer.fetch, req)
    (directory / 'plan.json').write_bytes(analysis._encode(plan))
    for owner, update in [('0' * 64, {}), (analysis._digest(req), {'run_id': 'run_' + '1' * 32}),
                          (analysis._digest(req), {'steps': []})]:
        altered = {**outcome['record'], **update}
        obj = {'record': altered, 'sha256': analysis._digest(altered)}
        wrong = analysis._encode({'outcome': obj, 'sha256': analysis._digest([owner, obj])})
        pending.write_bytes(wrong)
        check('integrity_error', peer.status, req)
        check('integrity_error', peer.submit, req, plan)
        assert not path.exists() and pending.read_bytes() == wrong
    pending.write_bytes(data)
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b'{}')
    check('integrity_error', peer.fetch, req)
    check('usage_unavailable', delegation.compute_usage, peer.accounts, peer.target['root_id'], 'worker')
    assert path.read_bytes() == b'{}' and pending.read_bytes() == data
    path.unlink()
    assert peer.fetch(req)['envelope'] == outcome
    assert path.read_bytes() == analysis._encode(outcome) and not pending.exists()


def test_temporary_storage_error_still_publishes_delegated_outcome(pair, monkeypatch):
    _, peer, (req, plan) = pair
    peer.submit(req, plan)
    link = analysis.os.link
    observed = []

    def deny(source, destination, *args, **kwargs):
        if destination.suffix == '.pending':
            observed.append(analysis._read(source)['outcome'])
            raise OSError('pending write failed')
        return link(source, destination, *args, **kwargs)

    monkeypatch.setattr(analysis.os, 'link', deny)
    assert peer.execute(req)['state'] == 'succeeded'
    assert observed == [peer.fetch(req)['envelope']]
    assert not (peer.directory / 'cache' / req['run_id']).exists()


def test_collect_rejects_unencodable_or_locally_conflicting_return_before_publication(pair):
    out, peer, (req, plan) = pair
    run, cid = req['run_id'], req['capsule_id']
    peer.submit(req, plan)
    peer.execute(req)
    reply = peer.fetch(req)
    path = out.workspace.capsules / cid / 'runs' / (run + '.json')
    for invalid in (float('inf'), '\ud800', object()):
        broken = deepcopy(reply)
        broken['envelope']['record']['result'] = invalid
        check('integrity_error', out.collect, run, peer.target, broken)
        assert not path.exists()
    pending = out.workspace._staging(run)
    analysis._publish(pending, {'outcome': {}})
    for _ in range(2):
        check('integrity_error', out.collect, run, peer.target, reply)
        assert not path.exists() and analysis._read(pending) == {'outcome': {}}
    pending.unlink()
    assert out.collect(run, peer.target, reply) == out.workspace.result(cid, run)


def test_cancellation_can_win_while_destination_is_checked(pair, monkeypatch):
    _, peer, (req, plan) = pair
    peer.submit(req, plan)
    check_destination = peer._runs._check_destination

    def cancel_first(path, binding):
        assert peer.cancel(req)['state'] == 'cancelled'
        check_destination(path, binding)

    monkeypatch.setattr(peer._runs, '_check_destination', cancel_first)
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('unexpected execution'))
    assert peer.execute(req)['state'] == 'cancelled'
    assert peer.fetch(req)['envelope']['record']['steps'] == []
    assert peer.usage()['usage']['recorded_steps'] == 0


_COLLECTOR = r"""
import json, os, sys
from pathlib import Path
from operon.analysis import Workspace
from operon.analysis_delegation import Outbox

data, reply, when = json.load(sys.stdin)
out = Outbox(Workspace(Path(data), {'username': 'alice', 'created_at': 'test'}))
req = reply['request']
link = os.link

def stop(source, target, *args, **kwargs):
    if Path(target).name == req['run_id'] + '.json':
        print(json.dumps(str(source)), flush=True)
        if when == 'after':
            link(source, target, *args, **kwargs)
        os._exit(79)
    return link(source, target, *args, **kwargs)

os.link = stop
out.collect(req['run_id'], req['target'], reply)
"""


@pytest.mark.parametrize('when', ['before', 'after'])
@pytest.mark.parametrize('cancelled', [False, True])
def test_collect_after_process_exit_keeps_only_verified_result(pair, when, cancelled, monkeypatch, record_property):
    from pathlib import Path

    out, peer, (req, plan) = pair
    run, cid = req['run_id'], req['capsule_id']
    peer.submit(req, plan)
    (peer.cancel if cancelled else peer.execute)(req)
    reply = peer.fetch(req)
    blob = analysis._encode(reply['envelope'])
    path = out.workspace.capsules / cid / 'runs' / (run + '.json')
    path.parent.mkdir(exist_ok=True)
    neighbor = path.with_name('tmp-unrelated')
    neighbor.write_bytes(blob)
    proc = subprocess.run([sys.executable, '-B', '-c', _COLLECTOR], capture_output=True,
                          input=json.dumps([str(out.workspace.data), reply, when]), text=True, timeout=20)
    assert proc.returncode == 79, proc.stderr
    stage = Path(json.loads(proc.stdout))
    assert stage != path and stage != neighbor and stage.read_bytes() == blob
    assert path.exists() == (when == 'after')
    assert out.workspace.list()['capsules'][0]['runs'] == ([run] if when == 'after' else [])
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **kw: pytest.fail('unexpected replay'))

    def collect(_):
        again = Outbox(out.workspace)
        if cancelled:
            check('cancelled', again.collect, run, peer.target, reply)
        else:
            assert again.collect(run, peer.target, reply) == reply['envelope']['record']

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(collect, range(4)))
    assert not stage.exists() and neighbor.read_bytes() == path.read_bytes() == blob
    assert out.workspace.list()['capsules'][0]['runs'] == [run]
    assert out.workspace._plan(cid)[0] == plan and peer.fetch(req) == reply
    record_property('collection_recovery', json.dumps(dict(
        when=when, cancelled=cancelled, run=run, capsule=cid, exit_code=proc.returncode,
        concurrent_retries=4, plan_sha256=analysis._digest(plan), envelope_sha256=analysis._digest(reply['envelope']),
        staging_retired=not stage.exists(), unrelated_preserved=neighbor.read_bytes() == blob)))


def test_collect_preserves_incomplete_and_conflicting_staging(pair):
    out, peer, (req, plan) = pair
    run, cid = req['run_id'], req['capsule_id']
    peer.submit(req, plan)
    peer.execute(req)
    reply = peer.fetch(req)
    blob = analysis._encode(reply['envelope'])
    dest = out.workspace.capsules / cid / 'runs' / (run + '.json')
    stage = dest.with_suffix('.receiving')
    stage.parent.mkdir(exist_ok=True)
    for content in (blob[:91], b'{}'):
        stage.write_bytes(content)
        check('integrity_error', out.collect, run, peer.target, reply)
        assert stage.read_bytes() == content and not dest.exists()
    stage.write_bytes(blob)
    dest.write_bytes(b'{}')
    check('integrity_error', out.collect, run, peer.target, reply)
    assert stage.read_bytes() == blob and dest.read_bytes() == b'{}'
    dest.unlink()
    out.collect(run, peer.target, reply)
    assert dest.read_bytes() == blob and not stage.exists()


@pytest.mark.parametrize('when', ['fsync', 'before', 'after', 'resume'])
def test_collect_io_error_preserves_only_the_previous_attempt(pair, monkeypatch, when):
    out, peer, (req, plan) = pair
    run, cid = req['run_id'], req['capsule_id']
    peer.submit(req, plan)
    peer.execute(req)
    reply = peer.fetch(req)
    blob = analysis._encode(reply['envelope'])
    dest = out.workspace.capsules / cid / 'runs' / (run + '.json')
    stage = dest.with_suffix('.receiving')
    if when == 'resume':
        stage.parent.mkdir(exist_ok=True)
        stage.write_bytes(blob)
    link = analysis.os.link

    def unavailable(*args):
        if when == 'after':
            link(*args)
        raise OSError('write failed')

    with monkeypatch.context() as patch:
        patch.setattr(analysis.os, 'fsync' if when == 'fsync' else 'link', unavailable)
        with pytest.raises(OSError, match='write failed'):
            out.collect(run, peer.target, reply)
    assert dest.exists() == (when == 'after')
    assert stage.exists() == (when == 'resume')
    if stage.exists():
        assert stage.read_bytes() == blob
    out.collect(run, peer.target, reply)
    assert dest.read_bytes() == blob and not stage.exists()

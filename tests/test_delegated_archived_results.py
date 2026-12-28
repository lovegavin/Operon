"""Read-only collection of previously published runs per docs/protocol/capsule-run.md."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from operon import analysis
from operon.accounts import Accounts
from runtime_assets import install
from operon.analysis_delegation import Inbox, Outbox, _stored
from operon.analysis_queue import LocalQueue
from operon.capsules import frozen, interpreter
from operon.root_remote import RemoteAdapter
from src.web.v0 import create_app
from test_analysis_delegation import check
from test_analysis_surfaces import analysts
from test_compute_receive import _allocate, _call, receiver
from test_compute_transfer_live import _limits, service
from test_frozen import repack
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def endpoints(tmp_path, receiver):
    root, accounts, _, request, plan = receiver
    target = request['target']
    _allocate(accounts, target)
    peer = Inbox(accounts, target['root_id'], accounts.issue_remote_session('worker')['session_token'])
    source = Accounts(tmp_path / 'source/data', tmp_path / 'source/secrets')
    queue = LocalQueue(source, source.create('alice')['account'])
    return root, peer, queue, Outbox(queue.workspace), plan


def _archive(out, plan):
    install(out.workspace.data)
    current = plan['capsule_id']
    analysis._publish(out.workspace.capsules / current / 'plan.json', plan)
    row = out.workspace.run(current, retain_forms=True)
    old = repack({key: text for key, text in plan['files'].items() if key != frozen.ASSET_PLAN})
    record = dict(row, capsule_id=old['capsule_id'], run_id='run_' + '1' * 32)
    return analysis._encode(old), analysis._encode(dict(record=record, sha256=analysis._digest(record)))


def _iris(source):
    from test_replay_results import ARCHIVED_IRIS, _archived_iris
    from test_table_observations import _input

    folder = Path(os.environ['OPERON_TEST_TABLES_110_IRIS']) / source
    _, raw, records = _archived_iris(folder, ARCHIVED_IRIS[source], _input('iris'))
    return raw, records[sorted(records)[0]]


def _seed(peer, out, raw, body, resume=None):
    row = json.loads(body)['record']
    cap, run = row['capsule_id'], row['run_id']
    request = dict(target=peer.target, capsule_id=cap, run_id=run)
    if row.get('retain_forms'):
        request['retain_forms'] = True
    if resume:
        request['resume'] = resume
    for base in (peer.directory, out.workspace.base):
        plan = base / 'capsules' / cap / 'plan.json'
        if not plan.exists():
            plan.parent.mkdir(parents=True)
            plan.write_bytes(raw)
    job = peer.directory / 'jobs' / run
    analysis._publish(job / 'request.json', _stored(request, bind_retention=False))
    analysis._publish(job / 'claim.json', {'action': 'execute'})
    analysis._publish(out.directory / (run + '.json'), _stored(request, bind_retention=False))
    result = peer.directory / 'capsules' / cap / 'runs' / (run + '.json')
    result.parent.mkdir(exist_ok=True)
    result.write_bytes(body)
    return request, result


def _snapshot(root):
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob('*') if p.is_file()}


def _forbid_work(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('Recovery, checkpoint admission or execution on archived plan')

    monkeypatch.setattr(Inbox, '_terminal', forbidden)
    monkeypatch.setattr(analysis._RunStorage, '_resume', forbidden)
    monkeypatch.setattr(interpreter, '_prepare', forbidden)
    monkeypatch.setattr(interpreter, '_run', forbidden)


def _interruption(peer, body):
    row = json.loads(body)['record']
    return peer._runs._interruption(row['capsule_id'], row['run_id'], row['revision'], row['steps'][:1],
                                    retain_forms=row.get('retain_forms', False))


_requires_exports = pytest.mark.skipif(not os.getenv('OPERON_TEST_TABLES_110_IRIS'),
                                       reason='Requires both 1.1.0 Iris Studio exports')


@pytest.mark.parametrize('source', ['without-asset-plan', pytest.param('windows-ui', marks=_requires_exports),
                                    pytest.param('linux-ui-zh', marks=_requires_exports)])
@pytest.mark.parametrize('interrupted', [False, True], ids=['original-success', 'simulated-interruption'])
def test_collect_published_only_after_upgrade(endpoints, source, interrupted, monkeypatch, record_property):
    root, peer, queue, out, plan = endpoints
    raw, original = _archive(out, plan) if source == 'without-asset-plan' else _iris(source)
    body = analysis._encode(_interruption(peer, original)) if interrupted else original
    request, published = _seed(peer, out, raw, body)
    cap, run = request['capsule_id'], request['run_id']
    final = out.workspace.capsules / cap / 'runs' / published.name
    state = 'failed' if interrupted else 'succeeded'
    _forbid_work(monkeypatch)
    before = _snapshot(peer.directory)
    job, = queue.jobs(expanded=True)['jobs']
    assert job['state'] == 'unconfirmed' and not job['collected'] and not final.exists()
    usage = peer.usage()['usage']
    assert usage['accepted_runs'] == 1 and usage['interrupted_steps' if interrupted else 'recorded_steps'] == 3
    assert peer.status(request) == {**request, 'state': state}
    assert peer.fetch(request) == dict(request=request, envelope=json.loads(body))
    calls = []

    class Transport:
        def compute(self, target, method, sent):
            assert target == 'lab' and method in ('status', 'fetch') and sent == request
            calls.append(method)
            return _call(client, dict(remote_session=peer.session, method=method, request=sent))

    with TestClient(create_app(root, accept_capsules=True), base_url='https://localhost') as client:
        for _ in range(2):
            reply = out.transfer(Transport(), 'collect', target='lab', expected_root_id=peer.target['root_id'],
                                 expected_account='worker', run=run)
            assert reply['collected'] and reply['state'] == state and final.read_bytes() == body
            current = _snapshot(final.parent.parent)
            if len(calls) == 2:
                collected = current
            assert current == collected
        assert calls == ['status', 'fetch'] * 2
        job, = queue.jobs(expanded=True)['jobs']
        assert job['collected'] and job['state'] == state and job['completed'] == (1 if interrupted else 3)
        if interrupted:
            check('worker_interrupted', out.workspace.result, cap, run)
            visible = out.workspace.result(cap, run, include_failed=True)['record']
            assert visible['status'] == 'failed' and 'checkpoint' not in visible and 'result' not in visible
        else:
            assert out.workspace.result(cap, run) == json.loads(original)['record']
        check('invalid_plan', peer.submit, request, json.loads(raw))
        check('invalid_plan', peer.execute, request)
        check('invalid_plan', peer.cancel, request)
        check('invalid_plan', out.submission, run, peer.target)
        check('invalid_plan', out.prepare, cap, peer.target, 'another')
        check('invalid_plan', lambda: out.prepare(cap, peer.target, resume_from=run))
        check('invalid_plan', out.workspace.run, cap, 'again', run)
        assert peer.usage()['usage'] == usage and _snapshot(peer.directory) == before
        assert _snapshot(final.parent.parent) == collected
        peer.accounts.set_compute_grant('worker', peer.target['root_id'], granted=False, actor='owner')
        for method in ('status', 'fetch'):
            _call(client, dict(remote_session=peer.session, method=method, request=request), 'permission_denied')
    record_property('archived_delegation', json.dumps(dict(
        source=source, simulated_interruption=interrupted, capsule=cap, run=run, state=state, usage=usage,
        plan_sha256=hashlib.sha256(raw).hexdigest(), original_sha256=hashlib.sha256(original).hexdigest(),
        collected_sha256=hashlib.sha256(final.read_bytes()).hexdigest(), methods=calls,
        receiver_unchanged=True, work_attempts=0)))


def test_archived_pending_or_conflicting_records_never_recovered(endpoints, monkeypatch):
    _, peer, _, out, plan = endpoints
    raw, body = _archive(out, plan)
    request, published = _seed(peer, out, raw, body)
    _forbid_work(monkeypatch)
    run = request['run_id']
    obj = json.loads(body)
    pending = peer._runs._staging(run)
    analysis._publish(pending, dict(outcome=obj, sha256=analysis._digest([analysis._digest(request), obj])))
    before = _snapshot(peer.directory)
    assert peer.status(request)['state'] == 'succeeded' and peer.fetch(request)['envelope'] == obj
    assert _snapshot(peer.directory) == before
    published.write_bytes(analysis._encode(_interruption(peer, body)))
    before = _snapshot(peer.directory)
    for read in (peer.status, peer.fetch):
        check('integrity_error', read, request)
    assert _snapshot(peer.directory) == before
    published.unlink()
    before = _snapshot(peer.directory)
    for read in (peer.status, peer.fetch):
        check('invalid_plan', read, request)
    check('invalid_plan', out._observe, request, dict(request, state='started'))
    assert not (out.directory / (run + '.progress')).exists()
    assert _snapshot(peer.directory) == before


def test_integrity_and_original_account_bound_to_archived_failure(endpoints, monkeypatch):
    _, peer, _, out, plan = endpoints
    raw, body = _archive(out, plan)
    obj = _interruption(peer, body)
    request, published = _seed(peer, out, raw, analysis._encode(obj))
    cap, run = request['capsule_id'], request['run_id']
    _forbid_work(monkeypatch)
    changed = {key: value for key, value in request.items() if key != 'retain_forms'}
    check('request_conflict', peer.status, changed)
    check('request_conflict', peer.fetch, changed)
    check('integrity_error', out.collect, run, peer.target, dict(request=changed, envelope=obj))
    check('target_changed', out.collect, run, dict(peer.target, account='other'), peer.fetch(request))
    altered = deepcopy(obj)
    record = altered['record']
    record['checkpoint_scope'] = analysis._digest('another account')
    record['checkpoint_sha256'] = interpreter.checkpoint_digest(record)
    altered['sha256'] = analysis._digest(record)
    for invalid in (dict(obj, sha256='0' * 64), altered):
        published.write_bytes(analysis._encode(invalid))
        check('integrity_error', peer.status, request)
        check('integrity_error', peer.fetch, request)
        check('integrity_error', out.collect, run, peer.target, dict(request=request, envelope=invalid))
        assert not (out.workspace.capsules / cap / 'runs' / published.name).exists()


def test_historical_reused_prefix_checked_without_checkpoint_admission(endpoints, monkeypatch):
    _, peer, _, out, plan = endpoints
    raw, body = _archive(out, plan)
    obj = _interruption(peer, body)
    parent, source = _seed(peer, out, raw, analysis._encode(obj))
    resume = dict(run_id=parent['run_id'], count=1, sha256=obj['sha256'])
    row = dict(json.loads(body)['record'], run_id='run_' + '2' * 32,
               resume_from=parent['run_id'], resume_sha256=obj['sha256'], reused_steps=1)
    child, published = _seed(peer, out, raw, analysis._encode(dict(record=row, sha256=analysis._digest(row))), resume)
    _forbid_work(monkeypatch)
    before = _snapshot(peer.directory)
    usage = peer.usage()['usage']
    assert usage['accepted_runs'] == 2 and usage['interrupted_steps'] == 3 and usage['recorded_steps'] == 2
    check('integrity_error', out.collect, child['run_id'], peer.target, peer.fetch(child))
    check('worker_interrupted', out.collect, parent['run_id'], peer.target, peer.fetch(parent))
    assert out.collect(child['run_id'], peer.target, peer.fetch(child)) == row
    assert out.workspace.result(child['capsule_id'], child['run_id']) == row
    assert _snapshot(peer.directory) == before
    assert published.exists()
    source.unlink()
    check('integrity_error', peer.fetch, child)
    check('integrity_error', peer.usage)
    assert not source.exists()


def _live_archive(tmp_path, service, monkeypatch, *, interrupted=False):
    remote, pin, _ = service
    remote.set_compute_grant('worker', pin, granted=True, actor='chief')
    _limits(remote, pin, runs=1, steps=3)
    peer = Inbox(remote, pin, remote.issue_remote_session('worker')['session_token'])
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    alice, = accounts.list(only='alice')
    out = Outbox(analysis.Workspace(accounts.data_root, alice))
    raw, body = _iris('linux-ui-zh' if interrupted else 'windows-ui')
    if interrupted:
        body = analysis._encode(_interruption(peer, body))
    request, _ = _seed(peer, out, raw, body)
    _forbid_work(monkeypatch)
    adapter = RemoteAdapter(tmp_path, tmp_path / 'data', actor='alice')
    access = adapter.login('lab', 'Worker-Test-12345', 'worker')
    usage = access['quota']['usage']
    assert not access['analysis_submission'] and usage['interrupted_steps' if interrupted else 'recorded_steps'] == 3
    return peer, out, request, body


@_requires_exports
def test_archived_collect_across_surfaces_over_https(analysts, service, tmp_path, monkeypatch, record_property):
    alice, bob = analysts
    _, pin, wire = service
    peer, out, request, body = _live_archive(tmp_path, service, monkeypatch)
    before = _snapshot(peer.directory)
    run, cap = request['run_id'], request['capsule_id']
    destination = dict(target='lab', expected_root_id=pin, expected_account='worker')
    bob.http('collect', **destination, run=run, error='not_found')
    alice.http('review', **destination, capsule=cap, error='invalid_plan')
    for read in (alice.cli, alice.http, alice.mcp):
        receipt = read('collect', **destination, run=run)
        assert receipt['collected'] and receipt['state'] == 'succeeded'
        assert read('result', capsule=cap, run=run) == json.loads(body)['record']
    final = out.workspace.capsules / cap / 'runs' / (run + '.json')
    assert final.read_bytes() == body and _snapshot(peer.directory) == before
    calls = [method for method, _ in wire if method not in ('root.info', 'auth.login', 'compute.access')]
    assert calls == ['status', 'fetch'] * 3 and all(digest is None for _, digest in wire)
    record_property('archived_https', json.dumps(dict(
        source='windows-ui', capsule=cap, run=run, methods=calls, surfaces=['cli', 'http', 'mcp'],
        collected_sha256=hashlib.sha256(final.read_bytes()).hexdigest(), work_attempts=0)))


def _canvas(request):
    _, _, original, _ = _live_archive(
        request.getfixturevalue('tmp_path'), request.getfixturevalue('service'),
        request.getfixturevalue('monkeypatch'), interrupted=request.getfixturevalue('interrupted'))
    run, cap = original['run_id'], original['capsule_id']
    return f'/* canvas */\nconst run={json.dumps(run)}, cap={json.dumps(cap)};\n' + r"""
      const frame = doc.defaultView.frameElement;
      frame.width = 1280;
      frame.height = 900;
      const c = id => doc.getElementById('canvas-' + id);
      const job = () => c('job-list')?.querySelector('[data-run="' + run + '"]');
      await wait('pending transfer', () => job()?.dataset.state === 'unconfirmed');
      job().click();
      await wait('collect button', () => c('refresh')?.getClientRects().length && !c('refresh').disabled);
      check(c('receipt').dataset.capsule === cap, 'original capsule');
      c('refresh').click();
      await wait('verified record', () => c('log-json') || c('receipt').querySelector('.error-text'));
      const state = c('receipt').dataset.state;
      check(c('log-json') && !c('resume') && !c('rerun') && !c('retry-remote'), 'read-only archived receipt');
      await observe({state, run, cap, completed:c('progress').value, total:c('progress').max,
        outputs:!!c('outputs'), steps:c('steps').querySelectorAll('[data-step]').length});
    """


@_requires_exports
@pytest.mark.parametrize('live_studio', [_canvas], indirect=True, ids=['archived'])
@pytest.mark.parametrize('interrupted', [False, True], ids=['original-success', 'simulated-interruption'])
def test_canvas_collects_archived_job_without_resubmission(
        live_studio, service, tmp_path, interrupted, record_property):
    observations, _, _, _ = live_studio
    observed = observations.get(timeout=45)
    assert 'error' not in observed, observed
    assert observed['state'] == ('failed' if interrupted else 'succeeded')
    assert observed['completed'] == observed['steps'] == (1 if interrupted else 3)
    assert observed['total'] == 3 and observed['outputs'] is not interrupted
    remote, _, wire = service
    calls = [name for name, _ in wire if name not in ('root.info', 'auth.login', 'compute.access')]
    assert calls == ['status', 'fetch']
    name = f"*/capsules/{observed['cap']}/runs/{observed['run']}.json"
    published, = (remote.data_root / 'incoming').glob(name)
    final, = (tmp_path / 'data/analysis').glob(name)
    assert published.read_bytes() == final.read_bytes()
    record_property('archived_canvas', json.dumps(dict(
        **observed, methods=calls, simulated_interruption=interrupted,
        collected_sha256=hashlib.sha256(final.read_bytes()).hexdigest(), work_attempts=0)))

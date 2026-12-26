"""Frozen step receipts and explicit reuse under docs/protocol/capsule-run.md."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from operon import analysis, analysis_queue, mcp_server
from operon.accounts import Accounts
from operon.analysis_queue import work_once
from operon.capsules import interpreter
from test_analysis_delegation import pair
from test_analysis_queue import build, failure, local, stored
from test_analysis_surfaces import analysts


def _fail_at(monkeypatch, number):
    execute = interpreter._run
    called = []

    def run(*args):
        called.append(args[1][0]['operator_id'])
        if len(called) == number:
            raise ValueError('stopped for checkpoint test')
        return execute(*args)

    monkeypatch.setattr(interpreter, '_run', run)
    return called


def _parent(ws, capsule, monkeypatch, number=2):
    with monkeypatch.context() as patch:
        calls = _fail_at(patch, number)
        first = failure('step_failed', ws.run, capsule, 'prior').details
        assert failure('step_failed', ws.run, capsule, 'prior').details == first
        assert len(calls) == number
        return first['run_id']


def test_explicit_resume_cli_http_mcp_and_start_over(analysts, monkeypatch, tmp_path, record_property):
    alice, bob = analysts
    first = alice.cli('group', csv='dept,sales\nA,3\nB,4\nA,5\n', group='dept', value='sales')
    capsule = first['capsule_id']
    with monkeypatch.context() as patch:
        calls = _fail_at(patch, 2)
        failed = alice.http('run', capsule=capsule, request_id='parent', error='step_failed')['detail']
        assert calls == ['table.group', 'chart.bar']
    old = failed['run_id']
    assert alice.cli('export', capsule=capsule, run=old, error='step_failed')['details']['checkpoint'] == {
        'completed': 1, 'total': 3, 'remote': False}
    request = dict(capsule=capsule, resume_from=old, request_id='continue')
    bob.http('run', **request, error='not_found')
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    restricted = accounts.issue_mcp_key('alice', scope='analysis.run')['key']
    denied = mcp_server.dispatch_tool(tmp_path, restricted, 'analysis.run', request)
    assert denied['error']['code'] == 'scope_denied'
    with monkeypatch.context() as patch:
        calls = _fail_at(patch, 100)
        resumed = alice.mcp('run', **request)
        assert alice.http('run', **request) == alice.cli('run', **request) == resumed
        assert calls == ['chart.bar', 'report.summary']
        alice.cli('run', capsule=capsule, request_id='continue', error='request_conflict')
        full = alice.cli('run', capsule=capsule, request_id='restart')
        assert calls[2:] == ['table.group', 'chart.bar', 'report.summary']
    assert resumed['resume_from'] == old and resumed['reused_steps'] == 1
    assert 'resume_from' not in full and len({old, first['run_id'], resumed['run_id'], full['run_id']}) == 4
    assert full['steps'] == resumed['steps'] == first['steps']
    assert full['result'] == resumed['result'] == first['result']
    assert alice.mcp('export', capsule=capsule, run=resumed['run_id'])['files'] == alice.http(
        'export', capsule=capsule, run=full['run_id'])['files']
    record_property('resume_surfaces', json.dumps(dict(capsule=capsule, parent=old, resume=resumed['run_id'],
                    rerun=full['run_id'], prefix=resumed['reused_steps'], calls=calls,
                    steps=resumed['steps'], result=full['result_sha256'])))


_KILL = """
import sys, time
from pathlib import Path
from operon.accounts import Accounts
from operon.analysis import Workspace
from operon.analysis_queue import work_once
from operon.capsules import interpreter
root, capsule, mode, parent = sys.argv[1:]
root = Path(root)
accounts = Accounts(root / 'data', root / 'secrets')
ws = Workspace(accounts.data_root, accounts._peer_account('alice'))
def pause():
    (root / 'paused').touch()
    time.sleep(120)
original = interpreter._run
def start(*args):
    if args[1][0]['operator_id'] == 'chart.bar':
        pause()
    return original(*args)
interpreter._run = start
if parent:
    interpreter._prepare = lambda *args: pause()
if mode == 'queued':
    work_once(accounts)
else:
    ws.run(capsule, 'kill' if mode == 'named' else None, parent or None)
"""


@pytest.mark.parametrize('mode', ['named', 'anonymous', 'queued'])
@pytest.mark.parametrize('preparing', [False, True])
def test_worker_killed_restart_and_explicit_resume(local, mode, preparing, tmp_path, monkeypatch, record_property):
    accounts, user, queue, ws, capsule = local
    directory = ws.capsules / capsule
    frozen = (directory / 'plan.json').read_bytes()
    parent = _parent(ws, capsule, monkeypatch) if preparing else None
    if mode == 'queued':
        run = queue.submit(capsule, 'kill', parent)['run_id']
    args = [sys.executable, '-B', '-c', _KILL, str(tmp_path), capsule, mode, parent or '']
    with subprocess.Popen(args, cwd=Path(__file__).resolve().parents[1]) as worker:
        try:
            deadline = time.monotonic() + 30
            while not (tmp_path / 'paused').exists():
                assert worker.poll() is None and time.monotonic() < deadline
                time.sleep(.02)
            if mode != 'queued':
                marker, = (ws.base / 'running').glob('*.json')
                run = analysis._read(marker)['run_id']
            else:
                status = queue.status(run)
                assert status['state'] == 'started'
                if preparing:
                    assert 'progress' not in status
                else:
                    assert status['progress'] == dict(completed=1, total=3, current=2, operator={'library_id': 'tables', 'library_version': '1.1.0', 'operator_id': 'chart.bar'}, reused=0)
            assert not work_once(accounts)
            assert not (directory / 'runs' / (run + '.json')).exists()
        finally:
            worker.kill()
            worker.wait(timeout=15)
    ws = analysis.Workspace(accounts.data_root, user)
    with monkeypatch.context() as patch:
        patch.setattr(interpreter, '_run', lambda *a: pytest.fail('unexpected automatic replay'))
        assert work_once(accounts) and not work_once(accounts)
        details = failure('worker_interrupted', ws.result, capsule, run).details
        if mode == 'named':
            failure('worker_interrupted', ws.run, capsule, 'kill', parent)
        assert not ws._progress(run).exists() and not list((ws.base / 'cache').iterdir())
    path = directory / 'runs' / (run + '.json')
    before = path.read_bytes()
    interrupted = stored(ws, capsule, run)
    assert interrupted['status'] == 'failed' and 'result' not in interrupted
    if preparing:
        assert interrupted['resume_from'] == parent and interrupted['reused_steps'] == 0
        assert not interrupted['steps'] and 'checkpoint' not in details
        failure('resume_unavailable', ws.run, capsule, 'empty', run)
        return
    assert details['checkpoint'] == {'completed': 1, 'total': 3, 'remote': False}
    assert len(interrupted['steps']) == 1
    calls = _fail_at(monkeypatch, 100)
    prepare = interpreter._prepare
    prepared = []

    def observe(*args):
        prepared.append(args[1]['operator_id'])
        assert not calls
        return prepare(*args)

    monkeypatch.setattr(interpreter, '_prepare', observe)
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('unexpected library lookup'))
    new = queue.submit(capsule, 'continue', run)['run_id']
    failure('request_conflict', queue.submit, capsule, 'continue')
    assert work_once(accounts) and not work_once(accounts)
    assert queue.submit(capsule, 'continue', run)['run_id'] == new != run
    result = ws.result(capsule, new)
    assert result['steps'][:1] == interrupted['steps']
    assert result['resume_from'] == run and result['reused_steps'] == 1
    assert calls == ['chart.bar', 'report.summary'] and len(prepared) == 3
    assert not list((ws.base / 'cache').iterdir())
    assert before == path.read_bytes() and frozen == (directory / 'plan.json').read_bytes()
    record_property('process_resume', json.dumps(dict(mode=mode, capsule=capsule, parent=run, new=new,
                    checkpoint=interrupted['checkpoint_sha256'], parent_sha256=hashlib.sha256(before).hexdigest(),
                    prepared=prepared, calls=calls, reused=result['reused_steps'], result=result['result_sha256'])))


@pytest.mark.parametrize('change', ['output', 'chain', 'missing', 'order', 'count', 'root', 'account', 'capsule'])
def test_source_must_be_intact_and_owned(local, monkeypatch, tmp_path, change):
    accounts, user, queue, ws, capsule = local
    run = _parent(ws, capsule, monkeypatch, 3)
    path = ws.capsules / capsule / 'runs' / (run + '.json')
    obj = analysis._read(path)
    record = obj['record']
    code = 'integrity_error'
    if change in ('root', 'account', 'capsule'):
        if change == 'root':
            ws = analysis.Workspace(tmp_path / 'different-root', user)
            assert build(ws) == capsule
        elif change == 'account':
            ws = analysis.Workspace(accounts.data_root, {**user, 'created_at': 'replacement'})
            assert build(ws) == capsule
        else:
            capsule = build(ws, csv='group,value\nY,8\n')
            record['capsule_id'] = capsule
        path = ws.capsules / capsule / 'runs' / (run + '.json')
        path.parent.mkdir(exist_ok=True)
        if change != 'capsule':
            code = 'resume_unavailable'
    elif change == 'output':
        step = record['steps'][0]
        step['outputs']['groups'][0]['count'] = True
        step['outputs_sha256'] = analysis._digest(step['outputs'])
    elif change == 'chain':
        record['checkpoint_sha256'] = 'c' * 64
    elif change == 'missing':
        record['steps'].pop(1)
        record['checkpoint_count'] -= 1
    elif change == 'order':
        record['steps'].reverse()
    else:
        record['checkpoint_count'] = True
    obj['sha256'] = analysis._digest(record)
    path.write_bytes(analysis._encode(obj))
    monkeypatch.setattr(interpreter, '_prepare', lambda *a: pytest.fail('started before verification'))
    failure(code, ws.run, capsule, 'continue', run)
    if change in ('root', 'account'):
        assert 'checkpoint' not in failure('step_failed', ws.result, capsule, run).details
    assert list(path.parent.iterdir()) == [path]


def test_remote_checkpoint_hint_requires_matching_outgoing_request(pair, monkeypatch):
    out, peer, (request, plan) = pair
    run, capsule = request['run_id'], request['capsule_id']
    _fail_at(monkeypatch, 2)
    peer.submit(request, plan)
    assert peer.execute(request)['state'] == 'failed'
    failure('step_failed', out.collect, run, peer.target, peer.fetch(request))
    lookup = (out.workspace.result, capsule, run)
    assert failure('step_failed', *lookup).details['checkpoint'] == {'completed': 1, 'total': 3, 'remote': True}
    path = out.directory / (run + '.json')
    for changed in (dict(request, target=dict(request['target'], binding='changed')),
                    dict(request, capsule_id='cap_' + 'c' * 64), dict(request, run_id='run_' + 'a' * 32)):
        path.write_bytes(analysis._encode({'request': changed, 'sha256': analysis._digest(changed)}))
        assert 'checkpoint' not in failure('step_failed', *lookup).details
    path.unlink()
    assert 'checkpoint' not in failure('step_failed', *lookup).details


_BREAK_REPLACE = r"""
import json, os, sys
from pathlib import Path
from operon.accounts import Accounts
from operon.analysis_delegation import Inbox
from operon.analysis_queue import work_once

opts = json.load(sys.stdin)
accounts = Accounts(Path(opts['data']), Path(opts['secrets']))
replace = os.replace
def interrupt(src, dst, *args, **kwargs):
    if Path(dst).suffix == '.progress':
        snap = json.loads(Path(src).read_bytes())
        if not snap['running'] and len(snap['outcome']['record']['steps']) == 2:
            print(Path(src).name, flush=True)
            os._exit(78)
    return replace(src, dst, *args, **kwargs)
os.replace = interrupt
if 'job' in opts:
    Inbox(accounts, 'root-b', opts['session']).dispatch(opts['job'])
else:
    work_once(accounts)
"""


@pytest.mark.parametrize('remote', [False, True], ids=['queued', 'receiver'])
def test_kill_before_checkpoint_replacement(remote, request, monkeypatch, record_property):
    if remote:
        _, peer, (job, plan) = request.getfixturevalue('pair')
        peer.submit(job, plan)
        run, capsule = job['run_id'], job['capsule_id']
        accounts, base, binding = peer.accounts, peer.directory, analysis._digest(job)
    else:
        accounts, _, queue, ws, capsule = request.getfixturevalue('local')
        run = queue.submit(capsule, 'partial')['run_id']
        base, binding = ws.base, analysis._digest(queue._lookup(run))
    opts = dict(data=str(accounts.data_root), secrets=str(accounts.secrets_root))
    if remote:
        opts.update(job=job, session=peer.session)
    proc = subprocess.run([sys.executable, '-B', '-c', _BREAK_REPLACE], input=json.dumps(opts),
                          text=True, capture_output=True, timeout=30, cwd=Path(__file__).resolve().parents[1])
    assert proc.returncode == 78, proc.stderr
    root = base / 'running'
    scratch = root / proc.stdout.strip()
    live = root / (run + '.progress')
    prefix = analysis._read(live)['outcome']['record']['steps']
    staged = analysis._read(scratch)['outcome']['record']['steps']
    assert len(prefix) == 1 and len(staged) == 2 and staged[:1] == prefix
    foreign = root / ('.' + analysis._digest([run, '0' * 64]) + '.tmp')
    foreign.write_bytes(b'keep')
    monkeypatch.setattr(interpreter, 'execute', lambda *a, **k: pytest.fail('unexpected automatic replay'))
    if remote:
        assert peer.status(job)['state'] == 'failed'
        record = peer.fetch(job)['envelope']['record']
    else:
        assert work_once(accounts) and not work_once(accounts)
        record = stored(ws, capsule, run)
    assert record['error']['code'] == 'worker_interrupted' and record['steps'] == prefix and 'result' not in record
    assert record['checkpoint_count'] == 1 and record['run_id'] == run and record['capsule_id'] == capsule
    remaining = sorted(item.name for item in root.iterdir())
    record_property('partial_checkpoint', json.dumps(dict(remote=remote, record=record, staged=staged,
                    scratch=scratch.name, binding=binding, remaining=remaining, acceptance=False)))
    assert remaining == [foreign.name] and foreign.read_bytes() == b'keep'
    assert scratch.name == '.' + analysis._digest([run, binding]) + '.tmp'
    assert not any((base / 'cache').iterdir())


@pytest.mark.parametrize('before_claim', [True, False])
def test_checkpoint_does_not_overwrite_existing_draft(local, monkeypatch, before_claim):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, 'collision')['run_id']
    binding = analysis._digest(queue._lookup(run))
    draft = ws.base / 'running' / ('.' + analysis._digest([run, binding]) + '.tmp')
    draft.parent.mkdir(exist_ok=True)
    original = analysis._create

    def collide(path, obj, **kwargs):
        if path.suffix == '.progress':
            draft.write_bytes(b'unknown')
        return original(path, obj, **kwargs)

    monkeypatch.setattr(interpreter, '_run', lambda *a: pytest.fail('unexpected execution'))
    if before_claim:
        draft.write_bytes(b'unknown')
        assert not work_once(accounts)
        assert queue.status(run)['state'] == 'queued'
    else:
        monkeypatch.setattr(analysis, '_create', collide)
        assert work_once(accounts) and not work_once(accounts)
        failure('checkpoint_failed', ws.result, capsule, run)
    assert draft.read_bytes() == b'unknown'


def test_checkpoint_io_failure_stops_before_next_step(local, monkeypatch):
    _, _, _, ws, capsule = local
    original = analysis._create
    calls = _fail_at(monkeypatch, 100)

    def deny(path, obj, **kwargs):
        if path.suffix == '.progress' and not obj['running']:
            raise OSError('storage full')
        return original(path, obj, **kwargs)

    monkeypatch.setattr(analysis, '_create', deny)
    error = failure('checkpoint_failed', ws.run, capsule)
    assert calls == ['table.group']
    run = error.details['run_id']
    assert 'checkpoint' not in failure('checkpoint_failed', ws.result, capsule, run).details
    assert not list((ws.base / 'cache').iterdir()) and not ws._progress(run).exists()


def test_revalidate_after_admission_and_reassemble_all_environments(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    parent = _parent(ws, capsule, monkeypatch)
    child = queue.submit(capsule, 'resume', parent)['run_id']
    path = ws.capsules / capsule / 'runs' / (parent + '.json')
    before = path.read_bytes()
    obj = deepcopy(analysis._read(path))
    obj['record']['error']['message'] = 'changed after admission'
    obj['sha256'] = analysis._digest(obj['record'])
    path.write_bytes(analysis._encode(obj))
    monkeypatch.setattr(interpreter, '_run', lambda *a: pytest.fail('invalid resume must stop'))
    assert work_once(accounts)
    failure('resume_unavailable', ws.result, capsule, child)
    path.write_bytes(before)

    def deny(directory, metadata, data):
        if metadata['operator_id'] == 'table.group':
            raise ValueError('missing environment for reused operator')
        return prepare(directory, metadata, data)

    prepare = interpreter._prepare
    monkeypatch.setattr(interpreter, '_prepare', deny)
    result = failure('environment_failed', ws.run, capsule, None, parent)
    record = stored(ws, capsule, result.details['run_id'])
    assert not record['steps'] and record['reused_steps'] == 0
    assert not list((ws.base / 'cache').iterdir())


def test_conflicting_pending_parent_blocks_both_admission_and_execution(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    parent = _parent(ws, capsule, monkeypatch)
    child = queue.submit(capsule, 'approved', parent)['run_id']
    pending = ws._staging(parent)
    analysis._publish(pending, {'outcome': {}})
    monkeypatch.setattr(interpreter, '_prepare', lambda *a: pytest.fail('cannot use a conflicting record'))
    failure('integrity_error', ws.run, capsule, 'refuse', parent)
    failure('integrity_error', queue.submit, capsule, 'reject', parent)
    assert work_once(accounts)
    failure('resume_unavailable', ws.result, capsule, child)
    assert pending.exists()


def _replace_record(path, record):
    path.write_bytes(analysis._encode({'record': record, 'sha256': analysis._digest(record)}))


@pytest.mark.parametrize('queued', [False, True])
@pytest.mark.parametrize('change', ['output', 'missing', 'count', 'full_as_resume'])
def test_archive_rechecks_reuse_against_request_and_parent(local, monkeypatch, queued, change):
    accounts, _, queue, ws, capsule = local
    prior = _parent(ws, capsule, monkeypatch)
    source = None if change == 'full_as_resume' else prior
    if queued:
        run = queue.submit(capsule, 'child', source)['run_id']
        assert work_once(accounts)
    else:
        run = ws.run(capsule, 'child', source)['run_id']
    record = ws.result(capsule, run)
    path = ws.capsules / capsule / 'runs' / (run + '.json')
    if change == 'output':
        step = record['steps'][0]
        step['outputs']['groups'][0]['group'] = 'different'
        step['outputs_sha256'] = analysis._digest(step['outputs'])
        record['result']['groups'] = step['outputs']['groups']
        record['result_sha256'] = analysis._digest(record['result'])
    elif change == 'missing':
        for key in ('resume_from', 'resume_sha256', 'reused_steps'):
            del record[key]
    elif change == 'count':
        record['reused_steps'] = 2
    else:
        record.update(resume_from=prior, resume_sha256=analysis._digest(stored(ws, capsule, prior)), reused_steps=1)
    _replace_record(path, record)
    monkeypatch.setattr(interpreter, '_run', lambda *a: pytest.fail('unexpected replay'))
    if queued:
        failure('integrity_error', queue.status, run)
        failure('integrity_error', queue.submit, capsule, 'child', source)
    else:
        failure('integrity_error', ws.run, capsule, 'child', source)
    if queued or change in ('output', 'count'):
        failure('integrity_error', ws.result, capsule, run)
        failure('integrity_error', ws.export, capsule, run)
        assert run in ws.list()['capsules'][0]['runs']
        filtered = ws.list('group', 'value')
        assert filtered['unavailable_count'] == 1 and [row['run_id'] for row in filtered['matches']] == [prior]


def test_only_supported_failures_can_resume_and_old_records_stay_readable(local, monkeypatch):
    _, _, _, ws, capsule = local
    full = ws.run(capsule)['run_id']
    failure('resume_unavailable', ws.run, capsule, None, full)
    run = _parent(ws, capsule, monkeypatch)
    path = ws.capsules / capsule / 'runs' / (run + '.json')
    record = stored(ws, capsule, run)
    for code in ('checkpoint_failed', 'resume_unavailable'):
        changed = {**record, 'steps': record['steps'][:1], 'error': dict(record['error'], code=code)}
        _replace_record(path, changed)
        failure('integrity_error', ws.run, capsule, None, run)
    for key in ('checkpoint_sha256', 'checkpoint_scope', 'checkpoint_count'):
        del record[key]
    _replace_record(path, record)
    old = path.read_bytes()
    assert 'checkpoint' not in failure('step_failed', ws.result, capsule, run).details
    failure('resume_unavailable', ws.run, capsule, None, run)
    assert path.read_bytes() == old


@pytest.mark.parametrize('resume', [False, True])
def test_progress_between_steps(local, monkeypatch, resume, record_property):
    accounts, _, queue, ws, capsule = local
    parent = _parent(ws, capsule, monkeypatch, 3) if resume else None
    if resume:
        source = ws.capsules / capsule / 'runs' / (parent + '.json')
        before = source.read_bytes()
    run = queue.submit(capsule, 'observe', parent)['run_id']
    create, samples = analysis._create, []

    def observe(path, obj, **kwargs):
        result = create(path, obj, **kwargs)
        if path == ws._progress(run):
            status = queue.status(run)
            assert status['run_id'] == run and status['state'] == 'started'
            samples.append((len(obj['outcome']['record']['steps']), obj['running'], status.get('progress')))
        return result

    calls = _fail_at(monkeypatch, 10)
    monkeypatch.setattr(analysis, '_create', observe)
    assert work_once(accounts) and not work_once(accounts)
    record = ws.result(capsule, run)
    record_property('step_progress', json.dumps(dict(run=run, parent=parent, capsule=capsule, samples=samples,
                                                     calls=calls, steps=record['steps'], result=record['result_sha256'])))
    names = ['table.group', 'chart.bar', 'report.summary']
    reused = 2 if resume else 0
    assert calls == names[reused:] and record.get('reused_steps', 0) == reused
    assert queue.status(run)['state'] == 'succeeded' and not ws._progress(run).exists()
    if resume:
        assert record['resume_from'] == parent != run and source.read_bytes() == before
        assert record['steps'][:2] == stored(ws, capsule, parent)['steps'][:2]

    expected = []
    for i, name in enumerate(names):
        if i >= reused:
            ref = {'library_id': 'tables', 'library_version': '1.1.0', 'operator_id': name}
            expected.append((i, True, dict(completed=i, total=3, reused=reused, current=i + 1, operator=ref)))
        gap = dict(completed=i + 1, total=3, reused=reused, current=None, operator=None)
        expected.append((i + 1, False, gap if i + 1 >= reused else None))
    assert samples == expected


@pytest.mark.parametrize('directory,suffix', [
    ('running', '.progress'), ('running', '.pending'), ('outgoing', '.progress'),
])
def test_read_snapshot_while_publisher_has_delete_access(tmp_path, directory, suffix, record_property):
    path = tmp_path / directory / ('run_' + '1' * 32 + suffix)
    saved = {'step': 1}
    analysis._publish(path, saved)
    before = path.read_bytes()
    windows = sys.platform == 'win32'
    if windows:
        import _winapi
        # Hold DELETE with full sharing. No rename or deletion is requested.
        handle = _winapi.CreateFile(str(path), 0x10000, 7, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        try:
            actual = analysis._read(path)
        except PermissionError as exc:
            record_property('snapshot_read', json.dumps(dict(suffix=suffix, held=windows, errno=exc.errno)))
            raise
        assert actual == saved
    finally:
        if windows:
            _winapi.CloseHandle(handle)
    assert path.read_bytes() == before
    record_property('snapshot_read', json.dumps(dict(directory=directory, suffix=suffix, held=windows, value=actual)))


@pytest.mark.parametrize('persistent', [False, True])
def test_checkpoint_replacement_during_poll(local, monkeypatch, persistent, record_property):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, 'poll')['run_id']
    progress = ws._progress(run)
    replace, observed = analysis.os.replace, []

    def during_read(src, dst, *args, **kwargs):
        if dst != progress or (observed and (not persistent or sys.platform != 'win32')) or not progress.exists():
            return replace(src, dst, *args, **kwargs)
        assert len(observed) < 16
        with progress.open('rb') as reader:
            assert json.load(reader)['running'] is True
            observed.append(None)
            try:
                return replace(src, dst, *args, **kwargs)
            except PermissionError as exc:
                observed[-1] = getattr(exc, 'winerror', None)
                raise

    calls = _fail_at(monkeypatch, 10)
    monkeypatch.setattr(analysis.os, 'replace', during_read)
    assert work_once(accounts) and not work_once(accounts)
    record = stored(ws, capsule, run)
    record_property('snapshot_replace', json.dumps(dict(run=run, persistent=persistent, observed=observed, calls=calls,
                    status=record['status'], error=record.get('error', {}).get('code'),
                    result=record.get('result_sha256'))))
    assert observed and not progress.exists()
    if sys.platform == 'win32' and persistent:
        assert all(code in (5, 32) for code in observed)
        assert record['error']['code'] == 'checkpoint_failed' and 'result' not in record
        assert queue.status(run)['state'] == 'failed' and calls == ['table.group']
        return
    assert record['status'] == queue.status(run)['state'] == 'succeeded'
    assert calls == ['table.group', 'chart.bar', 'report.summary']
    assert len(ws.result(capsule, run)['steps']) == 3


def test_interrupted_during_reuse_keeps_only_the_restored_prefix(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    prior = _parent(ws, capsule, monkeypatch, 3)
    original = analysis._create
    run = queue.submit(capsule, 'restore', prior)['run_id']

    def stop(path, obj, **kwargs):
        result = original(path, obj, **kwargs)
        if path.suffix == '.progress':
            assert not obj['running'] and queue.status(run)['state'] == 'started'
            assert 'progress' not in queue.status(run)
            raise SystemExit()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(analysis, '_create', stop)
        with pytest.raises(SystemExit):
            work_once(accounts)
    assert work_once(accounts)
    record = stored(ws, capsule, run)
    assert record['status'] == 'failed' and record['resume_from'] == prior
    assert record['reused_steps'] == record['checkpoint_count'] == 1
    assert record['steps'] == stored(ws, capsule, prior)['steps'][:1]
    calls = _fail_at(monkeypatch, 10)
    assert ws.run(capsule, 'next', run)['reused_steps'] == 1
    assert calls == ['chart.bar', 'report.summary']


@pytest.mark.parametrize('queued', [False, True])
def test_pending_resume_cannot_publish_without_its_source(local, monkeypatch, queued):
    accounts, _, queue, ws, capsule = local
    parent = _parent(ws, capsule, monkeypatch)
    publish = analysis._publish

    def stop(path, obj):
        if path.parent.name == 'runs':
            raise OSError('publication unavailable')
        publish(path, obj)

    with monkeypatch.context() as patch:
        patch.setattr(analysis, '_publish', stop)
        patch.setattr(analysis_queue, '_publish', stop)
        if queued:
            run = queue.submit(capsule, 'resume', parent)['run_id']
            failure('storage_error', work_once, accounts)
        else:
            with pytest.raises(OSError):
                ws.run(capsule, 'resume', parent)
            run, = [p.stem for p in (ws.base / 'running').glob('*.pending')]
    key = analysis._digest([ws.base.name, 'resume'])
    marker = ws.base / 'requests' / key / 'action.json' if queued else ws._request_marker(key)
    binding = analysis._read(marker)['sha256']
    pending = ws._staging(run)
    original = pending.read_bytes()
    child = analysis._read(pending)['outcome']['record']
    for field in ('resume_from', 'resume_sha256', 'reused_steps'):
        del child[field]
    obj = {'record': child, 'sha256': analysis._digest(child)}
    pending.write_bytes(analysis._encode({'outcome': obj, 'sha256': analysis._digest([binding, obj])}))
    monkeypatch.setattr(interpreter, '_run', lambda *a: pytest.fail('must not replay'))
    broken = pending.read_bytes()
    assert not work_once(accounts)
    assert pending.read_bytes() == broken
    failure('not_found', ws.result, capsule, run)
    pending.write_bytes(original)
    assert work_once(accounts)
    assert ws.result(capsule, run)['resume_from'] == parent and not pending.exists()


def test_collected_resume_cannot_be_relabelled_as_a_fresh_run(pair, monkeypatch):
    out, peer, (request, plan) = pair
    capsule, parent = request['capsule_id'], request['run_id']
    with monkeypatch.context() as patch:
        _fail_at(patch, 2)
        peer.submit(request, plan)
        assert peer.execute(request)['state'] == 'failed'
        failure('step_failed', out.collect, parent, peer.target, peer.fetch(request))
    run = out.prepare(capsule, peer.target, resume_from=parent)
    req, plan = out.submission(run, peer.target)
    peer.submit(req, plan)
    assert peer.execute(req)['state'] == 'succeeded'
    record = out.collect(run, peer.target, peer.fetch(req))
    assert out.workspace.result(capsule, run) == record
    for key in ('resume_from', 'resume_sha256', 'reused_steps'):
        del record[key]
    _replace_record(out.workspace.capsules / capsule / 'runs' / (run + '.json'), record)
    failure('integrity_error', out.workspace.result, capsule, run)
    failure('integrity_error', out.workspace.export, capsule, run)


def test_ambiguous_or_incomplete_job_index_blocks_success(local):
    accounts, _, queue, ws, capsule = local
    run = queue.submit(capsule, 'queued')['run_id']
    assert work_once(accounts)
    duplicate = ws.base / 'outgoing' / (run + '.json')
    duplicate.parent.mkdir()
    request = {'capsule_id': capsule, 'run_id': run,
               'target': {'root_id': 'other', 'account': 'alice', 'binding': 'b' * 64}}
    duplicate.write_bytes(analysis._encode({'request': request, 'sha256': analysis._digest(request)}))
    failure('integrity_error', ws.result, capsule, run)
    duplicate.unlink()
    assert ws.result(capsule, run)['status'] == 'succeeded'
    ticket, = (ws.base / 'requests').glob('*/queue.json')
    ticket.unlink()
    failure('integrity_error', ws.result, capsule, run)

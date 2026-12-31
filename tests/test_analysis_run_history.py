"""Read-only checkpoint discovery for docs/protocol/capsule-run.md."""

import asyncio
import json

import pytest

from operonsi import analysis, mcp_server
from operonsi.accounts import Accounts
from operonsi.analysis import Workspace
from operonsi.analysis_queue import work_once
from operonsi.capsules import frozen, interpreter
from test_analysis_checkpoints import _fail_at, _parent, _received_history, _replace_record
from test_analysis_http_mcp import connect, gateway
from test_analysis_queue import build, failure, local, snapshot, stored
from test_analysis_surfaces import _group, analysts, provisioned
from test_frozen import repack


def _failed(run, completed, *, remote=False, **extra):
    row = dict(run_id=run, status='failed', error_code='step_failed', **extra)
    if completed:
        row['checkpoint'] = dict(completed=completed, total=3, remote=remote)
    return row


def _rows(*rows):
    return sorted(rows, key=lambda row: row['run_id'])


@pytest.mark.usefixtures("provisioned")
def test_history_across_surfaces_selects_explicit_source_only(analysts, monkeypatch, record_property):
    alice, bob = analysts
    first = _group(alice.cli, csv='dept,sales\nprivate,3\nwest,2\n', group='dept', value='sales')
    capsule = first['capsule_id']
    failures = []
    for number in (1, 2, 3):
        with monkeypatch.context() as patch:
            _fail_at(patch, number)
            error = alice.http('run', capsule=capsule, error='step_failed')['detail']
            failures.append(_failed(error['run_id'], number - 1))
    expected = dict(capsule_id=capsule, revision=first['revision'],
                    runs=_rows(dict(run_id=first['run_id'], status='succeeded'), *failures))
    for surface in (alice.cli, alice.http, alice.mcp):
        assert surface('list', capsule=capsule) == expected
        for mixed in (dict(group='dept'), dict(value='sales'), dict(group='dept', value='sales')):
            surface('list', capsule=capsule, **mixed, error='invalid_argument')
        surface('list', capsule='../wrong', error='invalid_argument')
    bob.http('list', capsule=capsule, error='not_found')
    assert alice.mcp('list')['capsules'] == [{
        **expected, 'runs': [r['run_id'] for r in expected['runs']]}]
    matches = alice.cli('list', group='dept', value='sales')['matches']
    assert matches == [dict(capsule_id=capsule, revision=first['revision'], run_id=r['run_id'], status=r['status'])
                       for r in expected['runs']]
    # Explicitly choose the shorter prefix. More completed steps do not override the requested source.
    chosen = failures[1]['run_id']
    with monkeypatch.context() as patch:
        calls = _fail_at(patch, 100)
        resumed = alice.mcp('run', capsule=capsule, resume_from=chosen)
        assert calls == ['chart.bar', 'report.summary']
    assert resumed['result'] == first['result'] and resumed['steps'] == first['steps']
    expected['runs'] = _rows(*expected['runs'], dict(run_id=resumed['run_id'], status='succeeded',
                                                    resume_from=chosen, reused_steps=1))
    assert alice.http('list', capsule=capsule) == expected
    record_property('run_history', json.dumps(dict(history=expected, selected=chosen, executed=calls,
                                                  result_sha256=resumed['result_sha256'])))


def test_only_selected_capsule_is_verified_once_and_original_bytes_are_retained(local, monkeypatch):
    _, _, queue, ws, capsule = local
    revision = ws.preview(capsule)['revision']
    blank = dict(capsule_id=capsule, revision=revision, runs=[])
    assert ws.list(capsule=capsule) == blank
    queue.submit(capsule, 'pending')
    assert ws.list(capsule=capsule) == blank
    prior = _parent(ws, capsule, monkeypatch)
    with monkeypatch.context() as patch:
        _fail_at(patch, 2)
        child = failure('step_failed', ws.run, capsule, 'child', prior).details['run_id']
    unrelated = build(ws, csv='group,value\nprivate,2\n')
    ws.run(unrelated)
    before = snapshot(ws.base)
    loaded = []
    original = ws._plan

    def check(cap, **options):
        loaded.append(cap)
        return original(cap, **options)

    def forbidden(*args, **kwargs):
        pytest.fail('history cannot query unrelated plans, execute, publish or recover jobs')

    monkeypatch.setattr(ws, '_plan', check)
    monkeypatch.setattr(ws, '_graph_history', forbidden)
    monkeypatch.setattr(interpreter, 'execute', forbidden)
    monkeypatch.setattr(analysis, '_publish', forbidden)
    monkeypatch.setattr(analysis, '_catalog', forbidden)
    assert ws.list(capsule=capsule) == {
        **blank, 'runs': _rows(_failed(prior, 1), _failed(child, 2, resume_from=prior, reused_steps=1))}
    assert loaded == [capsule] and before == snapshot(ws.base)


@pytest.mark.parametrize('defect', ['digest', 'step', 'missing', 'conflict'])
def test_bad_source_and_dependent_child_cannot_authorize_reuse(local, monkeypatch, defect, record_property):
    _, _, _, ws, capsule = local
    prior = _parent(ws, capsule, monkeypatch, 3)
    child = ws.run(capsule, 'resume', prior)
    good = ws.run(capsule)
    source = ws.capsules / capsule / 'runs' / (prior + '.json')
    if defect == 'missing':
        source.unlink()
    elif defect == 'conflict':
        pending = ws._staging(prior)
        pending.parent.mkdir(exist_ok=True)
        pending.write_bytes(analysis._encode({'outcome': {}}))
    else:
        record = stored(ws, capsule, prior)
        if defect == 'digest':
            record['checkpoint_sha256'] = 'a' * 64
        else:
            record['steps'][0]['outputs']['groups'][0]['count'] = True
            record['checkpoint_sha256'] = interpreter.checkpoint_digest(record)
        _replace_record(source, record)
    before = snapshot(ws.base)
    history = ws.list(capsule=capsule)
    assert history == dict(capsule_id=capsule, revision=good['revision'],
                           runs=[dict(run_id=good['run_id'], status='succeeded')],
                           unavailable_count=1 if defect == 'missing' else 2)
    failure('integrity_error', ws.result, capsule, child['run_id'])
    assert snapshot(ws.base) == before
    record_property('unavailable_history', json.dumps(dict(defect=defect, history=history)))


def test_queue_index_and_other_accounts_do_not_supply_a_checkpoint(local, monkeypatch):
    accounts, user, queue, ws, capsule = local
    with monkeypatch.context() as patch:
        _fail_at(patch, 2)
        run = queue.submit(capsule, 'queued')['run_id']
        assert work_once(accounts)
    assert ws.list(capsule=capsule)['runs'] == [_failed(run, 1)]
    stale = Workspace(accounts.data_root, {**user, 'created_at': 'other incarnation'})
    failure('permission_denied', build, stale)
    other = Workspace(accounts.data_root, accounts.create('bob')['account'])
    assert build(other) == capsule
    assert not other.list(capsule=capsule)['runs']
    path = other.capsules / capsule / 'runs' / (run + '.json')
    path.parent.mkdir(exist_ok=True)
    _replace_record(path, stored(ws, capsule, run))
    assert other.list(capsule=capsule)['runs'] == [_failed(run, 0)]
    failure('resume_unavailable', other.run, capsule, None, run)
    ticket, = (ws.base / 'requests').glob('*/queue.json')
    ticket.unlink()
    history = ws.list(capsule=capsule)
    assert history['runs'] == [] and history['unavailable_count'] == 1
    assert 'checkpoint' not in ws.result(capsule, run, include_failed=True)['record']
    assert 'checkpoint' not in failure('step_failed', ws.result, capsule, run).details
    failure('integrity_error', ws.run, capsule, None, run)


def test_remote_checkpoint_requires_intact_original_receipt(local, monkeypatch, record_property):
    ws, request, path = _received_history(local, monkeypatch)
    run, capsule = request['run_id'], request['capsule_id']
    before = snapshot(ws.base)
    original = ws.list(capsule=capsule)
    assert original['runs'] == [_failed(run, 1, remote=True)]
    assert snapshot(ws.base) == before
    failure('resume_unavailable', ws.run, capsule, None, run)
    for altered in (dict(request, target=dict(request['target'], binding='other')),
                    dict(request, capsule_id='cap_' + '1' * 64),
                    dict(request, run_id='run_' + '0' * 32), None):
        if altered:
            path.write_bytes(analysis._encode(dict(request=altered, sha256=analysis._digest(altered))))
        else:
            path.unlink()
        assert ws.list(capsule=capsule)['runs'] == [_failed(run, 0)]
    record_property('remote_history', json.dumps(dict(original=original, missing=ws.list(capsule=capsule))))


@pytest.mark.parametrize('gateway', [('analysis.list,analysis.result', False)], indirect=True)
@pytest.mark.usefixtures("provisioned")
def test_live_history_needs_result_permission_and_reads_no_other_account(gateway, tmp_path, monkeypatch):
    config, client, _, _ = gateway
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    ws = Workspace(accounts.data_root, accounts._peer_account('alice'))
    capsule = build(ws)
    prior = _parent(ws, capsule, monkeypatch)
    expected = ws.list(capsule=capsule)
    assert expected['runs'] == [_failed(prior, 1)]
    request = {'command': 'analysis.list', 'args': {'capsule': capsule}}
    login = client.post('/api/auth/login', json={'account': 'owner', 'password': 'Owner-Test-12345'})
    headers = {'Authorization': 'Bearer ' + login.raise_for_status().json()['token']}
    assert client.post('/api/execute', headers=headers, json=request).json()['error']['code'] == 'not_found'
    assert client.post('/api/execute', json=request).json()['result'] == expected

    async def inspect():
        async with connect(config) as (session, call):
            tool = next(t for t in (await session.list_tools()).tools if t.name == 'analysis__list')
            assert set(tool.inputSchema['properties']) == {'group', 'value', 'capsule'}
            assert await call('list', capsule=capsule) == expected

    asyncio.run(inspect())
    key = accounts.issue_mcp_key('alice', scope='analysis.list')['key']
    tool, = mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))
    assert not tool.input_schema['properties']

    def forbidden(*args, **kwargs):
        pytest.fail('list-only token opened a result')

    monkeypatch.setattr(Workspace, '_published', forbidden)
    inventory = mcp_server.dispatch_tool(tmp_path, key, 'analysis.list', {})
    assert inventory['capsules'][0]['runs'] == [prior]
    denied = mcp_server.dispatch_tool(tmp_path, key, 'analysis.list', request['args'])
    assert denied['error']['code'] == 'scope_denied'


def test_archived_plan_and_pre_checkpoint_failure_are_read_only(local, monkeypatch):
    _, _, _, ws, capsule = local
    prior = _parent(ws, capsule, monkeypatch)
    record = stored(ws, capsule, prior)
    source = ws.capsules / capsule
    files = analysis._read(source / 'plan.json')['files']
    del files[frozen.REQUIREMENTS]
    files = {key: value for key, value in files.items() if not key.endswith('/build.json')}
    archive = repack(files)
    graph, _, operators = frozen.inspect_history(archive)
    assert frozen.historical(archive, graph, operators)
    old = archive['capsule_id']
    target = ws.capsules / old
    (target / 'runs').mkdir(parents=True)
    (target / 'plan.json').write_bytes(analysis._encode(archive))
    old_run = 'run_' + 'a' * 32
    assert old_run != prior
    archived = dict(record, capsule_id=old, run_id=old_run)
    archived['checkpoint_sha256'] = interpreter.checkpoint_digest(archived)
    _replace_record(target / 'runs' / (old_run + '.json'), archived)
    for key in ('checkpoint_count', 'checkpoint_scope', 'checkpoint_sha256'):
        del record[key]
    _replace_record(source / 'runs' / (prior + '.json'), record)
    before = snapshot(ws.base)
    for cap, run, reason in [(capsule, prior, 'resume_unavailable'), (old, old_run, 'invalid_plan')]:
        assert ws.list(capsule=cap) == dict(capsule_id=cap, revision=record['revision'], runs=[_failed(run, 0)])
        assert 'checkpoint' not in ws.result(cap, run, include_failed=True)['record']
        assert 'checkpoint' not in failure('step_failed', ws.result, cap, run).details
        failure(reason, ws.run, cap, None, run)
    assert snapshot(ws.base) == before


def test_invalid_plan_never_opens_saved_results(local, monkeypatch):
    _, _, _, ws, capsule = local
    ws.run(capsule)
    path = ws.capsules / capsule / 'plan.json'
    plan = analysis._read(path)
    plan['manifest']['graph.json'] = '1' * 64
    path.write_bytes(analysis._encode(plan))
    before = snapshot(ws.base)
    monkeypatch.setattr(ws, '_published', lambda path: pytest.fail('opened an unverified capsule'))
    with pytest.raises(analysis.AnalysisError) as exc:
        ws.list(capsule=capsule)
    assert exc.value.code == 'invalid_plan'
    assert snapshot(ws.base) == before

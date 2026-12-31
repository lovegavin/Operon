"""Local-only job progress and MCP access boundaries for docs/protocol/capsule-run.md."""

import asyncio
import json

from jsonschema import Draft202012Validator
from mcp.shared.memory import create_connected_server_and_client_session
import pytest

from operonsi import analysis, mcp_server, root_remote
from operonsi.accounts import Accounts
from operonsi.analysis_delegation import Outbox
from operonsi.analysis_queue import LocalQueue, work_once
from test_analysis_placement import Scheduler
from test_analysis_queue import build, local, snapshot
from test_analysis_surfaces import analysts
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_commands_live import FORM


LOCAL = dict(expanded=True, local_only=True)
LOCAL_SCOPE = 'analysis.jobs,analysis.status,analysis.show,analysis.result'
TARGET = dict(root_id='private-peer', account='worker', binding='private-binding')


def test_local_projection_isolated_from_outgoing_and_its_damage(local, monkeypatch, record_property):
    accounts, _, queue, ws, capsule = local
    first = queue.submit(capsule, 'first')
    assert work_once(accounts)
    out = Outbox(ws)
    remote = out.prepare(capsule, TARGET)
    damaged = out.prepare(capsule, TARGET)
    out._submission_path(damaged).write_bytes(b'{}')
    second = queue.submit(capsule, 'second')
    expanded = queue.jobs(expanded=True)
    assert expanded == queue.jobs(expanded=True, local_only=False)
    assert expanded['unavailable_count'] == 1
    assert [row['run_id'] for row in expanded['jobs']] == [first['run_id'], remote, second['run_id']]
    expected = {'jobs': [expanded['jobs'][0], expanded['jobs'][2]]}
    assert [row['completed'] for row in expected['jobs']] == [3, 0]
    assert queue.jobs() == queue.jobs(local_only=False) == {'jobs': [dict(first, state='succeeded'), second]}
    for args in ({'local_only': True}, dict(expanded=False, local_only=True),
                 dict(LOCAL, local_only=1), dict(LOCAL, local_only='true'), dict(LOCAL, local_only=None),
                 dict(LOCAL, expanded=1)):
        with pytest.raises(analysis.AnalysisError) as error:
            queue.jobs(**args)
        assert error.value.code == 'invalid_argument'
    before = snapshot(accounts.data_root)
    monkeypatch.setattr(Outbox, '__init__', _no_peer)
    assert queue.jobs(**LOCAL) == expected
    assert snapshot(accounts.data_root) == before
    record_property('expanded_local', json.dumps(expected))
    (queue._job(queue._lookup(second['run_id'])['key']) / 'queue.json').write_bytes(b'{}')
    assert queue.jobs(**LOCAL) == {'jobs': expected['jobs'][:1], 'unavailable_count': 1}


def _no_peer(*args, **kwargs):
    pytest.fail('local progress must not read the outgoing index or saved peer profiles')


def _cancelled(queue):
    # The Studio gateway runs its own worker. Keep the row stable during the three separate reads.
    capsule = build(queue.workspace)
    Outbox(queue.workspace).prepare(capsule, TARGET)
    directory = queue.accounts.data_root / 'analysis-queue'
    directory.mkdir(exist_ok=True)
    with analysis._worker_lease(directory) as acquired:
        assert acquired
        return queue.cancel(queue.submit(capsule, 'one')['run_id'])


def test_local_only_progress_across_surfaces(analysts, tmp_path, monkeypatch):
    alice, bob = analysts
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    queue = LocalQueue(accounts, accounts.verify(alice.token))
    cancelled = _cancelled(queue)
    whole = alice.http('jobs', expanded=True)
    assert whole == alice.http('jobs', expanded=True, local_only=False)
    remote, current = whole['jobs']
    assert remote['target']['root_id'] == TARGET['root_id'] and current['run_id'] == cancelled['run_id']
    assert alice.http('jobs', expanded=False, local_only=False) == {'jobs': [cancelled]}
    assert alice.cli('jobs', local_only=True, error='invalid_argument')
    assert alice.http('jobs', local_only=True, error='invalid_argument')
    invalid = alice.client.post('/api/execute', headers={'Authorization': 'Bearer ' + alice.token},
                                json={'command': 'analysis.jobs', 'args': dict(LOCAL, local_only=1)})
    assert invalid.status_code == 400 and invalid.json()['error']['code'] == 'invalid_argument'
    monkeypatch.setattr(Outbox, '__init__', _no_peer)
    monkeypatch.setattr(root_remote.RemoteAdapter, 'saved_https_aliases', _no_peer)
    monkeypatch.setattr(root_remote.RemoteAdapter, '_locked', _no_peer)
    monkeypatch.setattr(root_remote._LoginStorage, 'read', _no_peer)
    for reader in (alice.cli, alice.http, alice.mcp):
        assert reader('jobs', **LOCAL) == {'jobs': whole['jobs'][1:]}
    for reader in (bob.cli, bob.http, bob.mcp):
        assert reader('jobs', **LOCAL) == {'jobs': []}


def test_mcp_local_progress_in_flight(local, tmp_path, monkeypatch, record_property):
    accounts, _, queue, ws, capsule = local
    Outbox(ws).prepare(capsule, TARGET)
    pending = queue.submit(capsule, 'pending')
    monkeypatch.setattr(Outbox, '__init__', _no_peer)
    key = accounts.issue_mcp_key('alice', scope=LOCAL_SCOPE)['key']
    live = []
    scheduler = Scheduler(monkeypatch)

    def observe():
        reply = mcp_server.dispatch_tool(tmp_path, key, 'analysis.jobs', LOCAL)
        assert reply == queue.jobs(**LOCAL)
        live.append(reply['jobs'][0])

    scheduler.poll = observe
    assert work_once(accounts)
    assert [r['completed'] for r in live] == [0, 1, 2]
    assert all(r['run_id'] == pending['run_id'] and r['state'] == 'started'
               and r['progress']['completed'] == r['completed'] and r['progress']['operator'] for r in live)
    done = mcp_server.dispatch_tool(tmp_path, key, 'analysis.jobs', LOCAL)
    row, = done['jobs']
    assert row['state'] == 'succeeded' and row['completed'] == row['total'] == 3
    assert 'private-peer' not in json.dumps([live, done]) and 'progress' not in row
    record_property('local_progress', json.dumps(dict(samples=live, done=row)))


def test_jobs_mcp_schema_matches_effective_access(local, tmp_path, record_property):
    accounts, _, queue, _, capsule = local
    queue.submit(capsule, 'first')
    assert work_once(accounts)
    peer_run = Outbox(queue.workspace).prepare(capsule, TARGET)
    compact = queue.jobs()
    local_only = queue.jobs(**LOCAL)
    full = queue.jobs(expanded=True)
    assert full['jobs'][-1]['run_id'] == peer_run and len(local_only['jobs']) == 1
    variants = [
        ('analysis.jobs', 'compact'),
        ('analysis.*,analysis.jobs,analysis.status', 'compact'),
        ('analysis.jobs,analysis.status,analysis.show', 'compact'),
        ('analysis.jobs,analysis.status,analysis.result', 'compact'),
        ('analysis.jobs,analysis.show,analysis.result', 'compact'),
        (LOCAL_SCOPE, 'local'),
        (LOCAL_SCOPE + ',analysis.collect,root.targets', 'local'),
        (LOCAL_SCOPE + ',analysis.collect,remote.check', 'local'),
        (LOCAL_SCOPE + ',root.targets,remote.check', 'local'),
        ('analysis.*,analysis.jobs,analysis.status,analysis.collect,root.targets,remote.check', 'full'),
        ('*', 'full'),
    ]
    cases = [
        ({}, 'compact'), ({'expanded': False}, 'full-compact'),
        ({'local_only': False}, 'default'), (LOCAL, 'local'),
        ({'expanded': True}, 'full'), (dict(expanded=True, local_only=False), 'full'),
        ({'local_only': True}, None), (dict(LOCAL, expanded=False), None),
        (dict(LOCAL, local_only='true'), None), (dict(LOCAL, local_only=1), None),
        (dict(LOCAL, expanded=None), None), (dict(LOCAL, extra=True), None),
    ]
    checked = []
    for scope, level in variants:
        key = accounts.issue_mcp_key('alice', scope=scope)['key']
        specs = mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))
        tool, = [spec for spec in specs if spec.command.id == 'analysis.jobs']
        schema = tool.input_schema
        Draft202012Validator.check_schema(schema)
        validate = Draft202012Validator(schema).is_valid
        assert set(schema['properties']) == (set() if level == 'compact' else set(LOCAL))
        for payload, kind in cases:
            expected = (kind == 'compact' or (kind in ('default', 'local') and level != 'compact')
                        or (kind in ('full', 'full-compact') and level == 'full'))
            assert validate(payload) == expected, (scope, payload, schema)
            reply = mcp_server.dispatch_tool(tmp_path, key, 'analysis.jobs', payload)
            if expected:
                assert reply == {'full': full, 'local': local_only}.get(kind, compact)
            else:
                assert reply['error']['code'] in {'invalid_arguments', 'scope_denied'}, (scope, payload, reply)
        checked.append(dict(scope=scope, projection=level, count=len(cases)))

    async def exercise():
        key = accounts.issue_mcp_key('alice', scope=LOCAL_SCOPE)['key']
        server = mcp_server.build_server(tmp_path, key)
        async with create_connected_server_and_client_session(server) as client:
            listed = await client.list_tools()
            job, = [tool for tool in listed.tools if tool.name == 'analysis__jobs']
            validate = Draft202012Validator(job.inputSchema).is_valid
            for payload, kind in cases:
                reply = await client.call_tool(job.name, payload)
                assert reply.isError != validate(payload), (payload, reply)
                if kind in ('compact', 'default', 'local'):
                    assert not reply.isError
                    assert json.loads(reply.content[0].text) == (local_only if kind == 'local' else compact)
                else:
                    assert reply.isError and peer_run not in str(reply.content)

    asyncio.run(exercise())
    record_property('jobs_mcp', json.dumps(checked))


STUDIO = FORM + r"""
  choose('jobs');
  check(arg('local_only').type === 'checkbox' && arg('expanded').type === 'checkbox', 'job switches');
  check(arg('local_only').disabled && !arg('local_only').checked, 'compact is already local');
  await observe({probe:'jobs'});
  const compact = await ok();
  arg('expanded').click();
  check(!arg('local_only').disabled, 'may limit progress to this root');
  const full = await ok();
  arg('local_only').click();
  const local = await ok();
  arg('expanded').click();
  check(arg('local_only').disabled && !arg('local_only').checked, 'no stale local flag');
  await observe({compact, full, local, sent:calls('jobs').map(v => JSON.parse(v).args)});
"""


@pytest.mark.parametrize('live_studio', [STUDIO], indirect=True, ids=['local-jobs'])
def test_studio_command_selects_local_progress(live_studio, record_property):
    events, resume, accounts, _ = live_studio
    assert events.get(timeout=45) == {'probe': 'jobs'}
    actor, = accounts.list(only='alice')
    queue = LocalQueue(accounts, actor)
    _cancelled(queue)
    resume.set()
    result = events.get(timeout=45)
    assert result['sent'] == [dict(expanded=False, local_only=False), dict(expanded=True, local_only=False), LOCAL]
    assert result['compact'] == queue.jobs()
    assert result['full'] == queue.jobs(expanded=True)
    assert result['local'] == queue.jobs(**LOCAL)
    assert len(result['local']['jobs']) == 1 and len(result['full']['jobs']) == 2
    record_property('jobs_studio', json.dumps(result))

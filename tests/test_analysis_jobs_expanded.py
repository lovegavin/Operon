"""Account-scoped, offline queue projections of docs/protocol/capsule-run.md records."""

import json
from types import SimpleNamespace

import pytest

from operon import analysis, analysis_delegation, analysis_queue, mcp_server, root_remote
from operon.accounts import Accounts
from operon.analysis_delegation import Outbox
from operon.analysis_queue import work_once
from test_analysis_delegation import pair
from test_analysis_placement import Scheduler
from test_analysis_queue import build, local, snapshot
from test_analysis_surfaces import analysts
from test_compute_send import transport


def test_expanded_cli_http_and_mcp_keep_default_and_account_boundaries(analysts, tmp_path):
    alice, bob = analysts
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    graph = dict(analysis._group_graph('team', 'amount'), name='冻结时的名称')
    revision = alice.http('save', graph=json.dumps(graph))['revision']
    capsule = alice.cli('build', revision=revision, inputs='{"csv":"team,amount\\nprivate-team,9"}')['capsule_id']
    alice.cli('save', graph=json.dumps(dict(graph, name='later')), base_revision=revision)
    directory = accounts.data_root / 'analysis-queue'
    directory.mkdir(exist_ok=True)
    with analysis._worker_lease(directory) as acquired:
        assert acquired
        pending = alice.http('submit', capsule=capsule, request_id='private-request')
        plain = {'jobs': [pending]}
        expanded = alice.http('jobs', expanded=True)
        row, = expanded['jobs']
        assert type(row['submitted_ms']) is int and row['submitted_ms'] > 0
        assert row == dict(pending, name=graph['name'], graph_id=graph['graph_id'], revision=revision,
                           completed=0, total=3, submitted_ms=row['submitted_ms'])
        for read in (alice.cli, alice.http, alice.mcp):
            assert read('jobs') == read('jobs', expanded=False) == plain
            assert read('jobs', expanded=True) == expanded
        for read in (bob.cli, bob.http, bob.mcp):
            assert read('jobs', expanded=True) == {'jobs': []}
        invalid = alice.client.post('/api/execute', headers={'Authorization': 'Bearer ' + alice.token},
                                    json={'command': 'analysis.jobs', 'args': {'expanded': 'true'}})
        assert invalid.status_code == 400 and invalid.json()['error']['code'] == 'invalid_argument'
        for scope in ('analysis.jobs', 'analysis.*,analysis.jobs,analysis.status',
                      'analysis.*,analysis.jobs,analysis.status,root.targets,analysis.collect'):
            key = accounts.issue_mcp_key('alice', scope=scope)['key']
            tools = mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))
            job = next(tool for tool in tools if tool.command.id == 'analysis.jobs')
            assert 'expanded' not in job.input_schema['properties']
            assert mcp_server.dispatch_tool(tmp_path, key, 'analysis.jobs', {}) == plain
            denied = mcp_server.dispatch_tool(tmp_path, key, 'analysis.jobs', {'expanded': True})
            assert denied['error']['code'] == 'scope_denied'
        cancelled = alice.http('cancel', run=pending['run_id'])
        assert alice.http('jobs', expanded=True) == {'jobs': [dict(row, state='cancelled')]}
        assert alice.http('jobs') == {'jobs': [cancelled]}


def test_expanded_order_verified_steps_and_read_only_snapshots(local, monkeypatch, record_property):
    accounts, _, queue, ws, capsule = local
    invalid = build(ws, csv='group,value\nprivate-value,not-a-number\n')
    stamps = iter((10_200_001, 10_200_000, 10_200_000))
    monkeypatch.setattr(analysis_queue, 'time', SimpleNamespace(time_ns=lambda: next(stamps)))
    first = queue.submit(capsule, 'private-1')['run_id']
    failed = queue.submit(invalid, 'private-2')['run_id']
    cancelled = queue.submit(capsule, 'private-3')['run_id']
    queue.cancel(cancelled)
    assert work_once(accounts) and work_once(accounts) and not work_once(accounts)
    before = snapshot(accounts.data_root)
    rows = queue.jobs(expanded=True)['jobs']
    assert [row['run_id'] for row in rows] == [*sorted([failed, cancelled]), first]
    assert all(row['submitted_ms'] == 10 and row['total'] == 3 for row in rows)
    assert {row['state']: row['completed'] for row in rows} == {'succeeded': 3, 'failed': 0, 'cancelled': 0}
    assert 'private' not in json.dumps(rows) and 'outputs' not in json.dumps(rows)
    with pytest.raises(analysis.AnalysisError, match='boolean'):
        queue.jobs(expanded=1)
    assert snapshot(accounts.data_root) == before
    record_property('jobs', json.dumps(rows))


def test_expanded_live_progress_cancellation_and_reuse(local, monkeypatch):
    accounts, _, queue, ws, capsule = local
    scheduler = Scheduler(monkeypatch)
    run = queue.submit(capsule, 'partway')['run_id']
    samples = []

    def cancel_after_first_step():
        samples.append(queue.jobs(expanded=True)['jobs'][0])
        assert queue.cancel(run)['state'] == 'cancel_requested'

    scheduler.poll = cancel_after_first_step
    assert work_once(accounts)
    live, = samples
    assert live['state'] == 'started' and live['compute_node'] == 'roomy'
    assert live['progress']['completed'] == live['completed'] == 0
    assert live['progress']['operator'] == {
        'library_id': 'tables', 'library_version': '1.0.2', 'operator_id': 'table.group'}
    cancelled, = queue.jobs(expanded=True)['jobs']
    assert cancelled['state'] == 'cancelled' and cancelled['completed'] == 1
    assert 'progress' not in cancelled
    scheduler.poll = lambda: samples.append(queue.jobs(expanded=True)['jobs'][-1])
    retry = queue.submit(capsule, 'reuse', resume_from=run)
    queued = queue.jobs(expanded=True)['jobs'][-1]
    assert queued['resume_from'] == run and queued['planned_reuse'] == 1 and queued['completed'] == 0
    assert not {'reused_steps', 'resume_sha256', 'resume', 'checkpoint_scope'} & queued.keys()
    assert work_once(accounts)
    assert samples[1]['progress']['reused'] == samples[1]['completed'] == 1
    completed = queue.jobs(expanded=True)['jobs'][-1]
    assert completed['run_id'] == retry['run_id'] and completed['completed'] == completed['total'] == 3
    assert completed['resume_from'] == run and completed['planned_reuse'] == 1
    assert completed['state'] == 'succeeded' and completed['compute_node'] == 'roomy'


def test_outgoing_jobs_are_offline_unconfirmed_until_verified_collection(
        local, pair, monkeypatch, record_property):
    accounts, _, queue, ws, capsule = local
    _, peer, _ = pair
    local_job = queue.submit(capsule, 'local')
    out = Outbox(ws)
    pending = out.prepare(capsule, peer.target, request_id='private-pending')
    run = out.prepare(capsule, peer.target, request_id='private-remote')
    request, plan = out.submission(run, peer.target)
    assert peer.submit(request, plan)['state'] == 'queued'
    scheduler = Scheduler(monkeypatch)
    scheduler.poll = lambda: out._observe(request, peer.status(request))
    assert peer.execute(request)['state'] == 'succeeded'
    delivery = peer.fetch(request)

    def forbidden(*args, **kwargs):
        pytest.fail('listing outgoing jobs may not contact a peer')

    monkeypatch.setattr(Outbox, 'transfer', forbidden)
    monkeypatch.setattr(root_remote.RemoteAdapter, 'compute', forbidden)
    monkeypatch.setattr(root_remote.RemoteAdapter, 'check', forbidden)
    before = snapshot(accounts.data_root)
    assert queue.jobs() == {'jobs': [local_job]}
    rows = queue.jobs(expanded=True)['jobs']
    assert [row['run_id'] for row in rows] == [local_job['run_id'], pending, run]
    by_run = {row['run_id']: row for row in rows[1:]}
    for row in by_run.values():
        assert row['target'] == {'root_id': 'root-b', 'account': 'worker'}
        assert row['submitted_ms'] > 0 and row['state'] == 'unconfirmed' and not row['collected']
        assert row['revision'] == rows[0]['revision'] and row['total'] == 3
    assert by_run[pending]['completed'] is None and 'progress' not in by_run[pending]
    assert by_run[run]['completed'] == by_run[run]['progress']['completed'] == 2
    assert by_run[run]['compute_node'] == 'roomy'
    assert snapshot(accounts.data_root) == before
    persisted = out.collect(run, peer.target, delivery)
    assert persisted['status'] == 'succeeded'
    before = snapshot(accounts.data_root)
    final = queue.jobs(expanded=True)['jobs']
    collected = next(row for row in final if row['run_id'] == run)
    assert collected['submitted_ms'] == by_run[run]['submitted_ms']
    assert collected['state'] == 'succeeded' and collected['collected'] and collected['completed'] == 3
    assert 'progress' not in collected and collected['compute_node'] == 'roomy'
    assert snapshot(accounts.data_root) == before
    encoded = json.dumps([rows, final])
    for hidden in ('binding', peer.target['binding'], 'request_id', 'private-', 'result', 'outputs', 'steps'):
        assert hidden not in encoded
    record_property('outgoing_jobs', encoded)
    (ws.capsules / capsule / 'runs' / (run + '.json')).write_bytes(b'{}')
    (out.directory / (pending + '.progress')).write_bytes(b'{}')
    assert queue.jobs(expanded=True) == {'jobs': [rows[0]], 'unavailable_count': 2}
    assert queue.jobs() == {'jobs': [local_job]}


def test_final_remote_receipt_wins_while_reading_saved_progress(local, pair, monkeypatch):
    _, _, queue, ws, capsule = local
    _, peer, _ = pair
    out = Outbox(ws)
    run = out.prepare(capsule, peer.target)
    request, plan = out.submission(run, peer.target)
    peer.submit(request, plan)
    assert peer.execute(request)['state'] == 'succeeded'
    delivery = peer.fetch(request)
    read = Outbox._read_progress

    def collect_after_read(*args):
        progress = read(*args)
        patch.setattr(Outbox, '_read_progress', staticmethod(read))
        out.collect(run, peer.target, delivery)
        return progress

    with monkeypatch.context() as patch:
        patch.setattr(Outbox, '_read_progress', staticmethod(collect_after_read))
        observed = queue.jobs(expanded=True)
    row, = observed['jobs']
    assert row['state'] == 'succeeded' and row['collected']
    assert observed == queue.jobs(expanded=True)


def test_remote_time_uses_first_submission_across_retry_restart_and_replay(local, pair, monkeypatch, record_property):
    accounts, user, queue, ws, capsule = local
    _, peer, _ = pair
    out = Outbox(ws)
    stamps = iter((15_799_001, 15_799_002, 26_123_004))
    clock = SimpleNamespace(time_ns=lambda: next(stamps))
    monkeypatch.setattr(analysis_delegation, 'time', clock)
    monkeypatch.setattr(analysis_queue, 'time', clock)
    first = out.prepare(capsule, peer.target, 'remote')
    local_run = queue.submit(capsule, 'local')['run_id']
    for key in ('remote', 'replay'):
        queue = analysis_queue.LocalQueue(Accounts(accounts.data_root, accounts.secrets_root), user)
        out = Outbox(queue.workspace)
        run = out.prepare(capsule, peer.target, key)
        request, plan = out.submission(run, peer.target)
        assert request == dict(target=peer.target, capsule_id=capsule, run_id=run)
        assert peer.submit(request, plan)['state'] == 'queued'
        assert peer.execute(request)['state'] == 'succeeded'
        out.collect(run, peer.target, peer.fetch(request))
        assert out.prepare(capsule, peer.target, key) == run
    rows = queue.jobs(expanded=True)['jobs']
    assert [(row['run_id'], row['submitted_ms']) for row in rows] == [(first, 15), (local_run, 15), (run, 26)]
    assert first != run and rows[0]['collected'] and rows[2]['collected']
    assert peer.usage()['usage']['accepted_runs'] == 2
    record_property('submission_times', json.dumps(rows))


def test_undated_history_is_not_backfilled_and_cross_run_stamps_are_rejected(local, pair):
    accounts, _, queue, ws, capsule = local
    _, peer, _ = pair
    out = Outbox(ws)
    current = out.prepare(capsule, peer.target)
    old = out.prepare(capsule, peer.target, 'undated')
    stamp = out._submission_path(old)
    stamp.unlink()
    assert out.prepare(capsule, peer.target, 'undated') == old and not stamp.exists()
    before = snapshot(accounts.data_root)
    historic, dated = queue.jobs(expanded=True)['jobs']
    assert historic['run_id'] == old and historic['submitted_ms'] is None
    assert dated['run_id'] == current and dated['submitted_ms'] > 0
    assert snapshot(accounts.data_root) == before
    stamp.write_bytes(out._submission_path(current).read_bytes())
    assert queue.jobs(expanded=True) == {'jobs': [dated], 'unavailable_count': 1}
    assert queue.jobs() == {'jobs': []}


def test_outgoing_name_only_from_unique_current_https_metadata(transport, tmp_path, monkeypatch):
    adapter, peer, request, _ = transport
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    key = accounts.issue_mcp_key('alice')['key']
    profile = json.loads(adapter.profile_path('lab').read_text(encoding='utf-8'))
    target = {k: request['target'][k] for k in ('root_id', 'account')}

    def forbidden(*args, **kwargs):
        pytest.fail('an offline label must not touch private sessions, upgrade profiles or connect')

    monkeypatch.setattr(root_remote._LoginStorage, 'read', forbidden)
    monkeypatch.setattr(root_remote.RemoteAdapter, '_upgrade', forbidden)
    monkeypatch.setattr(root_remote, '_https_exchange', forbidden)

    def job_target():
        before = snapshot(adapter.directory)
        reply = mcp_server.dispatch_tool(tmp_path, key, 'analysis.jobs', {'expanded': True})
        assert snapshot(adapter.directory) == before and not peer.calls
        row, = reply['jobs']
        assert row['run_id'] == request['run_id'] and not row['collected']
        return row['target']

    assert job_target() == dict(target, name='lab')
    adapter._write(dict(profile, name='duplicate'))
    assert job_target() == target
    adapter._write(dict(profile, name='duplicate', verified_address=''))
    assert job_target() == dict(target, name='lab')
    profile['actor_sessions']['alice']['peer_generation'] = '0' * 32
    adapter._write(profile)
    assert job_target() == target

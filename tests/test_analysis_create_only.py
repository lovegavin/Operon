"""Atomic first saves and later edits under docs/protocol/graph.md."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys
from threading import Barrier, Event

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from operon import analysis, mcp_server, root_cli
from operon.accounts import Accounts
from operon.receipts import ReceiptStore
from test_analysis_http_mcp import gateway
from test_analysis_revisions import _graph
from test_analysis_stdio_live import SOURCE, live_root
from test_analysis_surfaces import analysts
from test_codex_mcp_live import _codex, _payload, native_client


def _check_conflict(error, winner):
    assert error['code'] == 'revision_conflict'
    assert error.get('detail', error.get('details')) == {
        'graph_id': winner['graph']['graph_id'], 'base_revision': None, 'current_revision': winner['revision']}


def test_duplicate_create_is_account_local_and_preserves_every_saved_revision(analysts):
    alice, bob = analysts
    original = _graph('第一稿')
    draft = _graph('另一稿')
    first = alice.http('save', graph=original, create_only=True)
    before = alice.cli('list')
    for submit in (alice.http, alice.mcp):
        for graph in (original, draft):
            _check_conflict(submit('save', graph=graph, create_only=True, error='revision_conflict'), first)
        submit('save', graph=draft, create_only=True, base_revision=first['revision'], error='invalid_argument')
    assert alice.mcp('list') == before
    independent = bob.mcp('save', graph=draft, create_only=True)
    bob.http('show', revision=first['revision'], error='not_found')
    alice.cli('show', revision=independent['revision'], error='not_found')
    edited = alice.mcp('save', graph=draft, base_revision=first['revision'])
    assert edited == independent
    _check_conflict(alice.http('save', graph=original, create_only=True, error='revision_conflict'), edited)
    assert alice.http('save', graph=original, create_only=False) == first
    assert alice.cli('save', graph=draft) == edited
    assert alice.http('show', revision=first['revision']) == first
    assert len(alice.cli('list')['graphs']) == 2


def test_invalid_create_only_never_becomes_an_unconditional_save(analysts, tmp_path):
    alice, _ = analysts
    graph = _graph('草稿')
    invalid = [None, 0, 1, 'false', 'true', [], {}]
    ws = analysis.Workspace(tmp_path, {'username': 'reader', 'created_at': 'test'})
    headers = {'Authorization': 'Bearer ' + alice.token}
    for value in invalid:
        with pytest.raises(analysis.AnalysisError) as exc:
            ws.save(graph, create_only=value)
        assert exc.value.code == 'invalid_argument'
        reply = alice.client.post('/api/execute', headers=headers, json={
            'command': 'analysis.save', 'args': {'graph': graph, 'create_only': value}})
        assert reply.status_code == 400 and reply.json()['error']['code'] == 'invalid_argument'

    async def check_mcp():
        async with create_connected_server_and_client_session(alice.server) as session:
            for value in invalid:
                reply = await session.call_tool('analysis__save', {'graph': graph, 'create_only': value})
                assert reply.isError

    asyncio.run(check_mcp())
    assert ws.list() == alice.cli('list') == {'graphs': [], 'capsules': []}


def test_competing_cli_processes_publish_exactly_one_first_revision(live_root):
    accounts, base, cli, api = live_root
    gate = Barrier(4, timeout=15)

    def create(index):
        content = _graph(f'草稿 {index}')
        args = ['--graph-stdin'] if index % 2 else ['--graph', content]
        gate.wait()
        return subprocess.run([sys.executable, *base, '--json', 'analysis', 'save', '--create-only', *args],
                              input=content.encode('utf-8'), cwd=SOURCE, capture_output=True, timeout=40)

    with ThreadPoolExecutor(max_workers=4) as workers:
        replies = list(workers.map(create, range(4)))
    winner, = [json.loads(reply.stdout) for reply in replies if reply.returncode == 0]
    for reply in replies:
        if reply.returncode:
            _check_conflict(json.loads(reply.stderr)['error'], winner)
    rejected = subprocess.run([sys.executable, *base, '--json', 'analysis', 'save', '--create-only',
                               '--base-revision', winner['revision'], '--graph', _graph('替换')],
                              cwd=SOURCE, capture_output=True, timeout=40)
    assert rejected.returncode and json.loads(rejected.stderr)['error']['code'] == 'invalid_argument'
    plain = subprocess.run([sys.executable, *base, 'analysis', 'save', '--create-only', '--graph', _graph('草稿')],
                           cwd=SOURCE, capture_output=True, timeout=40)
    assert plain.returncode and b'revision_conflict' in plain.stderr and winner['revision'].encode() in plain.stderr
    row, = api('list')['graphs']
    assert row['current'] and row['revision'] == winner['revision']
    assert cli('show', revision=row['revision']) == winner
    store = ReceiptStore(accounts.data_root)
    rows = json.loads(store.index_path.read_bytes())
    assert [r['seq'] for r in rows] == list(range(1, len(rows) + 1))
    saves = [r for r in rows if r['command'] == 'analysis.save']
    assert len(saves) == 6 and sum(r['state'] == 'succeeded' for r in saves) == 1
    documents = [store.get(r['receipt_id']) for r in rows]
    assert all(b['prev_sha256'] == a['sha256'] for a, b in zip(documents, documents[1:]))


def test_overlapping_http_and_mcp_keep_output_errors_and_receipts_separate(analysts, tmp_path, monkeypatch):
    alice, _ = analysts
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    key = accounts.issue_mcp_key('alice', scope='analysis.save')['key']
    first, second, saved, finished = (Event() for _ in range(4))
    init, record = root_cli.RootApp.__init__, root_cli.RootApp._record_command_receipt

    def overlap(app, *args, **kwargs):
        if kwargs.get('token') == alice.token:
            first.set()
            assert second.wait(10)
        else:
            second.set()
            assert saved.wait(10)
        init(app, *args, **kwargs)

    def await_conflict(app, *args, **kwargs):
        record(app, *args, **kwargs)
        if app.explicit_token == alice.token:
            saved.set()
            assert finished.wait(10)

    # Hold the first command open through the second command's error and receipt.
    monkeypatch.setattr(root_cli.RootApp, '__init__', overlap)
    monkeypatch.setattr(root_cli.RootApp, '_record_command_receipt', await_conflict)
    headers = {'Authorization': 'Bearer ' + alice.token}
    with ThreadPoolExecutor(max_workers=1) as executor:
        http = executor.submit(alice.client.post, '/api/execute', headers=headers, json={
            'command': 'analysis.save', 'args': {'graph': _graph('网页'), 'create_only': True}})
        try:
            assert first.wait(10)
            mcp = mcp_server.dispatch_tool(tmp_path, key, 'analysis.save', {
                'graph': _graph('智能体'), 'create_only': True})
        finally:
            finished.set()
        body = http.result(timeout=12).raise_for_status().json()
    assert body['ok'] and body['result']['graph']['name'] == '网页'
    assert json.loads(body['console']['stdout']) == body['result'] and not body['console']['stderr']
    assert 'graph' not in mcp and '网页' not in json.dumps(mcp, ensure_ascii=False)
    _check_conflict(mcp['error'], body['result'])
    store = ReceiptStore(accounts.data_root)
    assert store.get(body['receipt_id'])['state'] == 'succeeded'
    assert sorted(r['state'] for r in store.list('analysis')) == ['failed', 'succeeded']


@native_client
@pytest.mark.parametrize('gateway', [('analysis.save,analysis.show,analysis.list', False)], indirect=True)
def test_codex_and_http_compete_to_create_then_review_and_edit(gateway, tmp_path):
    config, owner, cli, key_id = gateway
    gate = Barrier(2, timeout=15)
    with httpx.Client(base_url=config['url'].removesuffix('/mcp'), trust_env=False, timeout=20) as web:
        login = web.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        web.headers['Authorization'] = 'Bearer ' + login.raise_for_status().json()['token']

        def submit_http():
            gate.wait()
            return web.post('/api/execute', json={'command': 'analysis.save', 'args': {
                'graph': _graph('网页'), 'create_only': True}}).raise_for_status().json()

        with _codex(config, tmp_path / '并发建图') as (tools, call):
            schema = tools['analysis__save']['inputSchema']
            assert schema['properties']['create_only']['type'] == 'boolean' and schema['required'] == ['graph']
            with ThreadPoolExecutor(max_workers=1) as workers:
                other = workers.submit(submit_http)
                gate.wait()
                result = call('save', graph=_graph('智能体'), create_only=True)
                http = other.result(timeout=25)
            assert http['ok'] == bool(result.get('isError'))
            winner = http['result'] if http['ok'] else _payload(result)
            if not http['ok']:
                _check_conflict(http['error'], winner)
                result = call('save', graph=_graph('网页'), create_only=True)
            assert result['isError']
            _check_conflict(json.loads(result['content'][0]['text'])['error'], winner)
            row, = _payload(call('list'))['graphs']
            assert row['current'] and _payload(call('show', revision=row['revision'])) == winner
            revised = _payload(call('save', graph=_graph('确认后修订'), base_revision=row['revision']))
            history = _payload(call('list'))
            assert {r['revision']: r['current'] for r in history['graphs']} == {
                winner['revision']: False, revised['revision']: True}
    cli('mcp-token', 'revoke', key_id)
    assert owner.post('/mcp', headers=config['headers'], json={}).status_code == 401
    cli('logout')
    cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')
    assert cli('analysis', 'list') == history

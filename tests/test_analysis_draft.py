"""New-graph handoff under docs/protocol/{graph,capsule}.md."""

import asyncio
import hashlib
import json
import ssl

import pytest

from operonsi import mcp_server
from operonsi.accounts import Accounts
from test_analysis_create_only import _check_conflict
from test_analysis_http_mcp import connect, gateway
from test_analysis_json_stdin import BOM, _pipe
from test_analysis_named_outputs import INPUTS, _graph, _json
from test_analysis_stdio_live import live_root
from test_analysis_surfaces import analysts


def test_draft_never_changes_a_current_revision(analysts, tmp_path):
    alice, bob = analysts
    original = _graph()
    first = alice.http('draft', graph=_json(original))
    edit = dict(original, name='人工修订')
    manual = alice.cli('save', graph=_json(edit), base_revision=first['revision'])
    before = alice.cli('list')
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    for pattern in ('analysis.*', 'analysis.d*', '*.draft'):
        key = accounts.issue_mcp_key('alice', scope=pattern)['key']
        specs = mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))
        assert all(spec.command.id != 'analysis.draft' for spec in specs)
        assert mcp_server.dispatch_tool(tmp_path, key, 'analysis.draft', {})['error']['code'] == 'scope_denied'
    key = accounts.issue_mcp_key('alice', scope='@draft')['key']
    alice.server = mcp_server.build_server(tmp_path, key)
    for submit in (alice.cli, alice.http, alice.mcp):
        for graph in (original, edit):
            error = submit('draft', graph=_json(graph), error='revision_conflict')
            _check_conflict(error, manual)
        submit('draft', graph=_json(dict(original, graph_id='log_as_file', outputs={'result': 'cost_total.groups'})), error='invalid_graph')
    for opt in ({'create_only': False}, {'base_revision': manual['revision']}):
        reply = mcp_server.dispatch_tool(tmp_path, key, 'analysis.draft', dict(opt, graph=_json(original)))
        assert reply['error']['code'] == 'invalid_arguments'
    assert alice.http('list') == before and alice.mcp('show', revision=manual['revision']) == manual
    bob.http('show', revision=first['revision'], error='not_found')
    assert bob.cli('draft', graph=_json(original)) == first


def test_draft_cli_reads_one_graph_and_no_edit_flags(live_root):
    _, base, cli, api = live_root
    data = BOM + _json(_graph()).encode('utf-8')
    for extra in (['--create-only'], ['--base-revision', 'a' * 64], ['--graph', '{}']):
        assert _pipe(base, 'draft', '--graph-stdin', *extra, data=data).returncode
    assert cli('list') == {'graphs': [], 'capsules': []}
    reply = _pipe(base, 'draft', '--graph-stdin', data=data)
    assert reply.returncode == 0
    item = json.loads(reply.stdout)
    assert api('show', revision=item['revision']) == item
    assert api('jobs') == {'jobs': []}


@pytest.mark.parametrize('gateway', [('@draft', True)], indirect=True, ids=['draft'])
def test_draft_over_https_checks_and_packages_without_running(gateway, tmp_path, record_property):
    config, alice, cli, _ = gateway
    verify = ssl.create_default_context(cafile=str(tmp_path / 'data/tls/ca.pem'))

    async def journey():
        async with connect(config, verify) as (session, call):
            tools = {t.name: t.inputSchema for t in (await session.list_tools()).tools}
            assert set(tools) == {'analysis__' + v for v in 'discover draft show check build preview'.split()}
            schema = tools['analysis__draft']
            assert schema['required'] == ['graph'] and set(schema['properties']) == {'graph'}
            assert schema['additionalProperties'] is False
            graph = _graph()
            available = (await call('discover', library_id='tables'))['operators']
            for node in graph['nodes']:
                assert any(node['operator'].items() <= op.items() for op in available)
            draft = await call('draft', graph=_json(graph))
            rev = draft['revision']
            assert await call('show', revision=rev) == draft
            check = await call('check', revision=rev)
            assert check['valid'] and not check['inputs_checked'] and check['node_count'] == 6
            built = await call('build', revision=rev, inputs=_json(INPUTS))
        async with connect(config, verify) as (_, call):
            assert await call('show', revision=rev) == draft
            preview = await call('preview', capsule=built['capsule_id'], expanded=True)
            assert preview['graph'] == draft['graph'] and preview['revision'] == rev
            assert preview['graph']['outputs'] == graph['outputs']
            assert preview['sent'] is False and preview['target'] is None
            assert {row['id']: row['sha256'] for row in preview['inputs']} == {
                key: hashlib.sha256(value.encode()).hexdigest() for key, value in INPUTS.items()}
            assert all(_json(content) not in _json(preview) for content in INPUTS.values())
            return built, preview

    built, preview = asyncio.run(asyncio.wait_for(journey(), timeout=45))
    assert alice.post('/api/execute', json={'command': 'analysis.list'}).json()['result']['capsules'] == [
        dict(built, runs=[])]
    owner = alice.post('/api/auth/login', json={'account': 'owner', 'password': 'Owner-Test-12345'})
    headers = {'Authorization': 'Bearer ' + owner.raise_for_status().json()['token']}
    assert alice.post('/api/execute', headers=headers, json={'command': 'analysis.list'}).json()['result'] == {
        'graphs': [], 'capsules': []}
    cli('logout')
    cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')
    assert cli('analysis', 'preview', '--capsule', built['capsule_id'], '--expanded') == preview
    assert cli('analysis', 'list')['capsules'] == [dict(built, runs=[])]
    assert cli('analysis', 'jobs', '--expanded') == {'jobs': []}
    record_property('draft_preview', _json(dict(built, runs=[], outputs=preview['graph']['outputs'])))

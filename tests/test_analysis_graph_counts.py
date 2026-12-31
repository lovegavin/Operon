"""Graph summaries for docs/protocol/graph.md across the account's entry points."""

import json

import pytest

from operonsi import analysis
from scripts.build_operator_runtime import runtime_declaration
from test_analysis_http_mcp import gateway
from test_analysis_surfaces import analysts
from test_codex_mcp_live import _codex, _payload, native_client
from test_graph_bindings import catalog, graph


def _expand(draft):
    draft['inputs']['other'] = {'type': 'text', 'file': '第二表.csv'}
    draft['nodes'].append({**draft['nodes'][0], 'id': 'other', 'inputs': {'csv': 'input.other'}})
    draft['outputs'] = {}


def _expected(first, second):
    return [
        {'graph_id': first['graph']['graph_id'], 'name': first['graph']['name'],
         'revision': first['revision'], 'current': False, 'node_count': 3,
         'edge_count': 3, 'input_count': 1, 'output_count': 2},
        {'graph_id': second['graph']['graph_id'], 'name': second['graph']['name'],
         'revision': second['revision'], 'current': True, 'node_count': 4,
         'edge_count': 4, 'input_count': 2, 'output_count': 2},
    ]


def test_counts_follow_saved_revision_without_library_or_graph_details(analysts, monkeypatch):
    alice, bob = analysts
    draft = alice.http('discover')['example']['graph']
    first = alice.cli('save', graph=json.dumps(draft))
    _expand(draft)
    second = alice.mcp('save', graph=json.dumps(draft), base_revision=first['revision'])
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('unexpected catalog access'))
    for read, other in ((alice.cli, bob.cli), (alice.http, bob.http), (alice.mcp, bob.mcp)):
        listing = read('list')
        assert sorted(listing['graphs'], key=lambda row: row['current']) == _expected(first, second)
        assert listing['capsules'] == []
        assert read('show', revision=first['revision']) == first
        assert read('show', revision=second['revision']) == second
        assert other('list') == {'graphs': [], 'capsules': []}


def test_count_each_connected_input_port_even_with_a_shared_source(tmp_path, monkeypatch, graph, catalog):
    workspace = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})

    def graph_catalog(_, *, data, require_approved):
        assert data == workspace.data and require_approved is False
        return {k: (v, '') for k, v in catalog.items()}

    monkeypatch.setattr(analysis, '_graph_catalog', graph_catalog)
    graph['nodes'][0]['inputs']['right'] = 'b.rows'
    del graph['name']
    saved = workspace.save(json.dumps(graph))
    row, = workspace.list()['graphs']
    # Three readers use one raw input. Two merge ports share a reader's output.
    assert row == {'graph_id': graph['graph_id'], 'name': graph['graph_id'],
                   'revision': saved['revision'], 'current': True, 'node_count': 4,
                   'edge_count': 5, 'input_count': 1, 'output_count': 0}


def test_unnamed_custom_writer_ports_survive_library_removal(tmp_path, monkeypatch, graph, catalog):
    ws = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})
    writer = dict(library_id='prices', library_version='2.0.0', operator_id='custom.export')
    catalog['prices', '2.0.0', 'custom.export'] = dict(
        writer, inputs={'rows': 'form'}, outputs={'invoice': 'text', 'totals': 'text', 'summary': 'json'},
        parameters={}, **runtime_declaration())
    graph['nodes'].append(dict(id='write', operator=writer, params={}, inputs={'rows': 'a.rows'}))
    with monkeypatch.context() as installed:
        installed.setattr(analysis, '_graph_catalog', lambda *a, **k: {key: (meta, '') for key, meta in catalog.items()})
        original = ws.save(json.dumps(graph))
        graph['outputs'] = {'sales': 'write.invoice', 'copy': 'write.invoice'}
        edited = ws.save(json.dumps(graph), base_revision=original['revision'])
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('history looked up the current library'))
    rows = ws.list()['graphs']
    assert {r['revision']: r['output_count'] for r in rows} == {original['revision']: 2, edited['revision']: 2}
    assert ws.show(original['revision']) == original and ws.show(edited['revision']) == edited
    idx = ws.graphs / 'unnamed' / edited['revision']
    broken = json.loads(idx.read_bytes())
    broken['ports'].append('write.summary')
    idx.write_bytes(analysis._encode(broken))
    assert [r['revision'] for r in ws.list()['graphs']] == [original['revision']]
    assert ws.show(edited['revision']) == edited


@native_client
@pytest.mark.parametrize('gateway', [('analysis.discover,analysis.save,analysis.list', False)], indirect=True)
def test_codex_lists_counts_without_access_to_show(gateway, tmp_path):
    config, owner, cli, key_id = gateway
    with _codex(config, tmp_path / '画布') as (tools, call):
        assert set(tools) == {'analysis__discover', 'analysis__save', 'analysis__list'}
        discovery = _payload(call('discover', library_id='tables', bindings=True))
        draft, = discovery['example_graphs']
        assert draft == _payload(call('discover'))['example']['graph']
        assert {row['operator']['operator_id'] for row in discovery['bindings']} >= {
            'table.group', 'report.summary', 'chart.bar'}
        assert not _payload(call('list'))['graphs']
        first = _payload(call('save', graph=json.dumps(draft)))
        _expand(draft)
        second = _payload(call('save', graph=json.dumps(draft), base_revision=first['revision']))
        listing = _payload(call('list'))
        assert sorted(listing['graphs'], key=lambda row: row['current']) == _expected(first, second)
    cli('mcp-token', 'revoke', key_id)
    assert owner.post('/mcp', headers=config['headers'], json={}).status_code == 401
    assert owner.post('/api/execute', json={'command': 'analysis.list', 'args': {}}).json()['result']['graphs'] == []
    cli('logout')
    cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')
    assert cli('analysis', 'list') == listing


def test_unnamed_file_inventory_from_exact_frozen_revision(tmp_path, monkeypatch):
    ws = analysis.Workspace(tmp_path, {'username': 'alice', 'created_at': 'test'})
    graph = analysis._group_graph("id", "v")
    graph['outputs'] = {'sales': 'chart.svg', 'copy': 'chart.svg'}
    revision = ws.save(json.dumps(graph))['revision']
    assert ws.list()['graphs'][0]['output_count'] == 2
    cap = ws.build(revision, json.dumps({'csv': 'id,v\n001,1\n'}))['capsule_id']
    index = ws.graphs / 'unnamed' / revision
    index.unlink()
    monkeypatch.setattr(analysis, '_catalog', lambda: pytest.fail('history queried installed libraries'))
    original = (ws.capsules / cap / 'plan.json').read_bytes()
    assert ws.list()['graphs'][0]['output_count'] == 2
    assert not index.exists() and (ws.capsules / cap / 'plan.json').read_bytes() == original

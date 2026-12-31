"""The MCP surface an agent meets first: bounded shapes and a next step.

These assertions cover the five walls a fresh MCP client used to hit:
a sessions object instead of a list, an unfiltered operator search that
answered nothing, a saved-workflow list that returned every stored contract,
and an ambiguous canvas name.
"""
import asyncio
import json
import shlex
import sys
from types import SimpleNamespace

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from operonsi.accounts import Accounts
from operonsi.mcp_server import build_server


async def tool_json(session, tool_name, **args):
    reply = await session.call_tool(tool_name, args)
    assert not reply.isError, reply.content
    part, = reply.content
    return json.loads(part.text)


def descriptor(key, kind='operator', category='Statistics', title=None, summary=''):
    return {'id': key, 'kind': kind, 'title': title or key.upper(),
            'description': summary or key, 'category': category, 'version': '1.0.4',
            'title_aliases': [], 'documentation': {'summary': summary or key},
            'implementation': {'code_sha': 'a' * 64}}


def docs_with(tmp_path, monkeypatch, items):
    from operonsi.operator_docs import OperatorDocs
    monkeypatch.setattr('operonsi.plugins.active_descriptors', lambda state: items)
    return OperatorDocs(SimpleNamespace(directory=tmp_path, state=lambda: {'generation': 'g'}))


def test_remote_sessions_always_return_a_profiles_envelope(tmp_path):
    """The current remote session collection has one profiles array, even when empty."""
    from operonsi.root_remote import RemoteAdapter

    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    accounts.create('owner', 'owner')
    accounts.create('alice', 'agent')
    accounts.create('bob', 'agent')
    peer = tmp_path / 'peer workspace'
    remote = Accounts(peer / 'data', peer / 'secrets')
    password = 'Worker-Test-12345'
    remote.create('supervisor', 'owner')
    remote.create('worker', 'agent', password=password)
    command = shlex.join([sys.executable, '-B', '-m', 'operonsi.root_cli', '--root', str(peer), '__remote-exec'])

    async def journey():
        controller = RemoteAdapter(tmp_path, tmp_path / 'data', actor='owner')
        key = accounts.issue_mcp_key('alice', scope='remote.list,remote.login,remote.show')['key']
        async with create_connected_server_and_client_session(build_server(tmp_path, key)) as session:
            assert await tool_json(session, 'remote__list') == {'profiles': []}
            for name in ('east', 'west'):
                controller.add(name, 'loopback', exec=command)
                saved = await tool_json(session, 'remote__login', name=name, username='worker', password=password)
                assert saved['account'] == 'worker' and saved['expires_at']
            listed = await tool_json(session, 'remote__list')
            assert set(listed) == {'profiles'} and len(listed['profiles']) == 2
            assert {p['name'] for p in listed['profiles']} == {'east', 'west'}
            for row in listed['profiles']:
                assert row == await tool_json(session, 'remote__show', name=row['name'])
                assert row['logged_in'] is True and row['account'] == 'worker'
                assert row['accounts'] == {'worker': {'account': 'worker', 'expires_at': row['session_expires_at']}}
                assert row['next_action'] == 'remote.check'
            assert all(s not in json.dumps(listed) for s in (password, 'session_token', 'rses1_', 'actor_sessions', key))
        async with create_connected_server_and_client_session(build_server(tmp_path, key)) as session:
            assert await tool_json(session, 'remote__list') == listed
        other = accounts.issue_mcp_key('bob', scope='remote.list')['key']
        async with create_connected_server_and_client_session(build_server(tmp_path, other)) as session:
            profiles = await tool_json(session, 'remote__list')
            assert len(profiles['profiles']) == 2
            for row in profiles['profiles']:
                assert not row['logged_in'] and row['accounts'] == {} and row['next_action'] == 'remote.login'

    asyncio.run(journey())


def test_graph_revisions_list_labels_and_allow_exact_readback(tmp_path):
    """Listing is brief. A graph's full definition is fetched by its exact revision."""
    accounts = Accounts(tmp_path / 'data', tmp_path / 'secrets')
    accounts.create('owner', 'owner')
    accounts.create('alice', 'agent')
    key = accounts.issue_mcp_key('alice', scope='analysis.discover,analysis.save,analysis.list,analysis.show')['key']

    async def journey():
        async with create_connected_server_and_client_session(build_server(tmp_path, key)) as session:
            assert await tool_json(session, 'analysis__list') == {'graphs': [], 'capsules': []}
            graph = (await tool_json(session, 'analysis__discover'))['example']['graph']
            graph['name'] = '收入 1 / 蓝组'
            first = await tool_json(session, 'analysis__save', graph=json.dumps(graph))
            graph['nodes'][0]['params']['value'] = 'second_amount'
            second = await tool_json(session, 'analysis__save', graph=json.dumps(graph),
                                     base_revision=first['revision'])
            assert first['revision'] != second['revision']
            listing = await tool_json(session, 'analysis__list')
            assert set(listing) == {'graphs', 'capsules'} and listing['capsules'] == []
            assert sorted(listing['graphs'], key=lambda item: item['current']) == [
                {'graph_id': graph['graph_id'], 'name': graph['name'], 'revision': item['revision'], 'current': current,
                 'node_count': 3, 'edge_count': 3, 'input_count': 1, 'output_count': 2}
                for item, current in ((first, False), (second, True))]
            assert 'second_amount' not in json.dumps(listing)
            assert len(json.dumps(listing)) < len(json.dumps([first, second])) // 2
            for item in (first, second):
                assert await tool_json(session, 'analysis__show', revision=item['revision']) == item
            for invalid in ({'view': 'full'}, {'view': 'nonsense'}, {'workflow_id': 'ambiguous'}):
                reply = await session.call_tool('analysis__list', invalid)
                assert reply.isError and 'second_amount' not in reply.content[0].text
            assert await tool_json(session, 'analysis__list') == listing
        scoped = accounts.issue_mcp_key('alice', scope='analysis.list')['key']
        async with create_connected_server_and_client_session(build_server(tmp_path, scoped)) as session:
            tool, = (await session.list_tools()).tools
            assert tool.name == 'analysis__list' and not tool.inputSchema['properties']
            assert await tool_json(session, 'analysis__list') == listing
            denied = await session.call_tool('analysis__show', {'revision': second['revision']})
            assert denied.isError and 'second_amount' not in denied.content[0].text

    asyncio.run(journey())


def test_brief_workflow_projection_drops_stored_contracts():
    from operonsi.application import WorkflowService, brief_workflow
    inputs = [{'node_id': f'in{i}', 'label': f'input-{i}.csv',
               'contract': {'ndim': 2, 'columns': [f'c{j}' for j in range(20)]}}
              for i in range(20)]
    outputs = [{'node_id': 'pca', 'label': 'pcs', 'contract': {'ndim': 2}}]
    item = {'id': 'pca-demo', 'version': 3, 'name': 'PCA demo', 'nodes': 21,
            'updated_at': '2026-11-26T00:00:00Z',
            'interface': {'version': 1, 'inputs': inputs, 'outputs': outputs}}
    brief = brief_workflow(item)
    assert brief['inputs'][0] == 'input-0.csv' and len(brief['inputs']) == 20
    assert brief['outputs'] == ['pcs']
    assert brief['node_count'] == 21 and brief['version'] == 3
    assert 'nodes' not in brief and 'interface' not in brief
    assert json.dumps(brief).find('ndim') == -1
    assert len(json.dumps(brief)) < len(json.dumps(item)) // 2

    # The saved-route projection stores a count already; both shapes must work.
    counted = brief_workflow({**item, 'nodes': [{'id': 'a'}, {'id': 'b'}]})
    assert counted['node_count'] == 2

    application = SimpleNamespace(service=SimpleNamespace(
        routes=SimpleNamespace(list_saved=lambda: [item])))
    rows = WorkflowService(application).list('brief')
    assert rows[0]['node_count'] == 21 and 'interface' not in rows[0]
    with pytest.raises(Exception) as error:
        WorkflowService(application).list('nonsense')
    assert getattr(error.value, 'code', None) == 'invalid_view'


def test_empty_operator_search_explains_how_to_narrow(tmp_path, monkeypatch):
    docs = docs_with(tmp_path, monkeypatch,
                     [descriptor('pca', summary='Principal components'),
                      descriptor('tsne', summary='Embedding'),
                      descriptor('FASTA', kind='reader', category='Data')])
    page = docs.search()
    assert page['items'] == [] and page['total'] == 0
    guidance = page['guidance']
    assert guidance['counts'] == {'operator': 2, 'reader': 1}
    assert guidance['categories'][0] == {'name': 'Statistics', 'count': 2}
    assert 'query="pca"' in guidance['examples'] and 'kind="reader"' in guidance['examples']
    assert 'returns nothing on purpose' in guidance['message']


def test_empty_operator_search_guides_at_any_offset(tmp_path, monkeypatch):
    docs = docs_with(tmp_path, monkeypatch,
                     [descriptor('pca'), descriptor('FASTA', kind='reader', category='Data')])
    first = docs.search()
    paged = docs.search(offset=2)
    assert paged['items'] == [] and paged['total'] == 0
    assert paged['guidance'] == first['guidance']


def test_search_guidance_counts_only_the_filtered_subset(tmp_path, monkeypatch):
    docs = docs_with(tmp_path, monkeypatch,
                     [descriptor('pca'), descriptor('tsne'),
                      descriptor('FASTA', kind='reader', category='Data')])
    miss = docs.search('nothing-matches-this', kind='reader')
    assert miss['guidance']['counts'] == {'reader': 1}
    assert miss['guidance']['categories'] == [{'name': 'Data', 'count': 1}]
    assert 'category="Data"' in miss['guidance']['examples']
    assert 'category="Statistics"' not in miss['guidance']['examples']


def test_operator_search_browses_a_filter_and_answers_a_miss(tmp_path, monkeypatch):
    docs = docs_with(tmp_path, monkeypatch,
                     [descriptor('pca'), descriptor('tsne'),
                      descriptor('FASTA', kind='reader', category='Data')])
    readers = docs.search(kind='reader')
    assert [item['id'] for item in readers['items']] == ['FASTA']
    assert docs.search(category='Statistics')['total'] == 2
    miss = docs.search('nothing-matches-this')
    assert miss['items'] == [] and "nothing-matches-this" in miss['guidance']['message']


def test_pin_conflicts_keep_their_exception_type(monkeypatch):
    import operonsi.pins as pins

    class TypedConflict(ValueError):
        pass

    def conflicting(*args, **kwargs):
        raise TypedConflict('conflicting plugin versions')

    monkeypatch.setattr(pins, 'requirements', conflicting)
    graph = SimpleNamespace(nodes=[], plugin_lock={})
    candidate = {'generation': 'g', 'packages': [], 'descriptors': []}
    with pytest.raises(TypedConflict) as error:
        pins.resolve(graph, [candidate], {'descriptors': [], 'packages': []})
    assert type(error.value) is TypedConflict
    assert 'conflicting plugin versions' in str(error.value)


def test_canvas_context_names_the_window_and_the_document(tmp_path, monkeypatch):
    from operonsi.documents import DocumentHub
    monkeypatch.setattr('operonsi.documents.analyze_graph', lambda *a, **k: {'nodes': {}, 'edges': []})
    service = SimpleNamespace(directory=tmp_path, root=tmp_path, base_catalog={},
        settings=SimpleNamespace(input_roots=[]), routes=SimpleNamespace(save_workspace=lambda *a: None),
        plugins=SimpleNamespace(pin=lambda x: x, catalog_for=lambda *a: {}))
    hub = DocumentHub(service)
    graph = {'name': 'IL-7RA design', 'nodes': [], 'edges': []}
    session = hub.create({'schema_version': 1, 'active_id': 'main',
        'documents': [{'id': 'main', 'graph': graph}]}, name='表达矩阵 · 质量控制与降维')
    context = hub.context(session['id'])
    assert context['session_name'] == '表达矩阵 · 质量控制与降维'
    assert context['document_name'] == 'IL-7RA design'
    assert context['name'] == context['document_name']  # kept for older clients
    assert context['documents'] == [{'id': 'main', 'name': 'IL-7RA design', 'active': True}]
    assert context['document_count'] == 1 and context['documents_truncated'] is False


def test_canvas_context_bounds_a_large_document_list(tmp_path, monkeypatch):
    from operonsi.documents import DocumentHub
    monkeypatch.setattr('operonsi.documents.analyze_graph', lambda *a, **k: {'nodes': {}, 'edges': []})
    service = SimpleNamespace(directory=tmp_path, root=tmp_path, base_catalog={},
        settings=SimpleNamespace(input_roots=[]), routes=SimpleNamespace(save_workspace=lambda *a: None),
        plugins=SimpleNamespace(pin=lambda x: x, catalog_for=lambda *a: {}))
    hub = DocumentHub(service)
    documents = [{'id': f'doc-{i}', 'graph': {'name': f'doc-{i}', 'nodes': [], 'edges': []}}
                 for i in range(20)]
    session = hub.create({'schema_version': 1, 'active_id': 'doc-5', 'documents': documents},
                         name='many tabs')
    # The saved workspace model is capped at 20; older or externally written
    # session files may exceed that, so append the extra documents directly.
    state = hub.load(session['id'])
    state['workspace']['documents'].extend(
        {'id': f'doc-{i}', 'graph': {'name': f'doc-{i}', 'nodes': [], 'edges': []}}
        for i in range(20, 25))
    hub.save(state)
    context = hub.context(session['id'])
    assert context['document_count'] == 25 and context['documents_truncated'] is True
    assert len(context['documents']) == 20
    assert context['documents'][0] == {'id': 'doc-5', 'name': 'doc-5', 'active': True}
    assert all(document['id'] != 'doc-5' for document in context['documents'][1:])

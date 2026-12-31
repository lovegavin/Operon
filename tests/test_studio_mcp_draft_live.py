"""Draft handoff and explicit submission under docs/protocol/{graph,capsule,capsule-run}.md."""

import asyncio
from copy import deepcopy
from hashlib import sha256
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from test_analysis_stdio_live import SOURCE
from test_analysis_surfaces import provisioned
from test_iris_table_capsule import DATA, FIELDS, _bars, _check_groups, _expected, _json, _reference
from test_mcp_agent_contracts import tool_json
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_revisions_live import DRIVER, other_client


async def _draft(root, key):
    config = StdioServerParameters(command=sys.executable, cwd=str(SOURCE),
                                   args=['-B', '-m', 'operonsi.entry', '--root', str(root), 'mcp', 'serve'],
                                   env={'OPERONSI_MCP_TOKEN': key, 'TMPDIR': str(root)})
    async with stdio_client(config) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            assert tools == {'analysis__' + verb for verb in 'discover draft show check build preview'.split()}
            info = await tool_json(session, 'analysis__discover', bindings=True, library_id='tables')
            graph, = info['example_graphs']
            assert all(row['python_runtime']['asset'] for row in info['bindings'])
            graph.update(graph_id='iris_review', name='鸢尾花 · 分组复核')
            graph['nodes'][0]['params'] = {'group': 'species', 'value': 'sepal_length'}
            draft = await tool_json(session, 'analysis__draft', graph=_json(graph))
            revision = draft['revision']
            assert await tool_json(session, 'analysis__show', revision=revision) == draft
            check = await tool_json(session, 'analysis__check', revision=revision)
            assert check['valid'] and check['node_count'] == 3 and check['revision'] == revision
            return draft, sorted(tools)


async def _continue(root, key, capsule, run, first, expected):
    config = StdioServerParameters(command=sys.executable, cwd=str(SOURCE),
                                   args=['-B', '-m', 'operonsi.entry', '--root', str(root), 'mcp', 'serve'],
                                   env={'OPERONSI_MCP_TOKEN': key, 'TMPDIR': str(root)})
    async with stdio_client(config) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            assert tools == {'analysis__result', 'analysis__show', 'analysis__save'}
            log = await tool_json(session, 'analysis__result', capsule=capsule, run=run)
            assert log == expected and 'retain_forms' not in log
            step = log['steps'][0]
            assert step['outputs'].keys() == {'groups'} and step['port_sha256'].keys() == {'groups', 'form'}
            rows = step['outputs']['groups']
            assert len(rows) == 3 and sum(row['count'] for row in rows) == 150
            edited = log['revision']
            graph = (await tool_json(session, 'analysis__show', revision=edited))['graph']
            assert graph['graph_id'] == 'iris_review' and graph['nodes'][0]['params']['value'] == 'petal_length'
            graph['nodes'][0]['params']['value'] = 'petal_width'
            args = dict(graph=_json(graph), base_revision=first)
            stale = await session.call_tool('analysis__save', args)
            assert stale.isError and json.loads(stale.content[0].text)['error']['code'] == 'revision_conflict'
            return await tool_json(session, 'analysis__save', graph=args['graph'], base_revision=edited)


@pytest.fixture
def iris(record_property):
    spec = json.loads((DATA / 'expected.json').read_bytes())['iris']
    raw = (DATA / spec['file']).read_bytes()
    assert sha256(raw).hexdigest() == spec['sha256']
    query, reference = _reference(raw.decode('ascii'), spec)
    record_property('iris_reference', _json(dict(doi=spec['doi'], sha256=spec['sha256'], sqlite=query)))
    csv = ','.join((*FIELDS, 'species')) + '\n' + raw.decode('ascii')
    return csv, _expected(reference['petal_length'])


def _handoff(request):
    csv, _ = request.getfixturevalue('iris')
    return DRIVER + r"""
  await open(first, 'grouped', 'sepal_length');
  check(param().getClientRects().length && !param().disabled, 'editable value column');
  param().value = 'petal_length';
  param().dispatchEvent(new win.Event('input', {bubbles:true}));
  node('input.csv').click();
  const area = q('#canvas-inspector [data-input-text]');
  check(area.getClientRects().length && !area.disabled && !area.value, 'supply local input');
  area.value = """ + json.dumps(csv) + r""";
  area.dispatchEvent(new win.Event('input', {bubbles:true}));
  check(active('save'), 'save edited draft');
  canvas('save').click();
  await wait('new revision', () => hash(version()) && version() !== first && active('check'));
  const edited = version(), dialog = canvas('review-dialog'), receipt = canvas('receipt');
  canvas('check').click();
  await wait('check', () => dialog.open && dialog.dataset.view === 'check' && active('confirm-build'));
  check(!calls('build').length, 'check alone cannot build a capsule');
  canvas('confirm-build').click();
  await wait('preview', () => dialog.open && dialog.dataset.view === 'preview' && active('confirm-submit'));
  const capsule = canvas('result').textContent;
  check(dialog.textContent.includes(edited) && dialog.textContent.includes(capsule) &&
    canvas('target').value === 'local' && !calls('submit').length && !receipt.dataset.run,
    'review edited plan before local execution');
  await observe({lease:'preview', first, edited, capsule});
  canvas('confirm-submit').click();
  await wait('complete receipt', () => receipt.dataset.state === 'succeeded' && active('rerun'));
  check(receipt.dataset.capsule === capsule && canvas('progress').value === 3 &&
    canvas('progress').max === 3, 'all three steps complete');
  const source = canvas('outputs').closest('details');
  source.querySelector('summary').click();
  check(active('outputs'), 'visible final outputs');
  const steps = Array.from(canvas('steps').querySelectorAll('[data-step]'), step => ({
    id:step.dataset.step, outputs:JSON.parse(step.querySelector('pre').textContent)
  }));
  await observe({lease:'computed', run:receipt.dataset.run, outputs:JSON.parse(canvas('outputs').textContent), steps, trace});
  await revisions();
  // The fetch observer sees the response before Studio renders the refreshed rows.
  await wait('MCP revision visible', () => rows().length === 3 && load(first) && load(edited));
  const newer = rows().map(r => r.dataset.canvasGraphLoad).filter(id => id !== first && id !== edited);
  check(newer.length === 1, 'one new revision after MCP reconnect');
  await open(newer[0], 'grouped', 'petal_width');
  check(calls('submit').length === 1 && !calls('run').length, 'no implicit execution on handoff');
  await observe({continued: version(), value: param().value});
"""


@pytest.mark.usefixtures('provisioned')
@pytest.mark.parametrize('live_studio', [_handoff], indirect=True, ids=['mcp-draft'])
def test_mcp_draft_review_edit_and_submit(live_studio, other_client, iris, tmp_path, record_property):
    observations, resume, api, _ = other_client
    accounts = live_studio[2]
    issued = accounts.issue_mcp_key('alice', scope='@draft')
    try:
        draft, tools = asyncio.run(asyncio.wait_for(_draft(tmp_path, issued['key']), timeout=30))
    finally:
        accounts.revoke_mcp_key(issued['key_id'])
    first = draft['revision']
    listing = api('list')
    assert [item['revision'] for item in listing['graphs']] == [first]
    before = api('jobs')['jobs']
    assert listing['capsules'] == [] and before == []
    assert api('show', revision=first) == draft

    resume.set()
    preview = observations.get(timeout=35)
    assert preview.get('lease') == 'preview' and preview['first'] == first, preview
    edited, capsule = preview['edited'], preview['capsule']
    changed = deepcopy(draft['graph'])
    changed['nodes'][0]['params']['value'] = 'petal_length'
    assert api('show', revision=edited)['graph'] == changed
    listing = api('list')
    assert {row['revision']: row['current'] for row in listing['graphs']} == {first: False, edited: True}
    assert listing['capsules'] == [{'capsule_id': capsule, 'revision': edited, 'runs': []}]
    pending = api('jobs')['jobs']
    assert pending == []

    resume.set()
    seen = observations.get(timeout=40)
    assert 'run' in seen, seen
    actions = ['analysis.' + verb for verb in 'save check build preview submit'.split()]
    watched = set(actions) | {'analysis.run', 'analysis.group'}
    chain = [row for row in seen['trace'] if row['command'] in watched]
    assert [row['command'] for row in chain] == actions
    assert all(row['code'] == 'ok' for row in chain)
    assert chain[0]['base'] == first and chain[1]['revision'] == chain[2]['revision'] == edited
    job, = api('jobs')['jobs']
    assert job['run_id'] == seen['run'] and job['state'] == 'succeeded'
    record = api('result', capsule=capsule, run=seen['run'])
    assert record['revision'] == edited and record['result'] == seen['outputs']
    assert seen['steps'] == [{'id': step['id'], 'outputs': step['outputs']} for step in record['steps']]
    assert [step['id'] for step in seen['steps']] == [node['id'] for node in changed['nodes']]
    assert api('show', revision=first) == draft
    _, expected = iris
    result = record['result']
    groups = record['steps'][0]['outputs']['groups']
    _check_groups(groups, expected['groups'])
    assert result.keys() == {'chart', 'report'}
    assert record['file_sha256'] == {key: sha256(text.encode()).hexdigest() for key, text in result.items()}
    assert _bars(result['chart']) == expected['svg']
    assert result['report'] == expected['report']
    # A separate, limited MCP session reads the computation log and continues the same graph.
    follow = accounts.issue_mcp_key('alice', scope='analysis.result,analysis.show,analysis.save')
    try:
        continued = asyncio.run(asyncio.wait_for(
            _continue(tmp_path, follow['key'], capsule, seen['run'], first, record), timeout=30))
    finally:
        accounts.revoke_mcp_key(follow['key_id'])
    resume.set()
    returned = observations.get(timeout=35)
    assert returned == {'continued': continued['revision'], 'value': 'petal_width'}
    changed_again = deepcopy(changed)
    changed_again['nodes'][0]['params']['value'] = 'petal_width'
    assert continued['graph'] == changed_again and api('show', revision=edited)['graph'] == changed
    assert {row['revision']: row['current'] for row in api('list')['graphs']} == {
        first: False, edited: False, continued['revision']: True}
    assert api('result', capsule=capsule, run=seen['run']) == record and len(api('jobs')['jobs']) == 1
    record_property('mcp_draft_handoff', _json(dict(
        tools=tools, first=first, edited=edited, continued=continued['revision'], graph_id=changed['graph_id'],
        rejected_stale_write=True, port_sha256=record['steps'][0]['port_sha256'],
        capsule=capsule, run=seen['run'], chain=chain,
        jobs_at_handoff=len(before), jobs_at_preview=len(pending), groups=groups,
        file_sha256=record['file_sha256'])))

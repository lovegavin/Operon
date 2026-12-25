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
from test_iris_table_capsule import DATA, FIELDS, _bars, _check_groups, _expected, _json, _reference
from test_mcp_agent_contracts import tool_json
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_revisions_live import DRIVER, other_client


async def _draft(root, key):
    config = StdioServerParameters(command=sys.executable, cwd=str(SOURCE),
                                   args=['-B', '-m', 'operon.entry', '--root', str(root), 'mcp', 'serve'],
                                   env={'OPERON_MCP_TOKEN': key, 'TMPDIR': str(root)})
    async with stdio_client(config) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            assert tools == {'analysis__' + verb for verb in 'discover draft show check build preview'.split()}
            graph = (await tool_json(session, 'analysis__discover'))['example']['graph']
            graph.update(graph_id='iris_review', name='鸢尾花 · 分组复核')
            graph['nodes'][0]['params'] = {'group': 'species', 'value': 'sepal_length'}
            draft = await tool_json(session, 'analysis__draft', graph=_json(graph))
            revision = draft['revision']
            assert await tool_json(session, 'analysis__show', revision=revision) == draft
            check = await tool_json(session, 'analysis__check', revision=revision)
            assert check['valid'] and check['node_count'] == 3 and check['revision'] == revision
            return draft, sorted(tools)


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
  await observe({run:receipt.dataset.run, outputs:JSON.parse(canvas('outputs').textContent), steps, trace});
"""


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
    _check_groups(result['groups'], expected['groups'])
    assert _bars(result['chart']) == expected['svg']
    assert result['report'] == expected['report']
    record_property('mcp_draft_handoff', _json(dict(
        tools=tools, first=first, edited=edited, capsule=capsule, run=seen['run'], chain=chain,
        jobs_at_handoff=len(before), jobs_at_preview=len(pending), groups=result['groups'],
        outputs_sha256={key: sha256(_json(value).encode()).hexdigest() for key, value in result.items()})))

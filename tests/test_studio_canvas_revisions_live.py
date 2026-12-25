"""Concurrent edits and account boundaries for Studio revisions under docs/protocol/graph.md."""

from copy import deepcopy

import httpx
import pytest

from test_analysis_named_outputs import _graph, _json
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def other_client(live_studio):
    observations, resume, _, url = live_studio
    assert observations.get(timeout=35) == {'lease': 'ready'}
    with httpx.Client(base_url=url, trust_env=False, timeout=15) as web:
        def login(user):
            auth = web.post('/api/auth/login', json={'account': user, 'password': user.capitalize() + '-Test-12345'})
            web.headers['Authorization'] = 'Bearer ' + auth.raise_for_status().json()['token']

        def command(verb, error=None, **args):
            response = web.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
            data = response.raise_for_status().json()
            if error:
                assert not data['ok'] and data['error']['code'] == error and data['result'] is None
            else:
                assert data['ok'], data
            return data['result']

        login('alice')
        yield observations, resume, command, login


DRIVER = r"""/* canvas */
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const canvas = id => q('#canvas-' + id);
  const active = id => canvas(id).getClientRects().length && !canvas(id).matches(':disabled');
  const node = id => q('.workflow-node[data-node="' + id + '"]');
  const rows = () => [...canvas('saved-rows').querySelectorAll('[data-canvas-graph-load]')];
  const load = id => rows().find(row => row.dataset.canvasGraphLoad === id);
  const counts = id => Array.from(load(id).closest('tr').cells).slice(2,5).map(cell => cell.textContent.trim()).join('|');
  const search = text => {
    check(active('saved-search'), 'visible revision search');
    canvas('saved-search').value = text;
    canvas('saved-search').dispatchEvent(new win.Event('input', {bubbles:true}));
  };
  const version = () => canvas('revision').textContent.trim();
  const hash = id => /^[a-f0-9]{64}$/.test(id);
  const param = () => q('#canvas-inspector [data-param="value"]');
  const language = locale => {
    const select = q('#lang');
    select.value = locale;
    select.dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const trace = [], paths = [], send = win.fetch;
  const draftCSV = '门店,实收\n草稿门店,19\n';
  let delay, release, sentRaw = false;
  win.fetch = async (url, init) => {
    const path = new URL(url, win.location.href).pathname;
    paths.push(path);
    sentRaw ||= String(init?.body || '').includes('草稿门店');
    if (path !== '/api/execute') return send.call(win, url, init);
    const {command, args} = JSON.parse(init.body);
    const call = {command, revision:args?.revision, base:args?.base_revision};
    trace.push(call);
    const reply = await send.call(win, url, init);
    if (command.startsWith('analysis.')) {
      const data = await reply.clone().json();
      call.code = data.ok ? 'ok' : data.error.code;
      if (delay === command) {
        delay = null;
        await new Promise(resolve => { release = resolve; });
      }
    }
    return reply;
  };
  const calls = verb => trace.filter(call => call.command === 'analysis.' + verb);
  async function revisions() {
    if (canvas('saved-pool').matches(':popover-open')) return;
    const count = calls('list').length;
    check(active('open'), 'open graph enabled');
    canvas('open').click();
    await wait('visible revision list', () => active('saved-search') &&
      calls('list').length > count && calls('list').at(-1).code === 'ok');
  }
  async function open(id, key, expected) {
    await revisions();
    check(hash(id) && load(id)?.getClientRects().length && !load(id).disabled, 'available revision ' + id);
    load(id).click();
    await wait('open saved graph', () => version() === id && node(key) && !canvas('saved-pool').matches(':popover-open'));
    node(key).click();
    await wait('inspect ' + key, () => param()?.value === expected);
  }
  const palette = () => !q('#page-canvas').hidden && q('#canvas-palette [data-operator]');
  await wait('initial canvas', palette);
  await workspacePage('profile');
  await observe({lease:'ready'});
  await workspacePage('canvas');
  await wait('saved versions', () => palette() && rows().length === 1);
  const first = rows()[0].dataset.canvasGraphLoad;
  check(hash(first) && calls('discover').length && calls('list').length && !calls('show').length,
    'list revisions without opening graph bodies');
"""


CONFLICT = DRIVER + r"""
  check(counts(first) === '1|3 / 3|3', 'saved graph counts');
  await open(first, 'grouped', '预算');
  node('input.csv').click();
  const csv = () => q('#canvas-inspector [data-input-text]');
  csv().value = draftCSV;
  csv().dispatchEvent(new win.Event('input', {bubbles:true}));
  node('grouped').click();
  param().value = '实收';
  param().dispatchEvent(new win.Event('input', {bubbles:true}));
  const draft = () => param()?.value === '实收';
  const labels = [];
  for (const [action, column, locale] of [['save','应收','zh'], ['keep','含税','en']]) {
    check(draft() && active(action), 'draft ready ' + action);
    await observe({lease:'edited', first, column});
    const count = calls('save').length;
    canvas(action).click();
    await wait('revision conflict', () => calls('save')[count]?.code === 'revision_conflict' && active('compare'));
    language(locale);
    labels.push(canvas('compare').textContent);
    check(draft() && !active('keep') && !active('save'), 'review before replacing latest revision');
    canvas('compare').click();
    await wait('review ' + column, () => !canvas('result').hidden &&
      canvas('result').textContent.includes(column) && active('keep'));
    check(draft(), 'review does not replace draft');
    node('input.csv').click();
    check(csv().value === draftCSV, 'review preserves local input');
    node('grouped').click();
    await observe({lease:'reviewed', column, latest:calls('show').at(-1).revision});
  }
  check(labels[0] !== labels[1] && /[\u4e00-\u9fff]/.test(labels[0]) && /[A-Za-z]/.test(labels[1]),
    'translated comparison control');
  canvas('keep').click();
  await wait('saved reviewed draft', () => calls('save')[2]?.code === 'ok' &&
    hash(version()) && version() !== first && load(version()) && rows().length === 4);
  const kept = version();
  check(!active('keep') && !active('compare'), 'resolved conflict');
  await revisions();
  search(first);
  check(rows().length === 1 && load(first), 'search exact old revision');
  await open(first, 'grouped', '预算');
  node('input.csv').click();
  check(!csv().value, 'opening a saved revision discards unsaved text');
  node('grouped').click();
  language('zh');
  check(version() === first && param()?.value === '预算', 'old revision survives translation');
  await revisions();
  search('');
  check(rows().length === 4 && load(kept), 'show every revision again');
  await open(kept, 'grouped', '实收');
  check(!canvas('result').textContent.includes('含税'), 'no stale comparison');
  check(!sentRaw, 'raw input stays local before build');
  await observe({kept, trace, paths});
"""


def _verify_trace(seen, record_property):
    trace = seen['trace']
    assert not any(c['command'].startswith(('graph.', 'slot.', 'slot-installer.')) for c in trace)
    assert not any(p.startswith(('/api/graphs', '/api/plans', '/api/slots')) for p in seen['paths'])
    assert not any(c['command'] in {'analysis.build', 'analysis.run', 'analysis.submit'} for c in trace)
    record_property('canvas_revision_requests', _json(trace))
    return trace


def _column(graph, value):
    draft = deepcopy(graph)
    group = next(node for node in draft['nodes'] if node['id'] == 'grouped')
    group['params'] = {'group': '门店', 'value': value}
    return draft


EXACT = DRIVER + r"""
  await observe({lease:'original', first});
  await revisions();
  await wait('second graph mentions revision', () => rows().length === 2);
  search(first.slice(0,12));
  check(rows().length === 2, 'short search includes names');
  search('  ' + first.toUpperCase() + ' ');
  check(rows().length === 1 && load(first), 'exact revision never matches a graph name');
  language('en');
  await open(first, 'grouped', '预算');
  check(canvas('status').textContent.includes('Reselect inputs'), 'graph does not restore raw data');
  await observe({loaded:version(), trace, paths});
"""


@pytest.mark.parametrize('live_studio', [EXACT], indirect=True, ids=['review-by-revision'])
def test_review_exact_revision_even_when_another_name_mentions_it(other_client, record_property):
    observations, resume, api, _ = other_client
    graph = _column(api('discover')['example']['graph'], '预算')
    first = api('draft', graph=_json(graph))['revision']
    resume.set()
    assert observations.get(timeout=35) == {'lease': 'original', 'first': first}
    api('draft', graph=_json(dict(graph, graph_id='review', name='复核自 ' + first)))
    resume.set()
    seen = observations.get(timeout=35)
    assert seen.get('loaded') == first, seen
    trace = _verify_trace(seen, record_property)
    assert [c['revision'] for c in trace if c['command'] == 'analysis.show'] == [first]


MULTILINE = DRIVER + r"""
  await open(first, 'grouped', '预算');
  check(canvas('name').value === '分析 复核 交接', 'single-line display keeps name boundaries');
  param().value = '实收';
  param().dispatchEvent(new win.Event('input', {bubbles:true}));
  canvas('save').click();
  await wait('unchanged graph name', () => hash(version()) && version() !== first && active('save'));
  const edited = version();
  canvas('name').value = '新名称';
  canvas('name').dispatchEvent(new win.Event('input', {bubbles:true}));
  check(!version(), 'explicit name edit dirties the revision');
  canvas('save').click();
  await wait('new graph name', () => hash(version()) && version() !== edited && active('save'));
  await observe({edited, renamed:version(), trace, paths});
"""


@pytest.mark.parametrize('live_studio', [MULTILINE], indirect=True, ids=['multiline-name'])
def test_canvas_preserves_name_until_explicit_rename(other_client, record_property):
    observations, resume, api, _ = other_client
    graph = _column(api('discover')['example']['graph'], '预算')
    graph['name'] = '分析\r\n复核\n交接'
    first = api('save', graph=_json(graph))
    resume.set()
    seen = observations.get(timeout=35)
    assert 'renamed' in seen, seen
    _verify_trace(seen, record_property)
    revised = _column(graph, '实收')
    assert api('show', revision=seen['edited'])['graph'] == revised
    assert api('show', revision=seen['renamed'])['graph'] == dict(revised, name='新名称')
    assert api('show', revision=first['revision'])['graph'] == graph


FIRST_SAVE = r"""
  const csv = '门店,实收\n草稿门店,19\n';
  input('csv', csv);
  input('group', '门店');
  input('value', '实收');
  const win = doc.defaultView, send = win.fetch, attempts = [];
  win.fetch = async (url, init) => {
    if (url === '/api/execute') {
      const {command, args} = JSON.parse(init.body);
      if (command === 'analysis.save') {
        check(!init.body.includes('草稿门店'), 'never send the CSV while saving');
        attempts.push({create:args.create_only, base:args.base_revision});
      }
    }
    return send.call(win, url, init);
  };
  await observe({lease:'ready'});
  await click('save');
  check(!field('conflict').hidden && field('keep').disabled, 'other session created the graph');
  await click('compare');
  check(field('comparison').textContent.includes('预算') && field('csv').value === csv, 'review without editing');
  await observe({lease:'review', current:field('newer').textContent});
  await click('keep');
  check(field('conflict').hidden && field('csv').value === csv && field('value').value === '实收', 'keep draft');
  await observe({kept:field('revision').textContent, attempts});
"""


@pytest.mark.parametrize('live_studio', [FIRST_SAVE], indirect=True, ids=['new-analysis'])
def test_first_save_in_csv_editor_reviews_a_concurrent_creation(other_client):
    observations, resume, api, _ = other_client
    graph = api('discover')['example']['graph']
    first = api('save', graph=_json(_column(graph, '预算')))
    resume.set()
    assert observations.get(timeout=35) == {'lease': 'review', 'current': first['revision']}
    listing = api('list')
    assert not listing['capsules'] and len(listing['graphs']) == 1
    assert listing['graphs'][0]['revision'] == first['revision']
    resume.set()
    result = observations.get(timeout=35)
    assert result.get('attempts') == [{'create': True}, {'base': first['revision']}], result
    assert api('show', revision=result['kept'])['graph'] == _column(first['graph'], '实收')
    assert api('show', revision=first['revision']) == first
    assert not api('list')['capsules']


@pytest.mark.parametrize('live_studio', [CONFLICT], indirect=True, ids=['review-twice'])
def test_canvas_reconsider_latest_change_before_keeping_draft(other_client, record_property):
    observations, resume, api, _ = other_client
    graph = api('discover')['example']['graph']
    initial = api('save', graph=_json(_column(graph, '预算')))
    latest = initial['revision']
    revisions = [latest]
    resume.set()
    for column in ('应收', '含税'):
        seen = observations.get(timeout=35)
        assert seen == {'lease': 'edited', 'first': initial['revision'], 'column': column}, seen
        latest = api('save', graph=_json(_column(graph, column)), base_revision=latest)['revision']
        revisions.append(latest)
        resume.set()
        reviewed = observations.get(timeout=35)
        assert reviewed == {'lease': 'reviewed', 'column': column, 'latest': latest}, reviewed
        assert {row['revision'] for row in api('list')['graphs']} == set(revisions)
        resume.set()
    seen = observations.get(timeout=35)
    assert 'kept' in seen, seen
    trace = _verify_trace(seen, record_property)
    saves = [c for c in trace if c['command'] == 'analysis.save']
    assert [c['base'] for c in saves] == revisions
    assert [c['code'] for c in saves] == ['revision_conflict', 'revision_conflict', 'ok']
    revisions.append(seen['kept'])
    history = api('list')
    assert not history['capsules'] and len(history['graphs']) == 4
    assert [r['revision'] for r in history['graphs'] if r['current']] == [seen['kept']]
    for revision, value in zip(revisions, ('预算', '应收', '含税', '实收'), strict=True):
        assert api('show', revision=revision)['graph'] == _column(initial['graph'], value)


LATE_READ = DRIVER + r"""
  check(counts(first) === '2|7 / 7|7', 'seven-node graph counts');
  await open(first, 'sales_total', '收入');
  check(node('input.sales') && node('input.costs') && node('regions') && node('cost_report'), 'two-input graph');
  node('cost_total').click();
  check(param().value === '支出', 'independent branch');
  const clear = (bob = false) => {
    const page = q('#page-canvas');
    const contents = [page.textContent, ...Array.from(page.querySelectorAll('input,textarea'), el => el.value)].join('');
    const ownList = bob ? rows().length === 1 && rows()[0].closest('tr').textContent.includes('Bob budget') :
      !rows().length;
    check(ownList && !load(first) && !page.querySelector('.workflow-node') && !param() &&
      !contents.includes(first) &&
      !contents.includes('按大区收入和按店支出') && !contents.includes('支出'), 'private canvas cleared');
  };
  await revisions();
  check(active('saved-refresh') && load(first)?.getClientRects().length, 'can refresh or reload before logout');
  delay = 'analysis.' + verb;
  if (verb === 'list') canvas('saved-refresh').click();
  else load(first).click();
  await wait('hold verified ' + verb, () => release);
  check(calls(verb).at(-1).code === 'ok', 'hold a genuine successful response');
  await logout();
  clear();
  const lists = calls('list').length;
  q('#login-account').value = 'bob';
  q('#login-password').value = 'Bob-Test-12345';
  q('#login-form').requestSubmit();
  await wait('Bob canvas', () => q('#whoami').textContent === 'bob' && palette() &&
    calls('list').length > lists && calls('list').at(-1).code === 'ok');
  clear(true);
  const bobRevision = rows()[0].dataset.canvasGraphLoad;
  release();
  await new Promise(done => setTimeout(done, 0));
  language('en');
  clear(true);
  check(canvas('undo').disabled && canvas('redo').disabled, 'no previous account undo history');
  await open(bobRevision, 'grouped', 'Bob value');
  check(!node('input.sales') && !node('regions'), 'only own graph under shared graph ID');
  await observe({first, bobRevision, trace, paths});
"""


@pytest.mark.parametrize('live_studio', ["const verb = '" + verb + "';\n" + LATE_READ for verb in ('list', 'show')],
                         indirect=True, ids=['late-list', 'late-show'])
def test_canvas_discard_reads_that_finish_after_account_change(other_client, record_property):
    observations, resume, api, login = other_client
    saved = api('save', graph=_json(_graph()))
    login('bob')
    draft = _column(api('discover')['example']['graph'], 'Bob value')
    draft.update(graph_id=saved['graph']['graph_id'], name='Bob budget')
    own = api('save', graph=_json(draft))
    login('alice')
    resume.set()
    seen = observations.get(timeout=45)
    assert seen.get('first') == saved['revision'], seen
    trace = _verify_trace(seen, record_property)
    assert not any(call['command'] == 'analysis.save' for call in trace)
    assert api('show', revision=saved['revision']) == saved
    login('bob')
    assert seen['bobRevision'] == own['revision']
    assert api('show', revision=own['revision']) == own
    row, = api('list')['graphs']
    assert row['revision'] == own['revision'] and row['current']
    api('show', revision=saved['revision'], error='not_found')

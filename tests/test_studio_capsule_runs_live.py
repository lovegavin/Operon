"""Use the same saved plan and record across Studio pages. See docs/protocol/capsule-run.md."""

import json

import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_revisions_live import other_client


DRIVER = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const page = q('#page-capsules'), rows = q('#capsule-rows'), detail = q('#capsule-detail');
  const target = q('#run-target'), picker = q('#run-capsule'), start = q('#run-capsule-start');
  const select = (el, value) => {
    el.value = value;
    check(el.value === value, 'select ' + value);
    el.dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const trace = [], runs = [], send = win.fetch;
  let drop, delay, release;
  win.fetch = async (url, init) => {
    if (url !== '/api/execute') return send.call(win, url, init);
    const {command, args} = JSON.parse(init.body);
    trace.push(command);
    if (command === 'analysis.run') runs.push(args);
    const reply = await send.call(win, url, init);
    if (command === 'analysis.run' && drop) {
      drop = false;
      const result = (await reply.json()).result;
      check(result.status === 'succeeded', 'lost response follows a real write');
      throw new win.TypeError('response lost');
    }
    if (command === delay) {
      delay = null;
      await reply.clone().json();
      await new Promise(resolve => {release = resolve;});
    }
    return reply;
  };
  await observe({lease:'ready'});
  async function visit() {
    q('a[href="#/capsules"]').click();
    const count = trace.filter(c => c === 'analysis.list').length;
    await wait('load user capsules', () => !page.hidden && rows.querySelector('[data-capsule]') &&
      trace.filter(c => c === 'analysis.list').length > count);
  }
  await visit();
  const capsule = rows.querySelector('[data-capsule]').dataset.capsule;
  const verify = () => rows.querySelector('[data-capsule]').click();
  const run = async () => {
    select(picker, capsule);
    select(target, 'local');
    await wait('enable run', () => !start.disabled);
    start.click();
    start.click();
    await wait('run result', () => !q('#page-analysis').hidden && field('capsule').value === capsule);
  };
  check(!target.value && start.disabled && !runs.length, 'explicit target and explicit run');
"""

RECOVER = DRIVER + r"""
  verify();
  await wait('verified', () => detail.textContent.includes(capsule) && detail.textContent.includes('table.group'));
  check(!detail.textContent.includes('西店'), 'raw data excluded from inspection');
  drop = true;
  await run();
  check(!field('recovery').hidden && !field('run-id').value && runs.length === 1, 'pending after lost reply');
  const request = field('request-id').textContent;
  await visit();
  select(picker, capsule);
  select(target, 'local');
  await wait('run button', () => !start.disabled);
  start.click();
  await wait('pending guard', () => !q('#run-status').hidden && !start.disabled);
  check(runs.length === 1 && !page.hidden, 'another page cannot replace a pending request');
  q('a[href="#/analysis"]').click();
  await wait('pending run', () => !q('#page-analysis').hidden && !field('retry').disabled);
  await click('retry');
  const first = await result();
  check(first.capsule === capsule && first.run && runs.length === 2 && request === runs[1].request_id, 'same request');
  await observe({lease:'retried', first:first.run, request});
  await visit();
  await run();
  const second = await result();
  check(second.capsule === capsule && second.run !== first.run && runs.length === 3, 'explicit rerun');
  await visit();
  rows.querySelector('[data-capsule-open]').click();
  await wait('inspect runs', () => !q('#page-analysis').hidden && options('runs').length === 2);
  check(!field('run-id').value && field('result').hidden, 'no automatic result selection');
  input('run-id', first.run);
  await click('lookup');
  check((await result()).report === first.report, 'recover original report');
  await observe({runs, trace, capsule, first:first.run, second:second.run, rows:second.rows});
"""

FAIL = DRIVER + r"""
  await run();
  const failed = field('run-id').value;
  check(failed && field('result').hidden && field('named').hidden && field('recovery').hidden, 'real failed run');
  await visit();
  delay = 'analysis.preview';
  verify();
  await wait('held plan', () => release);
  await logout();
  const empty = () => !page.textContent.includes(capsule) && !picker.value && !detail.textContent &&
    !rows.querySelector('[data-capsule]') && !field('run-id').value;
  check(empty(), 'clear private capsule and run');
  q('#login-account').value = 'owner';
  q('#login-password').value = 'Owner-Test-12345';
  q('#login-form').requestSubmit();
  await wait('owner list', () => q('#whoami').textContent === 'owner' &&
    !page.hidden && rows.textContent.trim() && !rows.querySelector('[data-capsule]'));
  release();
  await new Promise(resolve => setTimeout(resolve, 100));
  check(empty(), 'owner cannot see another user’s plan');
  await observe({failed, runs, trace, capsule});
"""


@pytest.mark.parametrize('live_studio,valid', [(RECOVER, True), (FAIL, False)], indirect=['live_studio'],
                         ids=['reconnect', 'failure-signout'])
def test_capsule_page_verification_execution_and_history(other_client, tmp_path, valid, record_property):
    observations, resume, api, _ = other_client
    graph = api('discover')['example']['graph']
    revision = api('save', graph=json.dumps(graph), create_only=True)['revision']
    raw = 'group,value\n西店,7\n西店,' + ('5' if valid else 'bad') + '\n'
    capsule = api('build', revision=revision, inputs=json.dumps({'csv': raw}))['capsule_id']
    plan, = (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')
    original = plan.read_bytes()
    resume.set()
    if valid:
        retried = observations.get(timeout=45)
        assert retried.get('lease') == 'retried', retried
        assert api('list')['capsules'][0]['runs'] == [retried['first']]
        resume.set()
    seen = observations.get(timeout=45)
    assert seen.get('capsule') == capsule, seen
    assert not any(name.startswith(('graph.', 'slot.', 'capsule.', 'remote.', 'run.')) for name in seen['trace'])
    assert seen['trace'].count('analysis.preview') == 1
    assert all(set(a) == {'capsule', 'request_id'} and a['capsule'] == capsule for a in seen['runs'])
    ids = [a['request_id'] for a in seen['runs']]
    records = {path.stem: json.loads(path.read_bytes())['record'] for path in (plan.parent / 'runs').glob('*.json')}
    assert plan.read_bytes() == original and not list((plan.parents[2] / 'cache').iterdir())
    if valid:
        assert len(ids) == 3 and ids[0] == ids[1] == retried['request'] and ids[2] != ids[0]
        assert seen['rows'] == [['西店', '2', '12', '6']]
        assert set(records) == {seen['first'], seen['second']}
        assert len({record['result_sha256'] for record in records.values()}) == 1
        assert all(record['status'] == 'succeeded' and len(record['steps']) == 3 for record in records.values())
    else:
        assert len(ids) == 1 and list(records) == [seen['failed']]
        failure = records[seen['failed']]
        assert failure['status'] == 'failed' and 'result' not in failure
        assert failure['error']['code'] == 'step_failed' and len(failure['steps']) == 1
        assert failure['steps'][0]['status'] == 'failed'
    for run, record in records.items():
        if valid:
            assert api('result', capsule=capsule, run=run) == record
        else:
            api('result', capsule=capsule, run=run, error='step_failed')
            api('export', capsule=capsule, run=run, error='step_failed')
    record_property('capsule_runs', json.dumps({'revision': revision, 'capsule': capsule, 'requests': ids,
                                                'runs': sorted(records), 'commands': seen['trace']}))


INCOMPLETE = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const change = (el, value) => {
    el.value = value;
    el.dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const language = value => change(q('#lang'), value);
  const warnings = ['#analysis-saved-warning', '#analysis-matches-warning', '#asset-history-warning'];
  const trace = [], send = win.fetch;
  let delay = false, release;
  win.fetch = async (url, init) => {
    if (url !== '/api/execute') return send.call(win, url, init);
    const {command, args} = JSON.parse(init.body);
    trace.push(command);
    const response = await send.call(win, url, init);
    if (delay && command === 'analysis.list' && args.group) {
      delay = false;
      await response.clone().json();
      await new Promise(resolve => { release = resolve; });
    }
    return response;
  };
  await observe({lease:'ready'});
  await click('refresh');
  language('zh');
  check(options('saved').length === 1 && options('capsules').length === 2 &&
    !field('saved').textContent.includes('最新保存') && field('saved-warning').innerText.includes('2 项无法核验'),
    'two inventory problems with no assumed current');
  input('group', '门店');
  input('value', '实收');
  await click('find');
  check(!field('history').hidden && field('matches-warning').innerText.includes('2 项无法核验') &&
    options('matches').length === 1 && !field('run-id').value && field('result').hidden, 'no automatic result');
  const run = options('matches')[0];
  change(field('matches'), run);
  language('en');
  check(field('matches-warning').innerText.includes('2 entries') && field('matches').value === run,
    'translate incomplete search and keep selection');
  await click('lookup');
  const saved = await result();
  check(saved.run === run && saved.rows[0][2] === '44' && !field('matches-warning').hidden, 'verified lookup');
  input('value', '预算');
  check(field('matches-warning').hidden && !options('matches').length, 'discard old matches');
  await click('find');
  check(field('history').hidden && field('matches-warning').innerText.includes('1 entry') &&
    field('status').innerText.includes('among verified runs') && !field('status').innerText.includes('No matching runs'),
    'distinguish unknown from a complete empty search');
  q('#nav a[href="#/canvas"]').click();
  await wait('canvas list', () => q('#canvas-saved-summary').innerText.includes('2 entries') &&
    q('[data-canvas-graph-load]'));
  q('#nav a[href="#/capsules"]').click();
  await wait('capsules', () => q('#capsule-scope-note').innerText.includes('2 entries') &&
    q('#capsule-rows').querySelectorAll('[data-capsule]').length === 2);
  language('zh');
  check(q('#capsule-scope-note').innerText.includes('2 项无法核验') &&
    q('#capsule-graph-context').innerText.includes('2 项无法核验'), 'capsule list and revision picker');
  q('#nav a[href="#/assets"]').click();
  await wait('asset plans', () => q('#asset-history-warning').innerText.includes('2 项无法核验') &&
    q('#asset-plan-capsule').options.length === 2);
  language('en');
  check(q('#asset-history-warning').innerText.includes('2 entries'), 'asset history localization');
  q('#nav a[href="#/analysis"]').click();
  await wait('reopen', () => !q('#page-analysis').hidden && !field('saved-warning').hidden);
  await observe({lease:'restore', run, capsule:saved.capsule, rows:saved.rows});
  await click('refresh');
  check(field('saved-warning').hidden && field('saved').textContent.includes('Latest save') &&
    options('capsules').length === 3, 'newly verified saves after refresh');
  input('value', '预算');
  await click('find');
  check(field('matches-warning').hidden && field('status').textContent.includes('No matching runs'), 'complete empty');
  input('value', '实收');
  delay = true;
  field('find').click();
  const start = Date.now();
  while (!release && Date.now() - start < 12000) await new Promise(resolve => setTimeout(resolve, 25));
  check(release, 'hold older account response');
  await logout();
  const empty = () => warnings.every(id => q(id).hidden && !q(id).textContent) &&
    !options('matches').length && !options('saved').length && !field('capsule').value &&
    !q('#capsule-scope-note').textContent && !q('#canvas-saved-summary').textContent;
  check(empty(), 'clear every history warning and result');
  await login('Bob');
  release();
  await new Promise(resolve => setTimeout(resolve, 120));
  check(empty(), 'ignore late reply from another account');
  await observe({trace, run, checked:true});
"""


@pytest.mark.parametrize('live_studio', [INCOMPLETE], indirect=True, ids=['partial-and-repaired'])
def test_studio_distinguishes_incomplete_history_from_no_matches(other_client, tmp_path, record_property):
    observations, resume, api, _ = other_client
    columns = {'group': '门店', 'value': '实收'}
    rows = [api('group', csv=f'门店,实收\n杭州,{n}\n', **columns) for n in (44, 51, 62)]
    base, = (tmp_path / 'data/analysis').iterdir()
    marker, = (base / 'graphs/current').iterdir()
    plan = base / 'capsules' / rows[1]['capsule_id'] / 'plan.json'
    record = base / 'capsules' / rows[2]['capsule_id'] / 'runs' / (rows[2]['run_id'] + '.json')
    saved = {path: path.read_bytes() for path in (marker, plan, record)}
    before = api('list')
    for path in saved:
        path.write_bytes(b'{}')
    resume.set()
    seen = observations.get(timeout=50)
    assert seen.get('lease') == 'restore', seen
    assert seen['run'] == rows[0]['run_id'] and seen['capsule'] == rows[0]['capsule_id']
    assert seen['rows'] == [['杭州', '1', '44', '44']]
    for path, data in saved.items():
        assert path.read_bytes() == b'{}'
        path.write_bytes(data)
    resume.set()
    done = observations.get(timeout=35)
    assert done.get('checked') and done.get('run') == seen['run'], done
    assert before == api('list') and len(api('list', **columns)['matches']) == 3
    trace = [c for c in done['trace'] if c.startswith('analysis.')]
    assert set(trace) <= {'analysis.discover', 'analysis.list', 'analysis.jobs', 'analysis.result', 'analysis.export'}
    assert trace.count('analysis.export') == 1 and 'analysis.result' not in trace
    record_property('partial_studio', json.dumps({'run': seen['run'], 'capsule': seen['capsule'], 'trace': trace}))

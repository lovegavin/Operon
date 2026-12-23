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

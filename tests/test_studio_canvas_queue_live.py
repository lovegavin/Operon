"""Multiple live canvas jobs and read-only reconnection per docs/protocol/capsule-run.md."""

import hashlib
import json
import threading

import pytest

from operonsi.analysis_queue import LocalQueue
from operonsi.capsules import interpreter
from src.web.v0 import commands
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import BUILD, CHART, SETUP, _digest, runtime
from test_studio_queue_live import _wait_for


READY = SETUP + CHART + BUILD + r"""
  const frame = win.frameElement;
  frame.width = 1280;
  frame.height = 900;
  const get = id => frame.contentDocument?.getElementById('canvas-' + id);
  const rows = () => [...(get('job-list')?.querySelectorAll('[data-run]') || [])];
  const row = id => rows().find(el => el.dataset.run === id);
  const state = id => row(id)?.dataset.state;
  const selected = () => get('receipt')?.dataset.run;
  const activeRow = id => rows().every(el =>
    el.getAttribute('aria-pressed') === String(el.dataset.run === id));
  const detail = id => get('receipt')?.querySelector('#canvas-' + id);
  const progress = n => visible(detail('progress')) && detail('progress').max === 2 &&
    detail('progress').value === n;
  const snapshot = () => Object.fromEntries(rows().map(el => [el.dataset.run, el.dataset.state]));
  const times = () => Object.fromEntries(rows().map(el =>
    [el.dataset.run, Date.parse(el.querySelector('.job-time')?.dateTime)]));
  async function choose(run) {
    const button = row(run);
    check(button?.matches('button') && visible(button) && button.innerText.trim(), 'selectable job ' + run);
    button.click();
    await wait('receipt for ' + run, () => selected() === run && get('receipt').dataset.capsule === capsule);
    check(activeRow(run), 'selected job and visible receipt agree');
  }
  async function read(run) {
    await choose(run);
    await wait('complete job ' + run, () => selected() === run && progress(2) && visible(detail('rerun')) &&
      get('receipt').dataset.state === 'succeeded' && detail('outputs')?.textContent);
    const raw = detail('outputs'), wrapper = raw.closest('details');
    if (wrapper && !wrapper.open) wrapper.querySelector('summary').click();
    check(visible(raw) && get('receipt').innerText.includes(run), 'selected final result ' + run);
    const steps = [...detail('steps').querySelectorAll('[data-step]')].map(step => {
      if (!step.open) step.querySelector('summary').click();
      const pre = step.querySelector('pre');
      check(visible(pre), 'selected step output ' + step.dataset.step);
      return {id:step.dataset.step, outputs:JSON.parse(pre.textContent)};
    });
    return {run, steps, content:raw.textContent};
  }

  const currentAccount = () => !c('target') && !q('#run-target') &&
    c('target-summary').textContent.includes('alice');
  check(currentAccount(), 'job uses the signed-in account on the current root');
  await observe({lease:'ready', capsule, saved});
"""

PAIR = READY + r"""
  press('confirm-submit');
  await wait('first job held at chart', () => selected() && state(selected()) === 'started' &&
    progress(1) && receipt.innerText.includes('chart.bar') && visible(c('submit')));
  const first = selected();
  const toggle = get('toggle-queue');
  toggle.click();
  check(get('queue-body').hidden && toggle.getAttribute('aria-expanded') === 'false', 'fold running queue');
  toggle.click();
  check(!get('queue-body').hidden && toggle.getAttribute('aria-expanded') === 'true' && selected() === first,
    'expand without changing selection');
  check(rows().length === 1 && !detail('outputs'), 'only first job, no partial result');
  press('submit');
  await wait('review same capsule while first runs', preview);
  check(dialog.innerText.includes(capsule) && currentAccount() &&
    calls('submit').length === 1 && calls('build-files').length === 1 && !calls('build').length, 'review does not enqueue or rebuild');
  press('confirm-submit');
  await wait('two distinct concurrent rows', () => rows().length === 2 && state(first) === 'started' &&
    rows().some(el => el.dataset.run && el.dataset.run !== first && el.dataset.state === 'queued'));
  const second = rows().find(el => el.dataset.run !== first).dataset.run;
  await choose(first);
  await wait('first checkpoint', () => progress(1) && receipt.innerText.includes('chart.bar'));
  await choose(second);
  await wait('queued details', () => receipt.dataset.state === 'queued' && progress(0));
  check(!detail('outputs') && !receipt.innerText.includes('chart.bar'), 'no previous job output or operator');
"""

QUEUE = PAIR + r"""
  // Observe even transient switches while the unselected job finishes.
  const changes = [];
  const watcher = new win.MutationObserver(records => {
    for (const change of records) if (change.oldValue !== second) changes.push(change.oldValue);
    if (selected() !== second) changes.push(selected());
  });
  watcher.observe(receipt, {attributes:true, attributeOldValue:true, attributeFilter:['data-run']});
  await wait('both admission times without a manual refresh', () =>
    [first, second].every(id => Number.isFinite(times()[id]) &&
      row(id).querySelector('.job-time').textContent !== '—'));
  await observe({lease:'both', first, second, states:snapshot(), selected:selected(), times:times()});
  await wait('unselected first finished; second held at chart', () =>
    state(first) === 'succeeded' && state(second) === 'started' && progress(1));
  check(selected() === second && activeRow(second) && !changes.length && !detail('outputs'),
    'background updates leave selection alone');
  await observe({lease:'advanced', states:snapshot(), selected:selected()});
  const complete = () => rows().length === 2 && [first, second].every(id =>
    state(id) === 'succeeded' && visible(row(id)));
  await wait('both jobs succeeded', complete);
  check(selected() === second && activeRow(second) && !changes.length, 'selected job still active');
  watcher.disconnect();
  const completed = [await read(first), await read(second)];
  check(calls('submit').length === 2 && !calls('run').length, 'two submissions before reload');
  await observe({lease:'completed', completed, states:snapshot(), times:times()});
  win.location.reload();
  await wait('both jobs restored after reload', () => frame.contentDocument !== doc && complete());
  const restored = [await read(first), await read(second)];
  await observe({restored, states:snapshot(), times:times()});
"""


CANCEL = PAIR + r"""
  const questions = [], confirm = win.confirm;
  win.confirm = message => { questions.push(message); return questions.length === 2; };
  await wait('queued cancellation available', () => visible(detail('cancel-job')));
  press('cancel-job');
  check(questions.length === 1 && questions[0].includes(second) && !questions[0].includes(first) &&
    state(second) === 'queued' && !calls('cancel').length, 'declining does not cancel');
  press('cancel-job');
  win.confirm = confirm;
  check(questions.length === 2 && questions[1] === questions[0], 'confirmed exact queued job');
  const cancelled = () => selected() === second && activeRow(second) && state(second) === 'cancelled' &&
    receipt.dataset.state === 'cancelled' && visible(detail('rerun')) && progress(0);
  await wait('cancel second run', cancelled);
  check(!detail('cancel-job') && !detail('outputs') && !detail('steps').querySelector('[data-step]') &&
    !calls('export').length && state(first) === 'started', 'no partial output or cancellation of first');
  await observe({lease:'cancelled', first, second, states:snapshot(), questions});
  await wait('first completes independently', () => state(first) === 'succeeded');
  check(cancelled() && !detail('outputs'), 'first completion cannot overwrite cancelled details');
  const success = await read(first);
  check(visible(detail('export')) && visible(detail('extract')), 'successful job offers explicit result actions');
  await choose(second);
  await wait('cancelled details after switch', cancelled);
  check(!detail('outputs') && !receipt.querySelector('.canvas-result-chart') &&
    !detail('export') && !detail('extract'), 'cancelled job has no result actions or stale output');

  const states = snapshot();
  const empty = () => !rows().length && !selected() && !receipt.textContent && get('queue').hidden;
  await logout();
  check(empty(), 'sign-out removes both job rows and details');
  const previous = calls('jobs').length;
  await login('Bob', 'canvas');
  await wait('other account queue read', () => calls('jobs').length > previous && !get('reload-jobs').disabled);
  check(q('#whoami').textContent === 'bob' && empty() &&
    [first, second, capsule].every(id => !get('queue').innerHTML.includes(id)), 'no job in other account');
  await logout();
  await login('Alice', 'canvas');
  await wait('original jobs restored', () => rows().length === 2 &&
    state(first) === 'succeeded' && state(second) === 'cancelled' && visible(row(second)));
  await choose(second);
  await wait('cancelled record restored', cancelled);
  check(!detail('outputs') && !detail('cancel-job'), 'restored cancellation is terminal');
  await observe({states, restored:snapshot(), success, cancelled:calls('cancel').map(row => row.args),
    submissions:calls('submit').length, exports:calls('export').map(row => row.args.run)});
"""


LOST = READY + r"""
  const transport = win.fetch, replies = [];
  win.fetch = async (url, options) => {
    const response = await transport.call(win, url, options);
    if (url === '/api/execute' && JSON.parse(options.body).command === 'analysis.submit') {
      const payload = await response.clone().json();
      replies.push(payload.ok && payload.result.run_id);
      if (replies.length === 1) throw new win.TypeError('Connection closed after admission');
    }
    return response;
  };
  press('confirm-submit');
  await wait('unconfirmed submission', () => replies[0] && visible(detail('refresh')));
  const run = replies[0], request = calls('submit')[0].args.request_id;
  check(request && receipt.innerText.includes(request) && !selected() && get('submit').disabled &&
    !detail('outputs') && calls('submit').length === 1, 'preserve unconfirmed request without a new submit');
  await observe({lease:'lost', run, request});

  const reads = calls('jobs').length;
  press('reload-jobs');
  await wait('admitted run found independently', () => calls('jobs').length > reads &&
    visible(row(run)) && state(run) === 'succeeded' && visible(get('reload-jobs')));
  check(!selected() && receipt.innerText.includes(request) && visible(detail('refresh')) &&
    get('submit').disabled && calls('submit').length === 1, 'history does not claim an unconfirmed request');
  press('refresh');
  await wait('retry reconciled the same run', () => selected() === run && rows().length === 1 &&
    visible(row(run)) && activeRow(run) && visible(detail('rerun')) && visible(get('submit')));
  check(replies.length === 2 && replies[1] === run && calls('submit').length === 2 &&
    !receipt.querySelector('.error-text') && !detail('refresh'), 'one confirmed receipt');
  const recovered = await read(run);
  press('reload-jobs');
  await wait('recheck queue', () => calls('jobs').length > reads + 1 && visible(get('reload-jobs')));
  check(rows().length === 1 && selected() === run && activeRow(run), 'reconciled job remains unique');
  await observe({result:recovered, states:snapshot(), replies, submissions:calls('submit').map(item => item.args)});
"""


@pytest.mark.parametrize('live_studio', [QUEUE], indirect=True, ids=['two-local-runs'])
def test_canvas_queue_switches_details_and_restores_both_runs(runtime, live_studio, monkeypatch, record_property):
    observed, resume, accounts, _ = live_studio

    def milestone(name):
        item = observed.get(timeout=40)
        assert item.get('lease') == name, item
        return item

    preview = milestone('ready')
    capsule = preview['capsule']
    queue = LocalQueue(accounts, accounts.list(only='alice')[0])
    folder = queue.workspace.capsules / capsule
    plan_path, runs = folder / 'plan.json', folder / 'runs'
    original = plan_path.read_bytes()
    assert json.loads(original)['manifest']['graph.json'] == preview['saved']
    assert queue.jobs()['jobs'] == []
    execute, launch = commands.execute, interpreter._run
    requests, attempted = [], []
    release = [threading.Event(), threading.Event()]

    # Observe the real HTTP bridge across reload, including duplicate requests with the same ID.
    def trace(root, spec, args, *rest, **kwargs):
        if spec.id.startswith('analysis.'):
            requests.append((spec.id, dict(args)))
        return execute(root, spec, args, *rest, **kwargs)

    def pause_each_chart(env, operator, inputs, params, **kwargs):
        name = operator[0]['operator_id']
        attempted.append(name)
        if name == 'chart.bar':
            assert release[attempted.count(name) - 1].wait(45)
        return launch(env, operator, inputs, params, **kwargs)

    monkeypatch.setattr(commands, 'execute', trace)
    monkeypatch.setattr(interpreter, '_run', pause_each_chart)

    def verify_states(view, expected):
        assert view['states'] == expected
        assert {job['run_id']: job['state'] for job in queue.jobs()['jobs']} == expected

    try:
        resume.set()
        both = milestone('both')
        first, second = both['first'], both['second']
        assert first != second == both['selected']
        verify_states(both, {first: 'started', second: 'queued'})
        assert both['times'] == {job['run_id']: job['submitted_ms']
                                 for job in queue.jobs(expanded=True)['jobs']}
        assert attempted == ['table.group', 'chart.bar'] and not list(runs.glob('*.json'))
        release[0].set()
        resume.set()
        advanced = milestone('advanced')
        assert advanced['selected'] == second
        verify_states(advanced, {first: 'succeeded', second: 'started'})
        assert attempted == ['table.group', 'chart.bar'] * 2
        assert [path.stem for path in runs.glob('*.json')] == [first]
    finally:
        for event in release:
            event.set()
        resume.set()

    completed = milestone('completed')
    expected = {first: 'succeeded', second: 'succeeded'}
    verify_states(completed, expected)
    records = {file.stem: file.read_bytes() for file in runs.glob('*.json')}
    assert records.keys() == expected.keys()
    assert [row['run'] for row in completed['completed']] == [first, second]
    digests = {}
    for view in completed['completed']:
        run = view['run']
        envelope = json.loads(records[run])
        record = envelope['record']
        assert _digest(record) == envelope['sha256'] and record['status'] == 'succeeded'
        assert (record['run_id'], record['capsule_id'], record['revision']) == (run, capsule, preview['saved'])
        assert view['steps'] == [dict(id=s['id'], outputs=s['outputs']) for s in record['steps']]
        assert json.loads(view['content']) == record['result']
        assert set(record['result']) == {'chart'} and record['result']['chart'].startswith('<svg')
        assert record['steps'][0]['outputs']['groups'] == [{'group': '北店', 'count': 2, 'sum': 12, 'mean': 6}]
        assert hashlib.sha256(view['content'].encode()).hexdigest() == record['result_sha256']
        digests[run] = record['result_sha256']

    boundary = len(requests)
    resume.set()
    reopened = observed.get(timeout=40)
    assert reopened.get('restored') == completed['completed'], reopened
    assert reopened['times'] == completed['times'] == both['times']
    verify_states(reopened, expected)
    assert plan_path.read_bytes() == original
    assert records == {file.stem: file.read_bytes() for file in runs.glob('*.json')}
    assert attempted == ['table.group', 'chart.bar'] * 2
    submissions = [args for name, args in requests if name == 'analysis.submit']
    assert len(submissions) == len({args['request_id'] for args in submissions}) == 2
    assert all(args['capsule'] == capsule and 'resume_from' not in args for args in submissions)
    assert {args['run'] for name, args in requests if name == 'analysis.status'} == expected.keys()
    restored = [name for name, _ in requests[boundary:]]
    assert ('analysis.jobs', {'expanded': True}) in requests[boundary:]
    assert not {'analysis.submit', 'analysis.build', 'analysis.run', 'analysis.delegate'}.intersection(restored)
    record_property('canvas_queue', json.dumps(dict(
        capsule=capsule, revision=preview['saved'], plan_sha256=hashlib.sha256(original).hexdigest(),
        concurrent=both, background_update=advanced, restored=reopened['states'],
        result_sha256=digests, operators=attempted, submissions=len(submissions), after_reload=restored,
        plan_and_records_unchanged=True,
    )))


@pytest.mark.parametrize('live_studio', [CANCEL], indirect=True, ids=['cancel-queued'])
def test_canvas_cancel_queued_job_keeps_first_and_clears_on_signout(runtime, live_studio, monkeypatch, record_property):
    observed, resume, accounts, _ = live_studio
    preview = observed.get(timeout=40)
    assert preview.get('lease') == 'ready', preview
    capsule = preview['capsule']
    queue = LocalQueue(accounts, accounts.list(only='alice')[0])
    folder = queue.workspace.capsules / capsule
    plan = (folder / 'plan.json').read_bytes()
    launch, release, attempted = interpreter._run, threading.Event(), []

    def pause_chart(env, operator, inputs, params, **kwargs):
        attempted.append(operator[0]['operator_id'])
        if attempted[-1] == 'chart.bar':
            assert release.wait(45)
        return launch(env, operator, inputs, params, **kwargs)

    monkeypatch.setattr(interpreter, '_run', pause_chart)
    try:
        resume.set()
        cancelled = observed.get(timeout=40)
        assert cancelled.get('lease') == 'cancelled', cancelled
        first, second = cancelled['first'], cancelled['second']
        assert first != second and cancelled['states'] == {first: 'started', second: 'cancelled'}
        assert queue.status(first)['progress']['completed'] == 1 and queue.status(second)['state'] == 'cancelled'
        path, = (folder / 'runs').glob('*.json')
        before = path.read_bytes()
        record = json.loads(before)['record']
        assert record['run_id'] == path.stem == second and record['capsule_id'] == capsule
        assert record['status'] == 'failed' and record['error']['code'] == 'cancelled'
        assert record['steps'] == [] and 'result' not in record and 'result_sha256' not in record
    finally:
        release.set()
        resume.set()

    done = observed.get(timeout=45)
    assert done.get('states') == {first: 'succeeded', second: 'cancelled'}, done
    assert done['states'] == done['restored'] == {job['run_id']: job['state'] for job in queue.jobs()['jobs']}
    assert done['cancelled'] == [{'run': second}] and done['submissions'] == 2
    assert not done['exports'] and attempted == ['table.group', 'chart.bar']
    assert path.read_bytes() == before and (folder / 'plan.json').read_bytes() == plan
    assert {p.stem for p in (folder / 'runs').glob('*.json')} == {first, second}
    success = queue.workspace.result(capsule, first)
    assert done['success']['run'] == first and json.loads(done['success']['content']) == success['result']
    assert LocalQueue(accounts, accounts.list(only='bob')[0]).jobs() == {'jobs': []}
    record_property('canvas_queue_cancel', json.dumps(dict(
        capsule=capsule, initial=cancelled, restored=done['restored'], cancelled=done['cancelled'],
        operators=attempted, successful_result_sha256=success['result_sha256'], other_account_jobs=[],
        cancelled_record_sha256=hashlib.sha256(before).hexdigest(), submissions=done['submissions'],
    ), ensure_ascii=False))


@pytest.mark.parametrize('live_studio', [LOST], indirect=True, ids=['lost-submit'])
def test_canvas_retry_after_queue_reload_merges_the_original_run(runtime, live_studio, monkeypatch, record_property):
    observed, resume, accounts, _ = live_studio
    ready = observed.get(timeout=40)
    assert ready.get('lease') == 'ready', ready
    capsule = ready['capsule']
    queue = LocalQueue(accounts, accounts.list(only='alice')[0])
    folder = queue.workspace.capsules / capsule
    submissions, submit = [], LocalQueue.submit

    def track(self, capsule, request_id, resume_from=None, *, retain_forms=False):
        assert not retain_forms
        submissions.append({'capsule': capsule, 'request_id': request_id})
        return submit(self, capsule, request_id, resume_from, retain_forms=retain_forms)

    monkeypatch.setattr(LocalQueue, 'submit', track)
    resume.set()
    lost = observed.get(timeout=40)
    assert lost.get('lease') == 'lost', lost
    run = lost['run']
    request = {'capsule': capsule, 'request_id': lost['request']}
    assert submissions == [request]
    status = _wait_for(queue, run, 'succeeded')
    assert status['capsule_id'] == capsule and queue.jobs()['jobs'] == [status]
    path, = (folder / 'runs').glob('*.json')
    original = path.read_bytes()
    assert path.stem == run
    resume.set()
    done = observed.get(timeout=40)
    assert done.get('states') == {run: 'succeeded'}, done
    assert done['submissions'] == submissions == [request, request]
    assert done['replies'] == [run, run] and queue.jobs()['jobs'] == [status]
    assert list((folder / 'runs').glob('*.json')) == [path] and path.read_bytes() == original
    record = json.loads(original)['record']
    assert done['result']['run'] == run and json.loads(done['result']['content']) == record['result']
    assert done['result']['steps'] == [dict(id=s['id'], outputs=s['outputs']) for s in record['steps']]
    record_property('canvas_queue_retry', json.dumps(dict(
        submissions=submissions, returned_run_ids=done['replies'], final_queue=done['states'],
        dropped_first_response=True, refreshed_before_retry=True, record_unchanged=True,
        record_sha256=hashlib.sha256(original).hexdigest(), result_sha256=record['result_sha256'],
    )))

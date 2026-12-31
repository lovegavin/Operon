"""Chromium drives background runs through the live local workspace."""

from contextlib import contextmanager
import json
import threading
import time

import httpx
import pytest

from operonsi.analysis import _worker_lease
from operonsi.analysis_queue import LocalQueue
from operonsi.capsules import interpreter
from test_analysis_surfaces import provisioned
from test_studio_analysis_live import live_studio, studio_chrome, verify_exports, wait_for_downloads


pytestmark = pytest.mark.usefixtures('provisioned')


QUEUE_DRIVER = r"""
  const panel = field('queue-panel'), jobs = field('jobs');
  const selected = () => jobs.selectedOptions[0];
  const choose = run => {
    jobs.value = run;
    jobs.dispatchEvent(new Event('change', {bubbles:true}));
    check(jobs.value === run && !field('job-open').disabled, 'selected background run');
  };
  const requireState = async (run, expected) => {
    await wait(expected, () => jobs.value === run && selected()?.dataset.state === expected);
    check(selected().dataset.capsule && selected().textContent.includes(run), 'visible identity');
  };
  const empty = () => !field('run-id').value && !field('capsule').value &&
    field('result').hidden && !field('download-chart').hasAttribute('href');
  const language = locale => {
    const picker = doc.querySelector('#lang');
    picker.value = locale;
    picker.dispatchEvent(new Event('change', {bubbles:true}));
  };
  async function start() {
    await click('queue');
    await wait('background submission', () => panel.open && jobs.value);
    check(selected().dataset.capsule === capsule && field('result').hidden, 'frozen plan');
    return jobs.value;
  }
  async function openPanel() {
    check(!panel.open && !options('jobs').length, 'fresh account');
    panel.querySelector('summary').click();
    await wait('background jobs', () => panel.open && !field('job-refresh').disabled);
  }
  async function openRun(run) {
    choose(run);
    const plan = selected().dataset.capsule;
    await click('job-open');
    check(field('run-id').value === run && field('capsule').value === plan &&
      field('result').hidden && !field('lookup').disabled, 'choose without reading');
    await click('lookup');
  }
  input('group', '部门'); input('value', '金额');
  input('csv', '部门,金额\n研发,7\n"市场,华南",-2\n研发,5\n研发,\n');
  check(field('queue').disabled, 'no submission before build');
  await save();
  await click('build');
  let capsule = field('capsule').value;
  check(capsule && !field('queue').disabled, 'ready to queue');
  await observe({lease:'ready', capsule});
"""


STUDIO_CHECK = QUEUE_DRIVER + r"""
  const first = await start();
  await requireState(first, 'queued');
  check(!field('job-cancel').disabled && field('job-status').textContent, 'cancel queued work');
  const zh = selected().textContent;
  language('en');
  check(jobs.value === first && selected().textContent !== zh &&
    /queued/i.test(selected().textContent), 'translated queued job');
  await click('job-cancel');
  await requireState(first, 'cancelled');
  check(field('job-cancel').disabled, 'disable repeated cancellation');
  await click('job-refresh');
  await requireState(first, 'cancelled');
  check(field('result').hidden, 'refresh does not export');
  const second = await start();
  check(second !== first, 'distinct resubmission');
  await requireState(second, 'queued');
  await click('job-refresh');
  await requireState(second, 'queued');
  check(options('jobs').length === 2 && options('jobs').includes(first), 'queue history');
  await logout();
  check(!panel.open && !options('jobs').length && !field('job-status').textContent.includes(second) &&
    empty(), 'sign-out clears selections');
  await login('Bob');
  await openPanel();
  await click('job-refresh');
  check(empty() && !options('jobs').length && field('job-cancel').disabled &&
    field('job-open').disabled && !panel.textContent.includes(capsule), 'private job history');
  await observe({lease:'signed-out', first, second});
  await click('job-refresh');
  check(!options('jobs').length && empty(), 'other account cannot see a finished run');
  await logout();
  await login('Alice');
  await openPanel();
  await wait('restored jobs', () => options('jobs').length === 2);
  check(empty() && !jobs.value && field('job-open').disabled && field('job-cancel').disabled,
    'choose explicitly after login');
  choose(first);
  await requireState(first, 'cancelled');
  choose(second);
  await requireState(second, 'succeeded');
  const en = selected().textContent;
  language('zh');
  check(selected().textContent !== en && jobs.value === second, 'translate while preserving selection');
  await click('job-refresh');
  await requireState(second, 'succeeded');
  check(empty() && field('job-cancel').disabled, 'refresh without opening');
  await openRun(second);
  const output = await result();
  check(output.run === second && output.capsule === capsule, 'exact job lookup');
  const originalStatus = field('status').textContent;
  await click('job-refresh');
  check(field('status').textContent === originalStatus && (await result()).run === second,
    'refresh preserves displayed results');
  for (const kind of ['chart','report']) field('download-' + kind).click();
  await observe({downloading:true});
  await openRun(first);
  check(field('result').hidden && !field('download-chart').hasAttribute('href') &&
    field('status').textContent, 'cancelled run cannot reuse previous output');
  await observe(output);
"""


@contextmanager
def _hold_queue(tmp_path):
    directory = tmp_path / 'data' / 'analysis-queue'
    directory.mkdir(exist_ok=True)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with _worker_lease(directory) as acquired:
            if acquired:
                yield
                return
        time.sleep(.05)
    pytest.fail('Could not hold the local dispatcher')


def _wait_for(queue, run, expected):
    deadline = time.monotonic() + 20
    while True:
        row = queue.status(run)
        if row['state'] == expected:
            return row
        assert time.monotonic() < deadline, row
        time.sleep(.05)


def _alice(accounts):
    return LocalQueue(accounts, accounts.list(only='alice')[0])


@pytest.mark.parametrize('live_studio', [STUDIO_CHECK], indirect=True, ids=['reconnect'])
def test_queued_analysis_cancel_resubmit_logout_reconnect_and_export(live_studio, tmp_path, record_property):
    observations, resume, accounts, url = live_studio
    ready = observations.get(timeout=35)
    assert ready.get('lease') == 'ready', ready
    capsule = ready['capsule']
    queue = _alice(accounts)
    with _hold_queue(tmp_path):
        resume.set()
        seen = observations.get(timeout=35)
        assert seen.get('lease') == 'signed-out', seen
        first, second = seen['first'], seen['second']
        cancelled = {'capsule_id': capsule, 'run_id': first, 'state': 'cancelled'}
        pending = {'capsule_id': capsule, 'run_id': second, 'state': 'queued'}
        assert queue.jobs() == {'jobs': [cancelled, pending]}
        assert not (queue.workspace.capsules / capsule / 'runs' / (second + '.json')).exists()
        with httpx.Client(base_url=url, trust_env=False, timeout=10) as client:
            auth = client.post('/api/auth/login', json={'account': 'bob', 'password': 'Bob-Test-12345'})
            client.headers['Authorization'] = 'Bearer ' + auth.raise_for_status().json()['token']
            for verb in ('status', 'cancel'):
                reply = client.post('/api/execute', json={'command': 'analysis.' + verb, 'args': {'run': second}})
                assert reply.raise_for_status().json()['error']['code'] == 'not_found'
                assert capsule not in reply.text
        assert queue.status(second) == pending
    finished = _wait_for(queue, second, 'succeeded')
    assert finished == {**pending, 'state': 'succeeded'}
    record_property('finished_while_signed_out', True)
    resume.set()
    download = observations.get(timeout=35)
    assert download == {'downloading': True}, download
    files = wait_for_downloads(tmp_path)
    resume.set()
    output = observations.get(timeout=35)
    assert output.get('rows') == [['市场,华南', '1', '-2', '-2'], ['研发', '2', '12', '6']], output
    assert output['run'] == second and output['capsule'] == capsule
    for kind, key in [('chart.svg', 'chart'), ('report.txt', 'report')]:
        assert (files / kind).read_bytes() == output[key].encode()
    history = verify_exports(tmp_path, accounts, url, output, files)
    assert history['capsules'][0]['runs'] == sorted([first, second])
    assert queue.jobs() == {'jobs': [cancelled, finished]}


STEP_CHECK = QUEUE_DRIVER + r"""
  const run = await start();
  await observe({lease:'queued', run});
  await click('job-refresh');
  await requireState(run, 'started');
  check(!field('job-cancel').disabled, 'running job is cancellable');
  const win = doc.defaultView, send = win.fetch, attempts = [];
  if (loseCancel) {
    language('en');
    await wait('active step', () => field('progress-text').textContent.includes('Operator 1 · table.group'));
    win.fetch = async (url, init) => {
      const body = JSON.parse(init?.body || '{}');
      if (['analysis.cancel', 'analysis.status'].includes(body.command)) {
        attempts.push([body.command, body.args.run]);
      }
      const reply = await send.call(win, url, init);
      if (body.command === 'analysis.cancel') {
        await reply.arrayBuffer();
        throw new win.TypeError('connection closed');
      }
      return reply;
    };
  }
  await click('job-cancel');
  if (loseCancel) {
    check(field('job-status').textContent.includes('Cancellation unconfirmed') && jobs.value === run &&
      field('job-cancel').disabled && field('progress-text').textContent.includes('table.group') &&
      field('progress-text').textContent.includes('Connection lost'), 'retain verified progress');
  }
  await requireState(run, 'cancel_requested');
  if (loseCancel) {
    win.fetch = send;
    check(JSON.stringify(attempts) === JSON.stringify([['analysis.cancel', run], ['analysis.status', run]]),
      'only poll the original run');
  }
  check(field('job-cancel').disabled, 'only one cancellation request');
  await observe({lease:'stopping', run});
  await click('job-refresh');
  await requireState(run, 'cancelled');
  input('csv', '部门,金额\n销售,错\n');
  await click('build');
  capsule = field('capsule').value;
  const bad = await start();
  await observe({lease:'bad input', bad});
  await click('job-refresh');
  await requireState(bad, 'failed');
  check(field('result').hidden && field('job-cancel').disabled, 'finished failure');
  await openRun(bad);
  check(field('result').hidden && field('status').textContent.includes('CSV line 2') &&
    !field('download-chart').hasAttribute('href'), 'failed step lookup');
  await observe({failed:bad});
"""


@pytest.mark.parametrize('live_studio', ['const loseCancel = false;' + STEP_CHECK, 'const loseCancel = true;' + STEP_CHECK],
                         indirect=True, ids=['step-cancel', 'step-cancel-lost-reply'])
def test_queue_cancel_between_steps_then_inspect_failed_job(live_studio, tmp_path, monkeypatch):
    observations, resume, accounts, _ = live_studio
    ready = observations.get(timeout=35)
    assert ready.get('lease') == 'ready', ready
    queue = _alice(accounts)
    started, release = threading.Event(), threading.Event()
    original = interpreter._run
    completed = []

    def after_step(*args):
        outputs = original(*args)
        completed.append(outputs)
        started.set()
        assert release.wait(30)
        return outputs

    monkeypatch.setattr(interpreter, '_run', after_step)
    try:
        with _hold_queue(tmp_path):
            resume.set()
            submitted = observations.get(timeout=30)
            assert submitted.get('lease') == 'queued', submitted
            run = submitted['run']
            assert queue.status(run)['state'] == 'queued'
        assert started.wait(15)
        resume.set()
        assert observations.get(timeout=25) == {'lease': 'stopping', 'run': run}
        assert queue.status(run)['state'] == 'cancel_requested'
    finally:
        release.set()
    _wait_for(queue, run, 'cancelled')
    path = queue.workspace.capsules / ready['capsule'] / 'runs' / (run + '.json')
    record = json.loads(path.read_bytes())['record']
    assert record['error']['code'] == 'cancelled' and 'result' not in record
    step, = record['steps']
    assert step['status'] == 'succeeded' and completed == [step['outputs']]
    resume.set()
    failure = observations.get(timeout=30)
    assert failure.get('lease') == 'bad input', failure
    bad = failure['bad']
    _wait_for(queue, bad, 'failed')
    resume.set()
    assert observations.get(timeout=30) == {'failed': bad}
    assert [row['state'] for row in queue.jobs()['jobs']] == ['cancelled', 'failed']


RECOVERY_CHECK = QUEUE_DRIVER + r"""
  const win = doc.defaultView, send = win.fetch;
  const submissions = [], cancellations = [];
  language('en');
  let truncateHistory = false;
  // Let every write reach the real gateway. Lose its response before Studio can read it.
  win.fetch = async (url, options) => {
    const body = JSON.parse(options?.body || '{}');
    const reply = await send.call(win, url, options);
    if (body.command === 'analysis.submit') {
      submissions.push(body.args);
      if (submissions.length === 1) {
        await reply.arrayBuffer();
        throw new TypeError('connection closed');
      }
      if (submissions.length === 2) return new win.Response((await reply.text()).slice(0, 6));
    }
    if (body.command === 'analysis.cancel') {
      cancellations.push(body.args);
      await reply.arrayBuffer();
      throw new TypeError('connection closed');
    }
    if (body.command === 'analysis.jobs' && truncateHistory) return new win.Response((await reply.text()).slice(0, 6));
    return reply;
  };
  await click('queue');
  check(!field('recovery').hidden && field('pending').textContent.includes('Queue request unconfirmed') &&
    field('quick').disabled && field('run').disabled && field('queue').disabled, 'unknown admission');
  const id = field('request-id').textContent;
  check(id && submissions.length === 1 && submissions[0].request_id === id, 'preserve request ID');
  input('capsule', capsule + '2');
  check(field('retry').disabled && field('queue').disabled, 'reject changed capsule');
  input('capsule', capsule);
  await openPanel();
  await wait('submitted run', () => options('jobs').length === 1);
  const [first] = options('jobs');
  check(!jobs.value && field('request-id').textContent === id && !field('run-id').value, 'read only history');
  await click('retry');
  check(!field('recovery').hidden && field('request-id').textContent === id &&
    !field('retry').disabled && submissions.length === 2, 'truncated admission reply');
  await observe({lease:'retried', first, id});
  await click('retry');
  await requireState(first, 'succeeded');
  check(field('recovery').hidden && !field('request-id').textContent && !field('run-id').value &&
    field('result').hidden && submissions.length === 3, 'same run after completion');
  await openRun(first);
  check((await result()).run === first, 'recovered output');
  await observe({lease:'completed', first});
  const second = await start();
  check(second !== first && submissions.length === 4 && submissions[3].request_id !== id, 'explicit new job');
  await click('job-cancel');
  check(field('job-status').textContent.includes('Cancellation unconfirmed') &&
    !options('jobs').length && field('job-cancel').disabled && field('recovery').hidden, 'unknown cancellation');
  await click('job-refresh');
  choose(second);
  await requireState(second, 'cancelled');
  truncateHistory = true;
  await click('job-refresh');
  check(!options('jobs').length && field('job-open').disabled && field('job-cancel').disabled &&
    field('job-status').textContent.includes('Cannot verify'), 'invalid history clears stale selection');
  truncateHistory = false;
  await click('job-refresh');
  check(!jobs.value && options('jobs').length === 2 && field('result').hidden, 'manual refresh');
  win.fetch = send;
  await observe({submissions, cancellations, first, second});
"""


@pytest.mark.parametrize('live_studio', [RECOVERY_CHECK], indirect=True, ids=['queue-retry'])
def test_studio_queue_retry_and_uncertain_cancellation(live_studio, tmp_path, record_property):
    observations, resume, accounts, _ = live_studio
    ready = observations.get(timeout=35)
    assert ready.get('lease') == 'ready', ready
    queue = _alice(accounts)
    with _hold_queue(tmp_path):
        resume.set()
        seen = observations.get(timeout=30)
        assert seen.get('lease') == 'retried', seen
        first = seen['first']
        pending = {'capsule_id': ready['capsule'], 'run_id': first, 'state': 'queued'}
        assert queue.jobs() == {'jobs': [pending]}
    success = _wait_for(queue, first, 'succeeded')
    assert success == {**pending, 'state': 'succeeded'}
    resume.set()
    assert observations.get(timeout=30) == {'lease': 'completed', 'first': first}
    with _hold_queue(tmp_path):
        resume.set()
        result = observations.get(timeout=30)
        assert result.get('first') == first, result
        second = result['second']
        assert result['submissions'][:3] == [{'capsule': ready['capsule'], 'request_id': seen['id']}] * 3
        assert result['cancellations'] == [{'run': second}]
        assert queue.jobs() == {'jobs': [success, {**pending, 'run_id': second, 'state': 'cancelled'}]}
    record_property('submit_count', len(result['submissions']))
    record_property('unique_job_count', len(queue.jobs()['jobs']))


CHECKPOINT_CHECK = QUEUE_DRIVER + r"""
  language('en');
  const source = await start();
  await requireState(source, 'failed');
  await openRun(source);
  check(!field('checkpoint').hidden && !field('resume').disabled && field('result').hidden &&
    field('resume-note').textContent.includes(source), 'verified checkpoint, no partial result');
  await click('resume');
  const resumed = jobs.value;
  check(resumed && resumed !== source && field('checkpoint').hidden, 'new queued run');
  const progress = field('progress'), text = field('progress-text');
  await wait('automatic checkpoint progress', () => !field('watch').hidden &&
    text.textContent.includes('Operator 2 · chart.bar'));
  check(progress.value === 1 && progress.max === 3 && text.textContent.includes('Reused 1') &&
    text.textContent.includes(resumed) && progress.getClientRects().length && field('result').hidden,
    'live progress matches selected run');
  await observe({lease:'resuming', source, resumed, caption:text.textContent});
  await requireState(resumed, 'succeeded');
  check(field('watch').hidden && !text.textContent, 'terminal receipt');
  await openRun(resumed);
  const view = await result();
  check(view.run === resumed && view.capsule === capsule, 'verified result');
  await click('load-steps');
  await wait('inspect reuse', () => !field('step-detail').hidden);
  check(field('step-resume').textContent.includes(source) && field('step').options[0].text.includes('Reused') &&
    !field('step').options[1].text.includes('Reused'), 'only first step reused');
  await openRun(source);
  check(!field('checkpoint').hidden && !field('step-resume').textContent, 'source intact');
  await click('run');
  const full = await result();
  check(full.run !== resumed && full.run !== source && full.capsule === capsule && full.chart === view.chart &&
    full.report === view.report && !field('step-resume').textContent, 'full rerun');
  await observe({source, resumed, full:full.run, rows:view.rows});
"""


@pytest.mark.parametrize('live_studio', [CHECKPOINT_CHECK], indirect=True, ids=['resume-or-rerun'])
def test_studio_step_progress_resume_and_full_rerun(live_studio, tmp_path, monkeypatch, record_property):
    observations, resume, accounts, _ = live_studio
    ready = observations.get(timeout=35)
    assert ready.get('lease') == 'ready', ready
    runs = _alice(accounts).workspace.capsules / ready['capsule'] / 'runs'
    release = threading.Event()
    original = interpreter._run
    attempted = []

    def interrupt_second(*args):
        attempted.append(args[1][0]['operator_id'])
        if len(attempted) == 2:
            raise ValueError('second step interrupted for this test')
        if len(attempted) == 3:
            assert release.wait(30)
        return original(*args)

    monkeypatch.setattr(interpreter, '_run', interrupt_second)
    try:
        resume.set()
        live = observations.get(timeout=35)
        assert live.get('lease') == 'resuming', live
        assert attempted == ['table.group', 'chart.bar', 'chart.bar']
        source = runs / (live['source'] + '.json')
        first = source.read_bytes()
        assert json.loads(first)['record']['checkpoint_count'] == 1
        assert not (runs / (live['resumed'] + '.json')).exists()
    finally:
        release.set()
        resume.set()
    seen = observations.get(timeout=35)
    assert seen.get('source') == live['source'] and seen.get('resumed') == live['resumed'], seen
    assert seen['rows'] == [['市场,华南', '1', '-2', '-2'], ['研发', '2', '12', '6']]
    assert source.read_bytes() == first
    resumed, full = [json.loads((runs / (seen[key] + '.json')).read_bytes())['record'] for key in ('resumed', 'full')]
    assert resumed['resume_from'] == live['source'] and resumed['reused_steps'] == 1
    assert 'resume_from' not in full and 'reused_steps' not in full and full['steps'] == resumed['steps']
    assert len(attempted) == 7 and attempted[-3:] == [step['operator']['operator_id'] for step in full['steps']]
    record_property('checkpoint_progress', json.dumps(dict(live=live, terminal=seen, attempted=attempted)))

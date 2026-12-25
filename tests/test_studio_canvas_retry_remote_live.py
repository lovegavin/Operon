"""Resume a pending HTTPS handoff on the canvas; see docs/protocol/capsule-run.md."""

import hashlib
import json
import threading

import pytest

from operon import root_remote
from operon.accounts import Accounts
from operon.analysis import Workspace
from operon.analysis_delegation import Outbox, compute_usage
from operon.capsules import interpreter
from test_analysis_delegation import build
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_delegate_live import receiver


def _pending(request):
    root = request.getfixturevalue('tmp_path')
    peer = request.getfixturevalue('receiver')
    adapter = root_remote.RemoteAdapter(root, root / 'data', actor='alice')
    adapter.login('lab', 'Worker-Test-12345', username='worker')
    access = adapter.check('lab', expected_root_id=peer.root_id, expected_account='worker')
    alice, = Accounts(root / 'data', root / 'secrets').list(only='alice')
    workspace = Workspace(root / 'data', alice)
    capsule = build(workspace)
    # Stop at the durable handoff point before a first byte reaches the compute endpoint.
    target = {key: access[key] for key in ('root_id', 'account', 'binding')}
    run = Outbox(workspace).prepare(capsule, target, request_id='interrupted-delegation')
    ids = dict(executor=peer.root_id, capsule=capsule, run=run)
    return f'/* canvas */\nconst {{executor, capsule, run}} = {json.dumps(ids)};\n' + RECOVER


RECOVER = r"""
  const frame = doc.defaultView.frameElement;
  frame.width = 1280;
  frame.height = 900;
  const c = id => frame.contentDocument?.getElementById('canvas-' + id);
  const rows = () => [...(c('job-list')?.querySelectorAll('[data-run]') || [])];
  const only = () => {
    const list = rows();
    return list.length === 1 && list[0].dataset.run === run ? list[0] : null;
  };
  const visible = el => el?.getClientRects().length && !el.matches(':disabled') && !el.closest('[inert]');
  const press = id => {
    check(visible(c(id)), 'enabled action ' + id);
    c(id).click();
  };
  const trace = [];
  let holdNextCollect = false, deliver;
  function watch(win) {
    const send = win.fetch.bind(win);
    win.fetch = async (url, opts) => {
      if (url !== '/api/execute') return send(url, opts);
      const {command, args} = JSON.parse(opts.body);
      if (!['analysis.review','analysis.delegate','analysis.submit','analysis.collect'].includes(command))
        return send(url, opts);
      const {target, expected_account, expected_root_id, run, capsule, request_id} = args;
      const row = {command, target, expected_account, expected_root_id, run, capsule, request_id};
      trace.push(row);
      const response = await send(url, opts);
      const payload = await response.clone().json();
      row.http = response.status;
      row.error = payload.error?.code;
      row.received = payload.result?.run_id;
      if (command === 'analysis.collect' && holdNextCollect) {
        holdNextCollect = false;
        await new Promise(resolve => { deliver = resolve; });
      }
      return response;
    };
  }
  const calls = name => trace.filter(item => item.command === 'analysis.' + name);
  const selected = () => only() && only().getAttribute('aria-pressed') === 'true' &&
    c('receipt')?.dataset.run === run && c('receipt').dataset.capsule === capsule;
  const pending = () => visible(only()) && only().dataset.state === 'unconfirmed';
  await wait('restored pending transfer', pending);
  const submission = () => Date.parse(only()?.querySelector('time')?.dateTime);
  const submitted = submission();
  check(submitted > 0, 'restored original submission time');
  watch(doc.defaultView);
  const first = only();
  first.click();
  await wait('collect from queue', () => selected() && visible(c('refresh')));
  check(!c('retry-remote') && !trace.length, 'no transfer or retry on selection');
  await observe({lease:'pending', run, capsule, submitted});

  press('refresh');
  await wait('transport failure', () => calls('collect')[0]?.error && visible(c('refresh')));
  check(calls('collect')[0].error === 'remote_unreachable' && !c('retry-remote') &&
    selected() && first === only(), 'an offline root is not evidence of a missing record');
  press('refresh');
  await wait('remote answer', () => calls('collect')[1]?.error && visible(c('refresh')));
  await observe({lease:'status', trace});
  check(calls('collect')[1].error === 'not_found' && visible(c('retry-remote')) &&
    !calls('delegate').length && selected() && first === only(), 'explicit retry only after not_found');

  async function review() {
    press('retry-remote');
    await wait('review before retry', () => c('review-dialog').open &&
      c('review-dialog').dataset.view === 'preview' && visible(c('confirm-submit')));
    const target = c('target');
    check(target.disabled && target.value === 'lab' && target.options.length === 1 &&
      target.getClientRects().length, 'destination is locked to the original root');
    check([executor, capsule, run, 'worker', 'https://'].every(v => c('review-dialog').innerText.includes(v)),
      'same peer, account, capsule and run disclosed');
    check(first === only() && !calls('delegate').length && !calls('submit').length, 'no send on preview');
  }
  await review();
  press('close-review');
  await wait('return to pending run', () => !c('review-dialog').open && selected() && visible(c('retry-remote')));
  await review();
  await observe({lease:'ready', trace});
  press('confirm-submit');
  const active = () => selected() && c('receipt').dataset.state === 'started' &&
    c('progress')?.value === 1 && c('receipt').querySelector('.canvas-run-head').innerText.includes('chart.bar');
  await wait('live remote chart', active);
  check(only() === first && !c('retry-remote') && !c('outputs') && !c('review-dialog').open,
    'retry updated the original row');
  await observe({lease:'running', trace});

  doc.defaultView.location.reload();
  await wait('reload with previous checkpoint', () => frame.contentDocument !== doc && pending());
  check(submission() === submitted, 'same time after confirmed retry and reload');
  watch(frame.contentWindow);
  only().click();
  await wait('restored detail', () => selected() && visible(c('refresh')));
  const head = c('receipt').querySelector('.canvas-run-head').innerText;
  check(c('progress').value === 1 && c('progress').max === 3 && /上次已知|Last known/.test(head) &&
    !head.includes('chart.bar') && !only().innerText.includes('chart.bar') && !c('retry-remote'),
    'saved progress is not a live operator');
  await observe({lease:'cached', trace, head});
  press('refresh');
  await wait('live again after refresh', active);
  await observe({lease:'live', trace});
  const sample = () => ({
    row:only().innerText, detail:c('receipt').querySelector('.canvas-run-head').innerText,
    completed:c('progress').value, total:c('progress').max, selected:selected()
  });
  await wait('automatic poll interrupted', () => calls('collect').at(-1)?.error === 'remote_unreachable' &&
    visible(c('refresh')));
  const offline = sample(), changes = [];
  const observer = new frame.contentWindow.MutationObserver(() => changes.push(sample()));
  observer.observe(c('queue'), {childList:true, subtree:true, characterData:true});
  holdNextCollect = true;
  await wait('delay the successful automatic poll', () => deliver && c('refresh').disabled);
  const delayed = sample();
  observer.disconnect();
  deliver();
  await wait('verified live progress after interruption', () => active() && visible(c('refresh')));
  await observe({lease:'reverified', trace, offline, changes, delayed, verified:sample()});
  await wait('collected', () => selected() && c('receipt').dataset.state === 'succeeded' &&
    visible(c('rerun')) && c('outputs')?.textContent);
  check(!c('retry-remote') && c('progress').value === 3 &&
    !c('receipt').querySelector('.canvas-run-head').innerText.includes('chart.bar'),
    'terminal receipt without stale operator');
  await observe({run, capsule, trace, submitted:submission(), content:c('outputs').textContent});
"""


@pytest.mark.parametrize('live_studio', [_pending], indirect=True, ids=['pending-https'])
def test_canvas_only_retries_missing_remote_run_after_confirmation(
        live_studio, receiver, tmp_path, monkeypatch, record_property):
    observations, resume, _, _ = live_studio
    first = observations.get(timeout=45)
    assert first.get('lease') == 'pending', first
    run, capsule = first['run'], first['capsule']
    local, = (tmp_path / 'data/analysis').glob(f'*/capsules/{capsule}')
    outgoing = local.parents[1] / 'outgoing'
    planned = (local / 'plan.json').read_bytes()
    request = (outgoing / (run + '.json')).read_bytes()
    incoming = receiver.accounts.data_root / 'incoming'
    assert not {'status', 'submit', 'fetch'}.intersection(receiver.calls) and not incoming.exists()
    post, execute = root_remote._https_post, interpreter._run
    release, actions, errors = threading.Event(), [], []
    interrupt_poll = threading.Event()

    def trace_run(address, path, data, *args):
        if path != '/api/compute/run':
            return post(address, path, data, *args)
        body = json.loads(data)
        assert body['request']['run_id'] == run and body['request']['capsule_id'] == capsule
        actions.append(body['method'])
        if actions == ['status'] or (body['method'] == 'status' and interrupt_poll.is_set()):
            interrupt_poll.clear()
            raise root_remote.RemoteError('remote_unreachable', 'Connection interrupted')
        try:
            return post(address, path, data, *args)
        except root_remote.RemoteError as exc:
            errors.append((body['method'], exc.code))
            raise

    def pause_chart(env, operator, inputs, params):
        if operator[0]['operator_id'] == 'chart.bar':
            assert release.wait(45)
        return execute(env, operator, inputs, params)

    def step(expected):
        resume.set()
        data = observations.get(timeout=35)
        assert data.get('lease') == expected, data
        return data

    monkeypatch.setattr(root_remote, '_https_post', trace_run)
    monkeypatch.setattr(interpreter, '_run', pause_chart)
    try:
        trace = step('status')['trace']
        assert [row['error'] for row in trace] == ['remote_unreachable', 'not_found'], trace
        assert errors == [('status', 'not_found')] and receiver.calls.count('status') == 1
        reviewed = step('ready')['trace']
        assert [r['command'] for r in reviewed] == ['analysis.collect'] * 2 + ['analysis.review'] * 2
        assert actions == ['status', 'status'] and not incoming.exists()
        running = step('running')['trace']
        assert actions[:4] == ['status'] * 3 + ['submit'] and errors == [('status', 'not_found')] * 2
        assert receiver.calls.count('submit') == 1 and 'fetch' not in receiver.calls
        cached = step('cached')
        assert cached['trace'] == running
        progress = json.loads((outgoing / (run + '.progress')).read_bytes())['progress']
        assert progress == dict(completed=1, total=3, current=2, reused=0, operator=dict(
            library_id='tables', library_version='1.0.2', operator_id='chart.bar'))
        reconnected = step('live')['trace']
        assert len(reconnected) == len(running) + 1 and reconnected[-1]['command'] == 'analysis.collect'
        interrupt_poll.set()
        recovered = step('reverified')
        polls = recovered.pop('trace')[len(reconnected):]
        assert [p['command'] for p in polls] == ['analysis.collect'] * 2
        assert polls[0]['error'] == 'remote_unreachable' and polls[1]['received'] == run
        record_property('canvas_https_reconnect', json.dumps(dict(run=run, polls=polls, **recovered)))
        for view in [recovered['offline'], recovered['delayed'], *recovered['changes']]:
            assert view['selected'] and (view['completed'], view['total']) == (1, 3)
            assert 'chart.bar' not in view['row'] and 'chart.bar' not in view['detail'], view
            assert '上次已知' in view['detail'] or 'Last known' in view['detail'], view
        verified = recovered['verified']
        assert 'chart.bar' in verified['row'] and 'chart.bar' in verified['detail'], verified
    finally:
        release.set()
        resume.set()
    done = observations.get(timeout=35)
    assert done.get('run') == run and done['capsule'] == capsule, done
    stamp = local.parents[1] / 'queue' / (run + '.submitted')
    assert first['submitted'] == done['submitted'] == json.loads(stamp.read_bytes())['submitted'] // 1_000_000
    assert actions.count('submit') == receiver.calls.count('submit') == receiver.calls.count('fetch') == 1
    delegated, = [item for item in done['trace'] if item['command'] == 'analysis.delegate']
    assert delegated['run'] == delegated['received'] == run and 'request_id' not in delegated
    for item in done['trace']:
        assert (item['target'], item['expected_account'], item['expected_root_id']) == ('lab', 'worker', receiver.root_id)
        if item['command'] == 'analysis.collect':
            assert item['run'] == run
        else:
            assert item['capsule'] == capsule
    remote, = incoming.glob(f'*/capsules/{capsule}')
    assert (local / 'plan.json').read_bytes() == (remote / 'plan.json').read_bytes() == planned
    assert [path.stem for path in outgoing.glob('*.json')] == [run]
    assert (outgoing / (run + '.json')).read_bytes() == request
    record, = (local / 'runs').glob('*.json')
    other, = (remote / 'runs').glob('*.json')
    assert record.stem == other.stem == run and record.read_bytes() == other.read_bytes()
    result = json.loads(record.read_bytes())['record']
    assert result['status'] == 'succeeded' and json.loads(done['content']) == result['result']
    usage = compute_usage(receiver.accounts, receiver.root_id, 'worker')['usage']
    assert usage['accepted_runs'] == 1 and usage['recorded_steps'] == 3
    record_property('canvas_https_retry', json.dumps(dict(
        run=run, capsule=capsule, submitted_ms=done['submitted'], trace=done['trace'], destination=receiver.root_id,
        methods=receiver.calls,
        remote_errors=errors, usage=usage, last_known=progress, restored_heading=cached['head'],
        plan_sha256=hashlib.sha256(planned).hexdigest(), record_sha256=hashlib.sha256(record.read_bytes()).hexdigest())))

"""Two HTTPS loopback roots, one canvas; see docs/protocol/capsule-run.md."""

import hashlib
import json
from pathlib import Path
import threading

import pytest

from operonsi.capsules import interpreter
from operonsi.root_remote import RemoteAdapter
from operonsi.root_state import root_fingerprint
from test_studio_analysis_live import live_studio, studio_chrome
from test_iris_table_capsule import TABLE_RELEASE
from test_studio_delegate_live import provision_receiver, receiver


DATA = Path(__file__).with_name('fixtures') / 'observations'
IRIS = json.loads((DATA / 'expected.json').read_bytes())['iris']


def _iris_csv():
    raw = (DATA / IRIS['file']).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == IRIS['sha256']
    return ','.join(IRIS['fields']) + '\n' + raw.decode('ascii')


def _canvas(request):
    peer = provision_receiver(request)
    setup = dict(executor=peer.root_id, service=peer.address, csv=_iris_csv())
    return f'/* canvas */\nconst {{executor, service, csv}} = {json.dumps(setup)};\n' + DRIVER


DRIVER = r"""
  const q = selector => doc.querySelector(selector), win = doc.defaultView;
  const c = id => q('#canvas-' + id), page = q('#page-canvas');
  const dialog = c('review-dialog'), card = c('receipt');
  const canUse = el => el?.getClientRects().length && !el.matches(':disabled') && !el.closest('[inert]');
  function press(el) {
    check(canUse(el), 'visible, enabled button: ' + el?.id);
    el.click();
  }
  function edit(el, value) {
    check(canUse(el), 'visible field');
    el.value = value;
    check(el.value === value, 'available value');
    el.dispatchEvent(new win.Event(el.matches('select') ? 'change' : 'input', {bubbles:true}));
  }
  const operator = name => c('palette').querySelector('[data-operator="' + name + '"]');
  const fieldOf = selector => c('inspector').querySelector(selector);
  const originalFetch = win.fetch.bind(win), trace = [];
  win.fetch = (url, options) => {
    if (url === '/api/execute') {
      const {command, args} = JSON.parse(options.body);
      if (command.startsWith('analysis.')) {
        const {target, expected_root_id, expected_account, capsule, run} = args;
        trace.push({command, target, expected_root_id, expected_account, capsule, run});
      }
    }
    return originalFetch(url, options);
  };
  const calls = name => trace.filter(row => row.command === 'analysis.' + name);
  const preview = () => dialog.open && dialog.dataset.view === 'preview' && canUse(c('target'));
  const targets = () => Array.from(c('target').options, o => o.value);
  await wait('first canvas', () => canUse(operator('table.group')));
  doc.getElementById('canvas-details').click();
  edit(c('graph-id'), 'iris_remote');
  doc.getElementById('canvas-details').click();
  press(operator('table.group'));
  await bindFixture('csv', csv);
  check(!fieldOf('[data-connection="csv"]') && fileField('csv'), 'file bound to reader');
  edit(fieldOf('[data-param="group"]'), 'species');
  edit(fieldOf('[data-param="value"]'), 'sepal_length');
  check(!fieldOf('[data-final="groups"]'), 'groups are not a file');
  press(operator('report.summary'));
  edit(fieldOf('[data-connection="groups"]'), 'n1.form');
  edit(fieldOf('[data-final="report"]'), 'report');
  press(c('save'));
  await wait('revision saved', () => canUse(c('check')));
  const revision = c('revision').textContent.trim();
  press(c('check'));
  await wait('checked', () => dialog.open && canUse(c('confirm-build')));
  press(c('confirm-build'));
  await wait('initial preview', preview);
  const capsule = calls('preview')[0].capsule;
  check(targets().join() === 'local' && !calls('review').length, 'no remote before sign-in');
  press(c('close-review'));

  await workspacePage('remotes');
  const loginButton = () => q('[data-remote-login=lab]');
  await wait('personal address', () => canUse(loginButton()));
  check(q('#whoami').textContent === 'alice' && canUse(q('#remote-add')) &&
    canUse(q('[data-remote-remove=lab]')), 'ordinary account manages its address');
  press(loginButton());
  for (const [type, value] of [['text','worker'], ['password','Worker-Test-12345']]) {
    await wait('identity ' + type, () => q('#credential-dialog').open && q('#credential-input').type === type);
    check([executor, new URL(service).host].every(value => q('#credential-title').textContent.includes(value)) &&
      q('[data-remote-remove=lab]') && !q('[data-remote-check=lab]'), 'verified own destination before sign-in');
    q('#credential-input').value = value;
    q('#credential-form').requestSubmit();
  }
  await wait('remote signed in', () => canUse(q('[data-remote-check=lab]')));
  await workspacePage('canvas');
  await wait('same draft', () => canUse(operator('table.group')) && canUse(c('submit')));
  async function review() {
    press(c('submit'));
    await wait('review capsule', preview);
    check(targets().join() === 'local,lab' && c('target').value === 'local', 'explicit root choice');
    edit(c('target'), 'lab');
    check(c('confirm-submit').disabled, 'no submission while verifying');
    await wait('authorized', () => canUse(c('confirm-submit')));
    check([capsule, revision, executor, 'worker', 'https://'].every(t => dialog.innerText.includes(t)),
      'verified capsule and destination');
    check(!calls('delegate').length && !card.dataset.run, 'no submission on review');
  }
  await review();
  press(c('close-review'));
  await observe({lease:'declined', capsule, revision});
  await review();
  await observe({lease:'ready', capsule, revision});
  press(c('confirm-submit'));
  const progress = () => c('progress');
  await wait('remote checkpoint', () => card.dataset.state === 'started' && progress()?.value === 1 &&
    card.innerText.includes('report.summary'));
  const run = card.dataset.run;
  check(progress().max === 2 && !c('outputs') && card.dataset.capsule === capsule &&
    card.innerText.includes('lab') && card.innerText.includes('worker'), 'remote progress, no partial result');
  const submitted = () => Date.parse(c('job-list').querySelector('[data-run="' + run + '"] time')?.dateTime);
  await wait('initiator submission time', () => submitted() > 0);
  await observe({lease:'running', run, submitted:submitted()});
  await wait('automatic collection', () => card.dataset.state === 'succeeded' && canUse(c('outputs')));
  check(card.dataset.run === run && card.dataset.capsule === capsule && progress().value === progress().max &&
    progress().max === 2 && canUse(c('rerun')) && !c('request-assets'),
    'completed same run without a missing asset request');
  const steps = [...c('steps').querySelectorAll('[data-step]')].map(item => {
    press(item.querySelector('summary'));
    check(canUse(item.querySelector('pre')), 'visible step output');
    return {id:item.dataset.step, outputs:JSON.parse(item.querySelector('pre').textContent)};
  });
  check(!page.hidden && !dialog.open && doc.location.origin === location.origin &&
    q('#whoami').textContent === 'alice', 'remain in local account');
  await observe({lease:'completed', run, submitted:submitted(), result:c('outputs').textContent, steps, trace});

  press(c('rerun'));
  await wait('verified replay on the same root', () => preview() && c('target').value === 'lab' &&
    canUse(c('confirm-submit')) && dialog.innerText.includes(capsule));
  press(c('confirm-submit'));
  await wait('replay completed', () => card.dataset.state === 'succeeded' && card.dataset.run !== run &&
    card.dataset.capsule === capsule && canUse(c('outputs')));
  const replay = card.dataset.run, frame = win.frameElement;
  const rows = () => Array.from(frame.contentDocument.querySelectorAll('#canvas-job-list [data-run]'), el => ({
    run:el.dataset.run, submitted:Date.parse(el.querySelector('.job-time')?.dateTime), state:el.dataset.state
  }));
  await wait('both remote times', () => rows().length === 2 && rows().every(row => row.submitted > 0));
  const before = rows();
  win.location.reload();
  await wait('restored remote jobs', () => frame.contentDocument !== doc && rows().length === 2);
  await observe({replay, before, restored:rows()});
"""


@pytest.mark.parametrize('live_studio', [_canvas], indirect=True, ids=['iris-https'])
def test_canvas_verifies_then_delegates_and_collects_iris(
        live_studio, receiver, tmp_path, monkeypatch, record_property):
    observed, resume, _, _ = live_studio
    incoming = receiver.accounts.data_root / 'incoming'
    declined = observed.get(timeout=45)
    assert declined.get('lease') == 'declined', declined
    capsule = declined['capsule']
    assert not RemoteAdapter(tmp_path, tmp_path / 'data', actor='owner').list()
    alice = RemoteAdapter(tmp_path, tmp_path / 'data', actor='alice').get('lab')
    assert alice['root_id'] == receiver.root_id and alice['target'] == receiver.address
    assert alice['account'] == 'worker'
    local, = (tmp_path / 'data/analysis').glob(f'*/capsules/{capsule}')
    frozen = (local / 'plan.json').read_bytes()
    plan = json.loads(frozen)
    assert plan['manifest']['graph.json'] == declined['revision']
    assert [content for name, content in plan['files'].items() if name.startswith('inputs/')] == [_iris_csv()]
    assert 'submit' not in receiver.calls and not incoming.exists()
    resume.set()
    ready = observed.get(timeout=35)
    assert ready == dict(declined, lease='ready'), ready
    assert receiver.calls.count('compute.access') >= 2
    assert 'submit' not in receiver.calls and not incoming.exists()
    assert not list((local / 'runs').glob('*.json'))

    # Only delay the real second operator so the first checkpoint is observable.
    execute, release, attempted = interpreter._run, threading.Event(), []

    def pause_report(env, operator, inputs, params):
        attempted.append(operator[0]['operator_id'])
        if attempted[-1] == 'report.summary':
            assert release.wait(30)
        return execute(env, operator, inputs, params)

    monkeypatch.setattr(interpreter, '_run', pause_report)
    try:
        resume.set()
        live = observed.get(timeout=35)
        assert live.get('lease') == 'running', live
        run = live['run']
        assert attempted == ['table.group', 'report.summary']
        remote, = incoming.glob(f'*/capsules/{capsule}')
        assert (remote / 'plan.json').read_bytes() == frozen
        path = local.parents[1] / 'outgoing' / (run + '.progress')
        progress = json.loads(path.read_bytes())['progress']
        assert progress == dict(completed=1, total=2, current=2, reused=0, operator=dict(
            library_id='tables', library_version=TABLE_RELEASE, operator_id='report.summary'))
        assert receiver.calls.count('submit') == 1 and 'status' in receiver.calls and 'fetch' not in receiver.calls
        assert not list((local / 'runs').glob('*.json'))
    finally:
        release.set()
        resume.set()

    done = observed.get(timeout=35)
    assert done.get('run') == run, done
    stamp = local.parents[1] / 'queue' / (run + '.submitted')
    assert live['submitted'] == done['submitted'] == json.loads(stamp.read_bytes())['submitted'] // 1_000_000
    assert receiver.calls.count('submit') == receiver.calls.count('fetch') == 1
    receipt = (local / 'runs' / (run + '.json')).read_bytes()
    assert (remote / 'runs' / (run + '.json')).read_bytes() == receipt
    assert (local / 'plan.json').read_bytes() == (remote / 'plan.json').read_bytes() == frozen
    record = json.loads(receipt)['record']
    assert record['status'] == 'succeeded' and record['run_id'] == run and record['capsule_id'] == capsule
    assert record['revision'] == ready['revision']
    assert hashlib.sha256(done['result'].encode()).hexdigest() == record['result_sha256']
    assert json.loads(done['result']) == record['result']
    assert done['steps'] == [dict(id=s['id'], outputs=s['outputs']) for s in record['steps']]
    assert record['result'].keys() == {'report'}
    groups = record['steps'][0]['outputs']['groups']
    assert [row['group'] for row in groups] == IRIS['groups']
    assert [row['count'] for row in groups] == IRIS['counts']
    assert [row['sum'] for row in groups] == [float(v) for v in IRIS['sums']['sepal_length']]
    for row in groups:
        assert row['mean'] == pytest.approx(row['sum'] / row['count'])
        assert row['group'] in record['result']['report']
    commands = [row['command'] for row in done['trace']]
    assert commands.count('analysis.delegate') == 1 and commands.count('analysis.review') == 2
    for verb in ('save', 'check', 'build-files', 'result', 'export'):
        assert commands.count('analysis.' + verb) == 1
    assert commands.count('analysis.collect') >= 2
    assert not {'analysis.run', 'analysis.submit', 'analysis.group', 'analysis.status'}.intersection(commands)
    for row in done['trace']:
        if row['command'] in ('analysis.review', 'analysis.delegate', 'analysis.collect'):
            assert (row['target'], row['expected_root_id'], row['expected_account']) == ('lab', receiver.root_id, 'worker')
            if row['command'] == 'analysis.collect':
                assert row['run'] == run
            else:
                assert row['capsule'] == capsule
    record_property('canvas_https_iris', json.dumps(dict(
        transport='https-loopback', source=root_fingerprint(tmp_path), destination=receiver.root_id,
        local_account='alice', visible_to_owner=False, account='worker', revision=ready['revision'],
        capsule=capsule, run=run, submitted_ms=live['submitted'],
        commands=commands,
        methods=receiver.calls, iris_source_sha256=IRIS['sha256'], groups=groups, progress=progress,
        input_sha256=hashlib.sha256(_iris_csv().encode()).hexdigest(),
        before_confirmation_sent=False, result_sha256=record['result_sha256'],
        record_sha256=hashlib.sha256(receipt).hexdigest(), plan_sha256=hashlib.sha256(frozen).hexdigest())))

    resume.set()
    again = observed.get(timeout=35)
    assert again.get('replay') and again['replay'] != run, again
    replay = again['replay']
    later = json.loads(stamp.with_name(replay + '.submitted').read_bytes())['submitted'] // 1_000_000
    assert later > done['submitted']
    assert again['before'] == again['restored'] == [
        dict(run=replay, submitted=later, state='succeeded'),
        dict(run=run, submitted=done['submitted'], state='succeeded')]
    assert receiver.calls.count('submit') == receiver.calls.count('fetch') == 2
    assert (local / 'runs' / (run + '.json')).read_bytes() == receipt
    assert json.loads((local / 'runs' / (replay + '.json')).read_bytes())['record'] == dict(record, run_id=replay)
    record_property('canvas_peer_submission_times', json.dumps(again))

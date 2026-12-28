"""Check explicit Studio delegation with a second root serving HTTPS on loopback."""

import hashlib
import json
import socket
import threading
from types import SimpleNamespace

import pytest

from operon import analysis, root_remote
from operon.accounts import Accounts
from operon.analysis_delegation import compute_usage
from operon.capsules import interpreter
from operon.root_maintenance import tls_rotate
from operon.root_remote import RemoteAdapter
from operon.root_state import root_fingerprint
from src.web.v0 import create_app
from runtime_assets import install as install_runtime
from test_iris_table_capsule import TABLE_RELEASE
from test_studio_analysis_live import _serve_studio, live_studio, studio_chrome


@pytest.fixture
def receiver(tmp_path, monkeypatch):
    root = tmp_path / "receiver"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("supervisor", "owner", password="Supervisor-Test-12345")
    accounts.create("worker", "agent", password="Worker-Test-12345")
    tls_rotate(root / "data")
    tls = root / "data/tls"
    monkeypatch.setenv("SSL_CERT_FILE", str(tls / "ca.pem"))
    root_id = RemoteAdapter(root, accounts.data_root).local_root_id()
    accounts.set_compute_grant("worker", root_id, granted=True, actor="supervisor")
    accounts.set_compute_limits("worker", root_id, actor="supervisor", binding=accounts.compute_binding("worker", root_id),
                                limits=dict(max_plan_bytes=131072, max_runs=1, max_running=1, step_budget=3))
    peer = SimpleNamespace(accounts=accounts, root_id=root_id, calls=[])
    app = create_app(root, accept_capsules=True)

    @app.middleware("http")
    async def observe(request, call_next):
        assert request.method == "POST" and request.url.scheme == "https" and not request.url.query
        data = await request.json()
        method = data["method"]
        peer.calls.append(method)
        if request.url.path == "/api/compute/access":
            assert method in ("root.info", "auth.login", "compute.access")
            assert "cap_" not in json.dumps(data)
        else:
            assert request.url.path == "/api/compute/run"
            assert ("plan" in data) == (method == "submit")
        return await call_next(request)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        with _serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"), ssl_keyfile=str(tls / "server.key")):
            owner = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner")
            owner.add("lab", "https", target=f"https://127.0.0.1:{sock.getsockname()[1]}/")
            assert owner.connect("lab")["root_id"] == root_id
            yield peer


def provision_receiver(request):
    peer = request.getfixturevalue("receiver")
    install_runtime(peer.accounts.data_root)
    return peer


def _delegate(request):
    peer = provision_receiver(request)
    retry = request.getfixturevalue("retry")
    automatic = request.getfixturevalue("automatic")
    return (f"const executor = {json.dumps(peer.root_id)}, retry = {json.dumps(retry)}, "
            f"automatic = {json.dumps(automatic)};\n" + DELEGATE)


DELEGATE = r"""
  const el = id => doc.getElementById(id);
  el('lang').value = 'en';
  el('lang').dispatchEvent(new Event('change', {bubbles:true}));
  const locationStatus = () => doc.querySelector('[data-remote-status=lab]')?.textContent || '';
  const probe = () => doc.querySelector('[data-remote-check=lab]');
  const identity = el('workspace-identity').textContent;
  doc.querySelector('a[href="#/remotes"]').click();
  const signIn = () => doc.querySelector('[data-remote-login=lab]');
  await wait('shared address', () => !el('page-remotes').hidden && signIn());
  check(el('remote-management').hidden && !probe(), 'ordinary local account');
  signIn().click();
  for (const [type, value] of [['text','worker'], ['password','Worker-Test-12345']]) {
    await wait(type, () => el('credential-dialog').open && el('credential-input').type === type);
    check(el('credential-title').textContent.includes(executor), 'verified root');
    el('credential-input').value = value;
    el('credential-form').requestSubmit();
  }
  await wait('sign in', () => probe() && locationStatus().includes('Free'));
  probe().click();
  await wait('access', () => !probe().disabled);
  check(locationStatus().includes('Compute access granted') && locationStatus().includes('0/1'), 'free quota');
  doc.querySelector('a[href="#/analysis"]').click();
  await wait('source', () => !el('page-analysis').hidden && options('target').includes('lab'));
  input('csv', 'group,value\nEast,2\nEast,8\n');
  await save(); await click('build');
  const capsule = field('capsule').value;
  check(capsule && !options('runs').length && field('delegate').hidden, 'no automatic run');
  const picker = el('run-capsule'), target = el('run-target'), start = el('run-capsule-start');
  let reviews = 0;
  const win = doc.defaultView, fetch = win.fetch;
  win.fetch = async (url, init) => {
    const reply = await fetch.call(win, url, init);
    if (url === '/api/execute' && JSON.parse(init.body).command === 'analysis.review') {
      const data = (await reply.clone().json()).result;
      check(data.capsule_id === capsule && !data.sent && data.steps === 3, 'check plan locally');
      if (++reviews === 2) check(!data.analysis_submission && data.quota.limits.step_budget === 1, 'step limit');
    }
    return reply;
  };
  const choices = () => Array.from(target.options, o => o.value).filter(Boolean);
  const select = (element, value) => {
    element.value = value;
    element.dispatchEvent(new Event('change', {bubbles:true}));
  };
  doc.querySelector('a[href="#/capsules"]').click();
  await wait('capsules', () => !el('page-capsules').hidden && picker.querySelector('option[value=' + capsule + ']'));
  check(choices().join() === 'local' && !target.value && start.disabled, 'no remote without a plan');
  select(picker, capsule);
  await wait('eligible', () => choices().includes('lab'));
  check(!target.value && start.disabled && target.options[2].textContent.includes('worker'), 'explicit choice');
  await observe({probe:'eligible', capsule, choices:choices()});
  el('refresh-runs').click();
  await wait('insufficient steps', () => reviews === 2 && start.disabled);
  win.fetch = fetch;
  check(choices().join() === 'local' && !target.value, 'ineligible after quota change');
  await observe({probe:'limited', choices:choices()});
  el('refresh-runs').click();
  await wait('eligible after refresh', () => choices().includes('lab'));
  select(target, 'lab');
  check(!start.disabled && start.textContent.includes('Review'), 'approval required');
  start.click();
  await wait('review here', () => !el('page-analysis').hidden && field('target').value === 'lab' &&
    field('transfer').open && !field('delegate').hidden);
  check(['Free', 'worker', '0/1', '0/3', capsule, executor, 'All raw inputs', 'asset plan with its sources',
         'Excludes results, asset files'].every(item => field('scope').textContent.includes(item)) &&
         field('delegate').getClientRects().length, 'review scope');
  select(el('lang'), 'zh');
  check(field('scope').textContent.includes('资产计划及其来源信息') &&
        field('scope').textContent.includes('不含运行结果、资产文件'), 'Chinese review scope');
  let accept = false, prompts = 0;
  doc.defaultView.confirm = msg => {
    const disclosure = accept ? ['asset plan with its sources', 'Asset files are excluded'] : ['资产计划及其来源信息', '不含资产文件'];
    check([capsule, 'worker', executor, 'https://', ...disclosure].every(item => msg.includes(item)), 'confirm destination');
    prompts++;
    return accept;
  };
  await click('delegate');
  check(prompts === 1 && !field('run-id').value, 'declined');
  select(el('lang'), 'en');
  await observe({probe:'declined', capsule});
  accept = true;
  await click('delegate');
  async function reopen() {
    await logout();
    await login('Alice');
    await wait('reload', () => options('capsules').includes(capsule) && options('target').includes('lab'));
    check(!field('run-id').value && !options('runs').length, 'no run collected automatically');
    input('capsule', capsule);
    field('target').value = 'lab';
    field('target').dispatchEvent(new Event('change', {bubbles:true}));
    await click('review');
  }
  if (retry) {
    check(!field('run-id').value && field('delegate').textContent.includes('Retry'), 'no receipt');
    await reopen();
    const recovered = field('run-id').value;
    check(recovered && !field('collect').hidden, 'saved run');
    await click('collect');
    check(field('status').textContent.includes('No record on the remote root') &&
      field('delegate').textContent.includes('Retry this pending run'), 'retry with saved run');
    await observe({probe:'missing', run:recovered});
    await click('delegate');
    check(field('run-id').value === recovered, 'retried original run');
  }
  const run = field('run-id').value;
  check(prompts === (retry ? 3 : 2) && run && !field('collect').hidden && field('delegate').hidden, 'receipt');
  if (automatic) {
    const text = field('progress-text'), bar = field('progress');
    async function progress(probe, id, count, marker) {
      await wait(probe, () => !field('watch').hidden && text.textContent.includes(marker));
      check(bar.hasAttribute('value') && bar.value === count && bar.max === 3 && bar.getClientRects().length &&
        text.getClientRects().length && text.textContent.includes(id) && field('run-id').value === id &&
        field('result').hidden, 'only completed steps count');
      await observe({probe, run:id, caption:text.textContent, value:bar.value, max:bar.max});
    }
    await progress('first', run, 0, 'Operator 1 · table.group');
    await progress('between', run, 1, 'Completed 1/3');
    await progress('submitted', run, 1, 'Operator 2 · chart.bar');
    await wait('failed run collected', () => field('remote-status').textContent.includes('Run record collected'));
    check(field('watch').hidden && field('collect').hidden && field('run-id').value === run, 'stopped polling');
    await click('lookup');
    check(!field('resume').disabled && field('result').hidden && field('resume-note').textContent.includes(run),
      'checkpoint offered after failure');
    await observe({probe:'failed', run});
    await click('resume');
    const scope = field('scope').textContent;
    check(scope.includes(run) && scope.includes('Reused steps 1') && scope.includes('Remaining steps 2') &&
      !field('delegate').disabled && prompts === 2, 'review before resuming');
    await click('delegate');
    const resumed = field('run-id').value;
    check(prompts === 3 && resumed && resumed !== run, 'explicit remote resume');
    await progress('complete', resumed, 3, 'Waiting for final receipt');
    await wait('resumed run collected', () => field('remote-status').textContent.includes('Collected'));
    check(field('watch').hidden && field('collect').hidden && options('runs').includes(resumed), 'final receipt');
    await click('lookup');
    const received = await result();
    await observe({received:received.run, rows:received.rows});
    return;
  }
  await observe({probe:'submitted', run});
  await reopen();
  check(field('run-id').value === run && !field('collect').hidden && field('delegate').hidden &&
        field('scope').textContent.includes('1/1'), 'pending run available at quota');
  for (let attempt = 0; attempt < 15 && !field('collect').hidden; attempt++) {
    await click('collect');
    if (!field('collect').hidden) await new Promise(resolve => setTimeout(resolve, 150));
  }
  check(field('remote-status').textContent.includes('Collected') && options('runs').join() === run, 'manual collection');
  await observe({probe:'collected'});
  await click('review');
  check(field('scope').textContent.includes('No compute grant') && field('delegate').hidden, 'revocation');
  await click('lookup');
  const view = await result();
  check(identity === el('workspace-identity').textContent && doc.location.origin === location.origin, 'local workspace');
  await observe({run:view.run, capsule:view.capsule, rows:view.rows, actor:el('whoami').textContent});
"""


@pytest.mark.parametrize("live_studio", [_delegate], indirect=True, ids=["free-https"])
@pytest.mark.parametrize(("retry", "automatic"), [(False, False), (True, False), (False, True)],
                         ids=["direct", "before-delivery", "poll-and-resume"])
def test_studio_review_delegate_collect_and_revoke(live_studio, receiver, tmp_path, record_property, retry, automatic, monkeypatch):
    observations, resume, _, _ = live_studio
    peer = receiver
    incoming = peer.accounts.data_root / "incoming"
    eligible = observations.get(timeout=45)
    assert eligible.get("probe") == "eligible" and eligible["choices"] == ["local", "lab"], eligible
    binding = peer.accounts.compute_binding("worker", peer.root_id)

    def steps(budget):
        assert "submit" not in peer.calls and not incoming.exists()
        peer.accounts.set_compute_limits("worker", peer.root_id, actor="supervisor", binding=binding,
                                         limits=dict(max_plan_bytes=131072, max_runs=1, max_running=1, step_budget=budget))
        resume.set()

    steps(1)
    limited = observations.get(timeout=35)
    assert limited == {"probe": "limited", "choices": ["local"]}, limited
    steps(3)
    review = observations.get(timeout=35)
    assert review.get("probe") == "declined", review
    capsule = review["capsule"]
    assert peer.calls.count("auth.login") == 1 and peer.calls.count("compute.access") == 5 and capsule == eligible["capsule"]
    assert "submit" not in peer.calls and not incoming.exists()
    dropped = []
    if retry:
        post = root_remote._https_post

        def interrupt(address, path, request, *args):
            body = json.loads(request)
            if body["method"] == "submit" and not dropped:
                dropped.append(body["request"]["run_id"])
                raise root_remote.RemoteError("remote_unreachable", "Delivery interrupted")
            return post(address, path, request, *args)

        monkeypatch.setattr(root_remote, "_https_post", interrupt)
    if automatic:
        original, create = interpreter._run, analysis._create
        attempted, samples = [], []
        running = incoming / binding / 'running'
        start, between, release, complete = (threading.Event() for _ in range(4))

        def pause_after_write(path, obj, **kwargs):
            result = create(path, obj, **kwargs)
            if path.parent == running and path.suffix == '.progress' and not obj['running']:
                record = obj['outcome']['record']
                if 'resume_from' not in record and len(record['steps']) == 1:
                    assert between.wait(30)
                if 'resume_from' in record and len(record['steps']) == 3:
                    assert complete.wait(30)
            return result

        def pause_step(*args):
            attempted.append(args[1][0]['operator_id'])
            if len(attempted) == 1:
                assert start.wait(30)
            if len(attempted) == 2:
                assert release.wait(30)
                raise ValueError('test interruption')
            return original(*args)

        def sample(probe, count, operator=None, reused=0):
            seen = observations.get(timeout=35)
            assert seen.get('probe') == probe, seen
            run = seen['run']
            checkpoint = json.loads((running / (run + '.progress')).read_bytes())
            record = checkpoint['outcome']['record']
            assert record['capsule_id'] == capsule and record['run_id'] == run and len(record['steps']) == count
            assert checkpoint['running'] is (operator is not None)
            path, = (tmp_path / 'data/analysis').glob(f'*/outgoing/{run}.progress')
            receipt = json.loads(path.read_bytes())
            assert receipt['state'] == 'started'
            assert receipt['progress'] == dict(completed=count, total=3, reused=reused, operator=(
                dict(library_id='tables', library_version=TABLE_RELEASE, operator_id=operator) if operator else None),
                current=count + 1 if operator else None)
            caption = seen['caption']
            assert f'Completed {count}/3 · Reused {reused}' in caption and 'Connection lost' not in caption
            if probe == 'between':
                assert 'Operator ' not in caption and 'Waiting for final receipt' not in caption
            samples.append(dict(ui=seen, progress=receipt['progress'], running=checkpoint['running']))
            return seen

        monkeypatch.setattr(analysis, '_create', pause_after_write)
        monkeypatch.setattr(interpreter, '_run', pause_step)
        resume.set()
        try:
            initial = sample('first', 0, 'table.group')
            start.set()
            resume.set()
            gap = sample('between', 1)
            assert attempted == ['table.group'] and gap['run'] == initial['run']
            between.set()
            resume.set()
            live = sample('submitted', 1, 'chart.bar')
            assert live['run'] == gap['run'] and attempted == ['table.group', 'chart.bar'], live
            assert peer.calls.count('submit') == 1 and 'status' in peer.calls and 'fetch' not in peer.calls
        finally:
            start.set()
            between.set()
            release.set()
            resume.set()
        failure = observations.get(timeout=35)
        assert failure == {'probe': 'failed', 'run': live['run']}, failure
        first, = incoming.glob(f"*/capsules/{capsule}/runs/*.json")
        saved = first.read_bytes()
        assert json.loads(saved)['record']['checkpoint_count'] == 1
        assert peer.calls.count('submit') == peer.calls.count('fetch') == 1
        peer.accounts.set_compute_limits('worker', peer.root_id, actor='supervisor', binding=binding,
                                         limits=dict(max_plan_bytes=131072, max_runs=2, max_running=1, step_budget=4))
        resume.set()
        try:
            waiting = sample('complete', 3, reused=1)
            assert waiting['run'] != live['run'] and peer.calls.count('fetch') == 1
        finally:
            complete.set()
            resume.set()
        final = observations.get(timeout=35)
        assert final.get('rows') == [['East', '2', '10', '5']] and final['received'] == waiting['run'], final
        run = final['received']
        source, = (tmp_path / 'data/analysis').glob(f"*/capsules/{capsule}/runs/{run}.json")
        target = first.with_name(run + '.json')
        assert first.read_bytes() == saved and target.read_bytes() == source.read_bytes()
        record = json.loads(target.read_bytes())['record']
        assert record['resume_from'] == live['run'] and record['reused_steps'] == 1
        assert attempted == ['table.group', 'chart.bar', 'chart.bar', 'report.summary']
        assert peer.calls.count('submit') == peer.calls.count('fetch') == 2
        usage = compute_usage(peer.accounts, peer.root_id, 'worker')['usage']
        assert usage['accepted_runs'] == 2 and usage['recorded_steps'] == 4
        record_property('remote_progress', json.dumps(dict(live=live, final=final, usage=usage, samples=samples,
                                                           attempted=attempted, requests=peer.calls)))
        return
    resume.set()
    if retry:
        missing = observations.get(timeout=35)
        assert missing.get("probe") == "missing" and dropped == [missing["run"]], missing
        assert peer.calls.count("status") == 1 and not incoming.exists() and "submit" not in peer.calls
        resume.set()
    receipt = observations.get(timeout=35)
    assert receipt.get("probe") == "submitted", receipt
    run = receipt["run"]
    assert peer.calls.count("submit") == 1 and peer.calls.count("status") == 2 * int(retry) and "fetch" not in peer.calls
    assert dropped == ([run] if retry else [])
    assert not list((tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json"))
    resume.set()
    assert (stage := observations.get(timeout=35)) == {"probe": "collected"}, stage
    usage = compute_usage(peer.accounts, peer.root_id, "worker")["usage"]
    assert usage["accepted_runs"] == 1 and usage["recorded_steps"] == 3
    assert peer.calls.count("submit") == peer.calls.count("fetch") == 1
    source, = (tmp_path / "data/analysis").glob(f"*/capsules/{capsule}/runs/{run}.json")
    destination, = incoming.glob(f"*/capsules/{capsule}/runs/{run}.json")
    assert source.read_bytes() == destination.read_bytes()
    peer.accounts.set_compute_grant("worker", peer.root_id, granted=False, actor="supervisor")
    resume.set()
    assert (done := observations.get(timeout=30)) == {
        "actor": "alice", "capsule": capsule, "run": run, "rows": [["East", "2", "10", "5"]]}, done
    assert peer.calls[-1] == "compute.access" and peer.calls.count("fetch") == 1
    record_property("studio_delegation", json.dumps({
        **done, "source": root_fingerprint(tmp_path), "destination": peer.root_id, "receiver": "worker",
        "requests": peer.calls, "usage": usage, "declined_before_submit": True, "revoked_before_lookup": True,
        "interrupted_before_transport": dropped,
        "recovered_at_quota": True, "eligible": eligible["choices"], "insufficient_steps": limited["choices"],
        "record_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    }))


def _request_assets(request):
    from operon.analysis import Workspace
    from test_compute_asset_requests import _build

    peer = request.getfixturevalue("receiver")
    root = request.getfixturevalue("tmp_path")
    peer.accounts.set_compute_limits("worker", peer.root_id, actor="supervisor",
                                     binding=peer.accounts.compute_binding("worker", peer.root_id),
                                     limits=dict(max_plan_bytes=131072, max_runs=1, max_running=1, step_budget=4))
    RemoteAdapter(root, root / "data", actor="alice").login("lab", "Worker-Test-12345", username="worker")
    alice, = Accounts(root / "data", root / "secrets").list(only="alice")
    ws = Workspace(root / "data", alice)
    capsule = _build(ws)
    plan = json.loads((ws.capsules / capsule / "plan.json").read_bytes())
    expected = dict(capsule=capsule, digest=plan["manifest"]["asset-plan.json"], executor=peer.root_id)
    return f"const {{capsule,digest,executor}} = {json.dumps(expected)};\n" + REQUEST_ASSETS


REQUEST_ASSETS = r"""
  const win = doc.defaultView, post = win.fetch.bind(win), attempts = [];
  win.fetch = async (url, init) => {
    const response = await post(url, init);
    if (url === '/api/execute') {
      const {command, args} = JSON.parse(init.body);
      if (command === 'analysis.request-assets') {
        const data = await response.clone().json();
        attempts.push({args,reply:data.result});
        if (attempts.length === 1) throw new win.TypeError('test lost response');
      }
    }
    return response;
  };
  const lang = doc.getElementById('lang');
  const language = value => { lang.value = value; lang.dispatchEvent(new Event('change', {bubbles:true})); };
  language('en');
  await wait('verified account', () => options('target').includes('lab') && options('capsules').includes(capsule));
  input('capsule', capsule);
  field('target').value = 'lab';
  field('target').dispatchEvent(new Event('change', {bubbles:true}));
  const ask = field('request-assets'), status = field('remote-status');
  check(ask.hidden && ask.disabled, 'not offered before failure');
  await click('review');
  win.confirm = () => true;
  await click('delegate');
  const run = field('run-id').value;
  await wait('collect failed run', () => field('collect').hidden && !ask.hidden);
  check(run && ask.getClientRects().length && !ask.disabled && !attempts.length && field('result').hidden &&
        status.textContent.includes('executing root lacked required assets'), 'missing on executing root');
  await click('lookup');
  check(!ask.hidden && field('status').textContent.includes(executor) && field('status').textContent.includes('worker') &&
        !field('status').textContent.includes('Check capsule files'), 'correct remote guidance');
  let consent = false, prompts = 0;
  win.confirm = message => {
    check(['lab','worker',executor,capsule,run,digest].every(item => message.includes(item)), 'confirm identity');
    prompts++;
    return consent;
  };
  language('zh');
  check(ask.textContent.includes('执行根管理员') && status.textContent.includes('缺少'), 'Chinese request');
  await click('request-assets');
  check(prompts === 1 && !attempts.length, 'declined');
  await observe({probe:'declined',run,capsule,digest});
  consent = true;
  language('en');
  await click('request-assets');
  check(attempts.length === 1 && field('status').textContent.includes('unconfirmed') && !ask.disabled,
        'lost response stays unconfirmed');
  await observe({probe:'lost',run});
  await logout();
  await login('Alice');
  await wait('restored target', () => options('target').includes('lab') && options('capsules').includes(capsule));
  check(!field('target').value, 'target not preselected');
  await observe({probe:'before-history',run});
  input('capsule', capsule);
  input('run-id', run);
  await click('lookup');
  check(ask.hidden && ask.disabled && field('status').textContent.includes(executor) &&
        field('status').textContent.includes('worker') && field('status').textContent.includes('Look up result'),
        'history identifies the executor and explains how to request');
  field('transfer').open = true;
  field('target').value = 'lab';
  field('target').dispatchEvent(new Event('change', {bubbles:true}));
  check(ask.hidden && ask.disabled, 'selection alone does not activate a request');
  await click('lookup');
  check(!ask.hidden && !ask.disabled && ask.getClientRects().length && prompts === 2 && attempts.length === 1 &&
        ['collect','cancel-remote','delegate'].every(name => field(name).hidden), 'request only after matching lookup');
  await observe({probe:'after-history',run});
  await click('request-assets');
  check(prompts === 3 && attempts.length === 2 && ask.hidden && ask.disabled &&
        status.textContent.includes('Asset request submitted') && field('result').hidden, 'confirmed after manual retry');
  await observe({attempts,run,capsule,digest});
"""


@pytest.mark.parametrize("live_studio", [_request_assets], indirect=True, ids=["request-remote-assets"])
def test_request_after_verified_remote_failure_and_lost_response(live_studio, receiver, record_property):
    observations, resume, _, _ = live_studio
    failed = observations.get(timeout=45)
    assert failed.get("probe") == "declined", failed
    run, capsule, digest = (failed[key] for key in ("run", "capsule", "digest"))
    incoming = receiver.accounts.data_root / "incoming"
    saved, = incoming.glob(f"*/capsules/{capsule}/runs/{run}.json")
    marker = saved.parents[3] / "jobs" / run / "asset-request.json"
    before = saved.read_bytes()
    record = json.loads(before)["record"]
    assert record["steps"] == [] and record["error"]["reason"] == "asset_not_found"
    assert "request_assets" not in receiver.calls and not marker.exists()
    usage = compute_usage(receiver.accounts, receiver.root_id, "worker")["usage"]
    resume.set()
    assert (lost := observations.get(timeout=35)) == {"probe": "lost", "run": run}, lost
    first = marker.read_bytes()
    assert receiver.calls.count("request_assets") == 1
    resume.set()
    assert (started := observations.get(timeout=35)) == {"probe": "before-history", "run": run}, started
    calls = list(receiver.calls)
    resume.set()
    assert (ended := observations.get(timeout=35)) == {"probe": "after-history", "run": run}, ended
    assert receiver.calls == calls
    resume.set()
    done = observations.get(timeout=35)
    args = dict(run=run, target="lab", expected_root_id=receiver.root_id, expected_account="worker")
    reply = dict(target=dict(name="lab", account="worker", root_id=receiver.root_id),
                 capsule_id=capsule, run_id=run, asset_plan_sha256=digest, submitted=True)
    assert done == dict(run=run, capsule=capsule, digest=digest, attempts=[dict(args=args, reply=reply)] * 2), done
    assert receiver.calls.count("request_assets") == 2 and receiver.calls.count("submit") == 1
    assert marker.read_bytes() == first and saved.read_bytes() == before
    assert compute_usage(receiver.accounts, receiver.root_id, "worker")["usage"] == usage
    assert not (receiver.accounts.data_root / "assets/store.json").exists()
    record_property("studio_request_assets", json.dumps({**done, "methods": receiver.calls, "usage": usage,
                    "restored_after_login": True, "history_remote_calls": 0,
                    "marker_sha256": hashlib.sha256(first).hexdigest(), "run_sha256": hashlib.sha256(before).hexdigest()}))


def test_studio_declines_invalid_offers_and_keeps_retry_identity(record_property):
    from pathlib import Path
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise Studio's command replies")
    script = Path(__file__).with_name("studio_delegation_runtime.mjs")
    output = subprocess.check_output([node, str(script)], timeout=30, text=True)
    assert json.loads(output)["status"] == "passed"
    record_property("studio_delegation", output.strip())

"""Delayed task and receipt replies must stay with the signed-in Studio account."""

import json

import pytest

from operonsi import command_tasks
from test_studio_analysis_live import live_studio, studio_chrome


READ = r"""
  const phase = '__POINT__', [source, overlap] = phase.split('-');
  const win = doc.defaultView;
  const q = s => doc.querySelector(s);
  const send = win.fetch.bind(win);
  const tasks = '/api/tasks?limit=50', receipts = '/api/receipts?limit=500';
  await observe({probe:'seed'});
  const routed = () => q('#nav a[href="#/receipts"]').click();
  const oldTask = () => q('#task-rows [data-task-id]');
  const summary = () => q('#overview-task-rows [data-task-id]');
  const oldReceipt = () => q('#receipt-rows [data-receipt-id]');
  routed();
  await wait('initial task and receipt', () => oldTask() && oldReceipt() && summary());
  const id = oldTask().dataset.taskId;
  check(oldReceipt().dataset.receiptId === 'live:' + id, 'real live task receipt');
  const expected = ['tasks','error'].includes(source) ? tasks : receipts;
  const current = () => ({
    task:!!oldTask(), receipt:!!oldReceipt(), recent:!!summary(),
    rows:doc.querySelectorAll('[data-task-id="' + id + '"], [data-receipt-id="live:' + id + '"]').length,
    detail:!q('#task-detail').hidden || !q('#receipt-detail').hidden,
  });
  let hold = false, release, delivered, tracking = false;
  const later = [];
  let started = 0, signingIn = false, resumeBob, reconciled = false;
  win.fetch = async (url, options) => {
    const initial = signingIn && !tracking;
    if (tracking && (url === tasks || url === receipts)) later.push(url);
    const shouldHold = hold && url === expected;
    if (shouldHold) {started++; hold = false;}
    const reply = await send(url, options);
    // Bob's history loads in the background. His receipt list is followed
    // by a second task render. Observe that render before ending the check.
    if (initial && url === receipts) {
      const rendered = new win.MutationObserver(() => {
        rendered.disconnect();
        reconciled = true;
      });
      rendered.observe(q('#task-rows'), {childList:true});
    }
    if (initial && overlap && url === tasks && !resumeBob) {
      await new Promise(resolve => { resumeBob = resolve; });
    }
    if (!shouldHold) return reply;
    const snapshot = await reply.clone().json();
    check(JSON.stringify(snapshot).includes(id), 'delayed reply has original task');
    await new Promise(resolve => { release = resolve; });
    delivered = true;
    if (source === 'error') return new win.Response('{"error":{"code":"task_unknown"}}', {status:404});
    return reply;
  };
  q('#nav a[href="#/canvas"]').click();
  await wait('leave page', () => !q('#page-canvas').hidden);
  hold = true;
  routed();
  await wait('read held', () => release);
  await logout();
  const labels = ['overview-task-note','receipt-family-tabs','receipt-page-info','receipt-page-note','receipts-updated'];
  const uncleared = labels.filter(id => q('#'+id)?.textContent.trim());
  const loggedOut = phase === 'receipts';
  if (!loggedOut) {
    win.location.hash = '#/canvas';
    signingIn = true;
    await login('Bob', true);
    await wait('Bob history ready or paused', () => overlap ? resumeBob : reconciled);
    check(!summary() && !oldTask() && !oldReceipt(), 'new account starts empty');
  }
  const previous = q('#task-rows').innerText;
  const changes = [];
  const watcher = new win.MutationObserver(() => {
    const now = current();
    if (now.rows || now.detail || now.task || now.receipt || now.recent) changes.push(now);
  });
  watcher.observe(q('#app-view'), {subtree:true, childList:true, attributes:true, attributeFilter:['hidden']});
  tracking = true;
  release();
  await wait('restored network', () => delivered);
  await new Promise(done => setTimeout(done, 325));
  tracking = false;
  const staleError = source === 'error' && q('#task-rows').innerText !== previous;
  if (overlap) {
    resumeBob();
    await wait('Bob history reconciled', () => reconciled);
  }
  watcher.disconnect();
  const report = {phase,id,started,uncleared,later,leaks:changes.length,staleError,...current()};
  if (loggedOut) {
    win.location.hash = '#/canvas';
    await login('Bob', true);
  }
  q('#lang').value = 'en';
  q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
  await new Promise(done => setTimeout(done, 70));
  report.afterSwitch = current().rows;
  await observe(report);
"""


READ_PHASES = ("tasks", "receipts", "error", "tasks-overlap", "receipts-overlap", "error-overlap")


@pytest.mark.parametrize("live_studio", [READ.replace("__POINT__", name) for name in READ_PHASES],
                         indirect=True, ids=READ_PHASES)
def test_delayed_history_never_replaces_the_next_session(live_studio, tmp_path, record_property):
    task = seed_task(live_studio, tmp_path / "data")
    seen = live_studio[0].get(timeout=45)
    assert "phase" in seen, seen
    record_property("late_" + seen["phase"], json.dumps(seen))
    assert seen == dict(phase=seen["phase"], id=task["task_id"], started=1, uncleared=[], later=[],
                        leaks=0, staleError=False, task=False, receipt=False, recent=False,
                        detail=False, rows=0, afterSwitch=0)


DETAIL = r"""
  const phase = '__POINT__', win = doc.defaultView, q = sel => doc.querySelector(sel);
  await observe({probe:'seed'});
  q('#nav a[href="#/receipts"]').click();
  await wait('history', () => q('#task-rows [data-task-id]') && q('#receipt-rows [data-receipt-id]'));
  const row = q('#task-rows [data-task-id]'), id = row.dataset.taskId;
  const mark = 'alice-' + id;
  const taskUrl = '/api/tasks/' + id;
  const receiptUrl = '/api/receipts/' + encodeURIComponent('live:' + id);
  const send = win.fetch.bind(win), requests = [];
  let release, delivered;
  win.fetch = async (url, options) => {
    const entry = url === taskUrl ? 'task' : url === receiptUrl ? 'receipt' :
      url === receiptUrl + '/console' ? 'console' : '';
    if (entry) requests.push(entry);
    const reply = await send(url, options);
    if (entry === phase) {
      const body = await reply.clone().json();
      check(reply.ok && JSON.stringify(body).includes(id), 'read original ' + phase);
      await new Promise(done => { release = done; });
      delivered = true;
    }
    return reply;
  };
  if (phase === 'task') row.click();
  else q('#receipt-rows [data-receipt-id]').click();
  await wait('delayed detail', () => release);
  check(!q(phase === 'task' ? '#task-detail' : '#receipt-detail').hidden, 'detail open');
  await logout();
  win.location.hash = '#/canvas';
  await login('Bob', true);
  release();
  await wait('released', () => delivered);
  await new Promise(resolve => setTimeout(resolve, 175));
  const details = [q('#task-detail'),q('#receipt-detail')];
  await observe({id, phase, requests, hidden:details.every(n => n.hidden && !n.textContent),
                 present:doc.body.textContent.includes(mark) || doc.body.textContent.includes(id)});
"""


def seed_task(live_studio, data):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=45) == {"probe": "seed"}
    alice, = accounts.list(only="alice")
    task = command_tasks.create(data, command="analysis.build", kind="capsule-build",
                                account="alice", account_created_at=alice["created_at"])
    command_tasks.update(data, task["task_id"], state="running")
    command_tasks.append_console(data, task["task_id"], "stdout", "alice-" + task["task_id"])
    resume.set()
    return task


@pytest.mark.parametrize("live_studio", [DETAIL.replace("__POINT__", name) for name in ("task", "receipt", "console")],
                         indirect=True, ids=["task", "receipt", "console"])
def test_task_receipt_and_console_open_once_and_expire_together(live_studio, tmp_path, record_property):
    task = seed_task(live_studio, tmp_path / "data")
    seen = live_studio[0].get(timeout=45)
    assert "phase" in seen, seen
    phase = seen["phase"]
    calls = ["receipt", "console"] if phase == "console" else [phase]
    record_property("detail_" + phase, json.dumps(seen))
    assert seen == dict(phase=phase, id=task["task_id"], requests=calls, hidden=True, present=False)


REFRESH = r"""
  const win = doc.defaultView, q = sel => doc.querySelector(sel);
  const send = win.fetch.bind(win);
  await observe({probe:'seed'});
  q('#nav a[href="#/receipts"]').click();
  await wait('loaded', () => q('#receipt-rows [data-receipt-id]') && q('#task-rows [data-task-id]'));
  const id = q('#task-rows [data-task-id]').dataset.taskId;
  await new Promise(resolve => setTimeout(resolve, 180));
  const reads = [];
  let resumeRead, done;
  win.fetch = async (url, options) => {
    const block = !reads.length && url === '/api/tasks?limit=50';
    if (url.startsWith('/api/tasks?') || url.startsWith('/api/receipts?')) reads.push(url.split('?')[0]);
    const reply = await send(url, options);
    if (block) {
      await reply.clone().json();
      await new Promise(resolve => {resumeRead = resolve;});
      done = true;
    }
    return reply;
  };
  q('#receipts-refresh').click();
  await wait('refresh pending', () => resumeRead);
  await new Promise(resolve => setTimeout(resolve, 100));
  const before = reads.slice();
  resumeRead();
  await wait('updated', () => done && reads.length >= 3);
  await new Promise(resolve => setTimeout(resolve, 120));
  check(q('#task-rows [data-task-id]').dataset.taskId === id, 'same live task');
  await observe({reads, before});
"""


@pytest.mark.parametrize("live_studio", [REFRESH], indirect=True, ids=["refresh"])
def test_manual_refresh_waits_for_the_fast_task_list(live_studio, tmp_path, record_property):
    seed_task(live_studio, tmp_path / "data")
    seen = live_studio[0].get(timeout=45)
    record_property("history_refresh", json.dumps(seen))
    assert seen == {"reads": ["/api/tasks", "/api/receipts", "/api/tasks"], "before": ["/api/tasks"]}, seen


TOGETHER = r"""
  const phase = '__POINT__', win = doc.defaultView, q = sel => doc.querySelector(sel);
  await observe({probe:'seed'});
  q('#nav a[href="#/receipts"]').click();
  await wait('history', () => q('#task-rows [data-task-id]') && q('#receipt-rows [data-receipt-id]'));
  const id = q('#task-rows [data-task-id]').dataset.taskId;
  const urls = {task:'/api/tasks/' + id, receipt:'/api/receipts/' + encodeURIComponent('live:' + id)};
  const send = win.fetch.bind(win), calls = [];
  let release, delivered;
  win.fetch = async (url, options) => {
    const kind = Object.keys(urls).find(k => urls[k] === url);
    if (kind) calls.push(kind);
    const reply = await send(url, options);
    if (kind === phase) {
      await reply.clone().json();
      await new Promise(done => { release = done; });
      delivered = true;
    }
    return reply;
  };
  const open = k => q('#' + k + '-rows [data-' + k + '-id]').click();
  const ready = k => k === 'task' ? !!q('#task-detail [data-open-live-receipt]') :
    !!q('#b80-receipt-console')?.innerText.includes('alice-' + id);
  const other = phase === 'task' ? 'receipt' : 'task';
  open(phase);
  await wait('deferred read', () => release);
  open(other);
  await wait('second detail available', () => ready(other));
  release();
  await wait('both replies', () => delivered && ready(phase) && ready(other));
  await observe({id, calls, phase});
"""


@pytest.mark.parametrize("live_studio", [TOGETHER.replace("__POINT__", name) for name in ("task", "receipt")],
                         indirect=True, ids=["task", "receipt"])
def test_task_and_receipt_reads_can_finish_in_either_order(live_studio, tmp_path, record_property):
    task = seed_task(live_studio, tmp_path / "data")
    seen = live_studio[0].get(timeout=45)
    assert "phase" in seen, seen
    phase = seen["phase"]
    record_property("together_" + phase, json.dumps(seen))
    assert seen == dict(phase=phase, id=task["task_id"], calls=[phase, "task" if phase == "receipt" else "receipt"])


RETRY = r"""
  const win = doc.defaultView, q = sel => doc.querySelector(sel);
  await observe({probe:'seed'});
  q('#nav a[href="#/receipts"]').click();
  await wait('history', () => q('#task-rows [data-task-id]') && q('#receipt-rows [data-receipt-id]'));
  const id = q('#task-rows [data-task-id]').dataset.taskId;
  const url = '/api/receipts/' + encodeURIComponent('live:' + id);
  const send = win.fetch.bind(win);
  let reads = 0, logs = 0, failing = false;
  win.fetch = async (path, options) => {
    if (path === url) {
      reads++;
      if (failing) return new win.Response('{"error":{"code":"receipt_unavailable"}}', {status:503});
    }
    if (path === url + '/console') logs++;
    return send(path, options);
  };
  q('#receipt-rows [data-receipt-id]').click();
  const found = () => q('#b80-receipt-console')?.innerText.includes('alice-' + id);
  await wait('opened', found);
  const alerts = [], preserved = [];
  for (const transient of [true,true,false]) {
    failing = transient;
    const last = reads;
    q('#receipts-refresh').click();
    await wait('new read', () => reads > last && (transient || logs >= 2));
    await new Promise(resolve => setTimeout(resolve, 100));
    alerts.push(doc.querySelectorAll('#receipt-detail [role="alert"]').length);
    preserved.push(!!found());
  }
  await observe({id, alerts, preserved, reads, logs});
"""


@pytest.mark.parametrize("live_studio", [RETRY], indirect=True, ids=["offline"])
def test_receipt_refresh_keeps_last_good_view_and_clears_one_warning(live_studio, tmp_path, record_property):
    task = seed_task(live_studio, tmp_path / "data")
    seen = live_studio[0].get(timeout=45)
    record_property("receipt_retry", json.dumps(seen))
    assert seen == dict(id=task["task_id"], alerts=[1, 1, 0], preserved=[True] * 3, reads=4, logs=2), seen

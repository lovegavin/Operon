"""Studio deployment recovery. See docs/protocol/asset-plan.md and asset-library.md."""

import json

import pytest

from operonsi import command_tasks
from operonsi.accounts import DEPLOY_ASSETS
from operonsi.receipts import ReceiptStore
from test_stage_table_file import DIGEST, RAW
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_stage_file_live import CHECK_VIEW
from test_table_asset_downloads import published


@pytest.fixture(autouse=True)
def owner_runtime(tmp_path):
    from runtime_assets import runtime_path

    workspace = tmp_path / "data/workspaces/owner"
    workspace.mkdir(exist_ok=True, parents=True)
    (workspace / "independent.zip").write_bytes(runtime_path().read_bytes())


DEPLOY = CHECK_VIEW + r"""
  const el = name => doc.getElementById('asset-' + name);
  const card = await openPlan(), submit = el('plan-run');
  const planId = q('.asset-plan-row').dataset.planId;
  const panel = el('deployment'), requestId = el('request-id');
  const find = el('request-check'), info = el('request-report');
  const stage = async () => {
    pick(card);
    await wait('verified source', () => !ready(card).disabled);
    ready(card).click();
    await wait('file ready', () => !submit.disabled);
  };
  const calls = [], send = win.fetch.bind(win);
  let intercept;
  win.fetch = async (url, options) => {
    let kind = '', id = '';
    if (url === '/api/tasks') {
      const body = JSON.parse(options.body);
      kind = body.ticket ? 'approve' : 'challenge';
      id = body.request_id;
    }
    if (url === '/api/elevated') kind = 'ticket';
    if (url.startsWith('/api/tasks?request_id=')) {
      kind = 'lookup';
      id = url.slice(url.indexOf('=')+1);
    }
    if (url.startsWith('/api/receipts/') && !url.endsWith('/console')) kind = 'receipt';
    if (kind) calls.push([kind,id]);
    return (kind && intercept) ? intercept(kind, () => send(url, options)) : send(url, options);
  };
  const prompt = async (button=submit) => {
    button.click();
    button.click();
    await wait('confirmation', () => q('#credential-dialog').open);
    const details = q('#credential-detail').innerText;
    q('#credential-input').value = 'Owner-Test-12345';
    q('#credential-confirm').click();
    await wait('returned', () => !submit.disabled && !q('#credential-dialog').open);
    check(!q('#credential-detail').textContent && !q('#credential-input').value, 'approval details cleared');
    return details;
  };
  const status = () => info?.dataset.state;
  const finished = async expected => {
    await wait('deployment ' + expected, () => status() === expected && !find.disabled);
    check(panel.open && !panel.hidden && !info.hidden && info.getAttribute('role') === 'status',
          'result is visible');
  };
  const checkRequest = async (id, expected) => {
    requestId.value = id;
    requestId.dispatchEvent(new win.Event('input',{bubbles:true}));
    check(!info.textContent && !find.disabled, 'previous report cleared');
    find.click();
    find.click();
    await finished(expected);
  };
"""


RECOVER = "/* deploy with lost replies */" + DEPLOY + r"""
  await stage();
  language('en');
  const confirmation = await prompt();
  if (!panel) {
    await observe({missing:true, calls, feedback:el('plan-edit-status').innerText});
    return;
  }
  await finished('succeeded');
  const first = {id:requestId.value, text:info.innerText, calls:calls.splice(0), confirmation};
  check(first.text.includes('68 bytes') && first.text.includes(planId), 'first linked item');
  check(first.id && confirmation.includes(planId) && confirmation.includes('m49-regions.csv'), 'review');
  const widths = [];
  for (const lang of ['zh','en']) {
    language(lang);
    for (const width of [320, 390, 540, 960]) {
      frame.width = width;
      await new Promise(resolve => setTimeout(resolve,70));
      for (const node of [doc.documentElement,panel,info,find,requestId]) {
        check(node.scrollWidth <= node.clientWidth + 1 || node === requestId, 'width ' + node.id);
      }
      widths.push([lang,width,doc.documentElement.clientWidth,doc.documentElement.scrollWidth]);
      check(requestId.value === first.id && info.innerText.includes(lang === 'zh' ? '已链接' : 'Linked'),
            'localized link without changing request');
    }
  }
  check(calls.length === 0, 'no reread on switch');
  await prompt(q('[data-asset-plan-action="run"]'));
  await finished('succeeded');
  const second = {id:requestId.value, text:info.innerText, calls:calls.splice(0)};
  check(second.id !== first.id && second.text.includes('Reused') && !second.text.includes('Linked'),
        'independent request reuses source');
  check(!JSON.stringify([win.localStorage, win.sessionStorage]).includes(first.id), 'no stored request');
  await logout();
  check(!info.textContent && !requestId.value && panel.hidden, 'no previous request');
  win.location.hash = '#/analysis';
  await login('Bob');
  q('#nav a[href="#/assets"]').click();
  await wait('ordinary user', () => !q('#page-assets').hidden && el('saved-count').textContent);
  check(panel.hidden && !requestId.value && !doc.body.textContent.includes(first.id), 'own requests only');
  await logout();
  win.location.hash = '#/analysis';
  await login('Owner');
  q('#nav a[href="#/assets"]').click();
  await wait('administrator', () => !panel.hidden && !q('#page-assets').hidden);
  panel.open = true;
  await checkRequest(first.id,'succeeded');
  check(info.innerText.includes('Linked') && !info.innerText.includes('Reused'), 'first receipt');
  await checkRequest('0'.repeat(32),'unknown');
  check(!info.innerText.includes(planId) && !info.innerText.includes('rcp1_'), 'no false match');
  await checkRequest(second.id,'succeeded');
  check(info.innerText.includes('Reused'), 'older requests stay separate');
  await observe({first,second,readbacks:calls,planId,widths});
"""


@pytest.mark.parametrize("live_studio", [RECOVER], indirect=True, ids=["disconnect"])
def test_lost_and_truncated_acceptance_do_not_repeat_a_deployment(published, live_studio, tmp_path, record_property):
    observations = live_studio[0]
    rows = []
    while True:
        seen = observations.get(timeout=60)
        if "transport" not in seen:
            break
        rows.append(seen)
    assert "first" in seen, seen
    assert [r["transport"] for r in rows] == ["disconnect", "truncate"]
    assert len(seen["widths"]) == 8
    data = tmp_path / "data"
    tasks = command_tasks.list_tasks(data)
    assert len(tasks) == 2
    store = ReceiptStore(data)
    assert len([r for r in store.list() if r["command"] == DEPLOY_ASSETS]) == 2
    for name, transfer in zip(["first", "second"], rows):
        step = seen[name]
        assert step["id"] == transfer["request"] and len(step["id"]) == 32
        kinds = [kind for kind, _ in step["calls"]]
        assert kinds[:3] == ["challenge", "ticket", "approve"]
        assert kinds[3:].count("lookup") >= 1 and kinds[3:].count("receipt") == 1
        assert set(kinds[3:]) == {"lookup", "receipt"}
        assert all(i == step["id"] for kind, i in step["calls"] if kind in ("challenge", "approve", "lookup"))
        task, = [t for t in tasks if t["correlation"] == step["id"]]
        assert transfer["task"] == task["task_id"] and task["state"] == "succeeded"
        assert task["receipt_id"] in step["text"] and task["task_id"] in step["text"]
        from scripts.build_operator_runtime import SHA256, SIZE
        runtime, artifact = store.get(task["receipt_id"])["artifacts"]
        assert runtime["sha256"] == SHA256 and SHA256 in step["text"] and runtime["size"] == SIZE
        assert runtime["mode"] == artifact["mode"]
        assert artifact["sha256"] == DIGEST and DIGEST in step["text"] and artifact["size"] == len(RAW)
        assert artifact["mode"] == ("hardlink" if name == "first" else "existing")
    assert [kind for kind, _ in seen["readbacks"]] == ["lookup", "receipt", "lookup", "lookup", "receipt"]
    record_property("deployment_transfer", json.dumps({"proxy": rows, **seen}, ensure_ascii=False))


OPAQUE = DEPLOY + r"""
  await stage();
  const callsOf = name => calls.filter(([kind]) => kind === name).length;
  let reads = 0;
  intercept = async (kind, next) => {
    if (kind === 'lookup') {
      reads++;
      throw new win.TypeError('offline');
    }
    const reply = await next();
    if (kind === 'approve') return new win.Response('{"ok":true,"task":{}}');
    return reply;
  };
  await prompt();
  await finished('unknown');
  const id = requestId.value;
  check(reads === 1 && callsOf('approve') === 1 && !info.innerText.includes('task1_'), 'unconfirmed');
  intercept = null;
  await checkRequest(id,'succeeded');
  const task = info.innerText.match(/task1_[0-9a-f]{16}/)?.[0];
  check(task && info.innerText.includes('rcp1_'), 'recovered');
  const mismatches = [];
  for (const [kind, change] of [
      ['lookup', b => delete b.schema],
      ['lookup', b => delete b.tasks[0].schema],
      ['lookup', b => b.tasks[0].account_created_at = 'other-login'],
      ['lookup', b => b.tasks[0].request_sha256 = 'incorrect'],
      ['lookup', b => b.tasks[0].plan_ref.plan_id = '0'.repeat(64)],
      ['lookup', b => b.tasks[0].result.content_sha256 = '0'.repeat(64)],
      ['lookup', b => b.tasks[0].result.installed[0].id = 'other'],
      ['lookup', b => b.tasks[0].state = 'interrupted'],
      ['lookup', b => b.tasks.push({...b.tasks[0]})],
      ['lookup', b => b.tasks[0].correlation = '0'.repeat(32)],
      ['lookup', b => b.tasks[0].account = 'other'],
      ['lookup', b => b.tasks[0].command = 'analysis.build'],
      ['lookup', b => b.tasks[0].plan_ref.content_sha256 = 'f'.repeat(64)],
      ['lookup', b => b.tasks[0].state = 'unexpected'],
      ['lookup', b => b.tasks[0].receipt_id = 'live:' + task],
      ['receipt', b => b.task.target = 'peer'],
      ['receipt', b => b.task.command = 'analysis.build'],
      ['receipt', b => b.task.result.installed = []],
      ['receipt', b => b.task.result.content_sha256 = 'a'.repeat(64)],
      ['receipt', b => b.task_id = 'task1_' + '1'.repeat(16)],
      ['receipt', b => b.plan_sha256 = 'b'.repeat(64)],
      ['receipt', b => b.request_id = 'b'.repeat(32)],
      ['receipt', b => b.live = true],
      ['receipt', b => b.state = 'failed'],
      ['receipt', b => b.executor.account = 'other'],
      ['receipt', b => b.sha256 = 'unsealed'],
      ['receipt', b => b.artifacts = []],
      ['receipt', b => b.artifacts[0].size = -1],
      ['receipt', b => b.artifacts[0].sha256 = 'e'.repeat(64)],
      ['receipt', b => b.artifacts[0].id = 'other'],
      ['receipt', b => b.artifacts[0].mode = 'existing'],
  ]) {
    intercept = async (name, next) => {
      const reply = await next();
      if (name !== kind) return reply;
      const body = await reply.json();
      change(body);
      mismatches.push(kind);
      return new win.Response(JSON.stringify(body));
    };
    await checkRequest(id,'unknown');
    check(!info.querySelector('[data-deployed]') && !info.innerText.includes('rcp1_'),
          'no successful receipt after mismatch ' + mismatches.length);
  }
  intercept = null;
  await checkRequest(id,'succeeded');
  check(callsOf('approve') === 1 && callsOf('ticket') === 1, 'one approval');
  await observe({id, task, writes:callsOf('approve'), mismatches});
"""


@pytest.mark.parametrize("live_studio", [OPAQUE], indirect=True, ids=["unconfirmed"])
def test_ambiguous_replies_never_confirm_deployment_or_repeat_approval(published, live_studio, tmp_path,
                                                                      record_property):
    seen = live_studio[0].get(timeout=75)
    assert "mismatches" in seen, seen
    task, = command_tasks.list_tasks(tmp_path / "data")
    assert task["task_id"] == seen["task"] and task["state"] == "succeeded"
    assert task["correlation"] == seen["id"] and seen["writes"] == 1
    assert seen["mismatches"] == ["lookup"] * 15 + ["receipt"] * 16
    record_property("deployment_mismatch", json.dumps(seen))


DELAYED = DEPLOY + r"""
  await stage();
  let release, reads = 0, delivered;
  intercept = async (kind, next) => {
    const reply = await next();
    if (kind === 'receipt') {
      reads++;
      await reply.clone().json();
      await new Promise(resolve => {release = resolve;});
      delivered = true;
    }
    return reply;
  };
  const pending = prompt();
  await wait('receipt held', () => release);
  const id = requestId.value;
  await logout();
  win.location.hash = '#/analysis';
  await login('Bob');
  const before = calls.length;
  release();
  await pending;
  await wait('delivered', () => delivered);
  language('en');
  await new Promise(resolve => setTimeout(resolve,270));
  check(panel.hidden && !info.textContent && !requestId.value, 'cleared panel');
  const stale = [...doc.body.querySelectorAll('*')].filter(node =>
    !node.children.length && (node.textContent.includes(id) || node.textContent.includes(planId)));
  check(!doc.body.textContent.includes(id) && !doc.body.textContent.includes(planId),
        'no previous deployment ' + stale.map(node => node.id || node.closest('[id]')?.id));
  await observe({reads,after:calls.slice(before)});
"""


@pytest.mark.parametrize("live_studio", [DELAYED], indirect=True, ids=["account"])
def test_late_seal_stays_with_the_approving_account(published, live_studio, record_property):
    seen = live_studio[0].get(timeout=50)
    assert seen == {"reads": 1, "after": []}, seen
    record_property("deployment_epoch", json.dumps(seen))


WORKER = DEPLOY + r"""
  const point = '__POINT__';
  const before = point === 'queued' ? 'queued' : 'running';
  const after = point === 'sealed' ? 'succeeded' : point === 'failed' ? 'failed' : 'interrupted';
  await stage();
  await observe({probe:'prepared',planId,point});
  panel.open = true;
  const id = 'd'.repeat(32);
  await checkRequest(id,before);
  const task = info.querySelector('[data-open-task]').dataset.openTask;
  const entries = [];
  const history = async (state, live) => {
    info.querySelector('[data-open-task]').click();
    const key = live ? 'live:' + task : info.innerText.match(/rcp1_[0-9a-f]{32}/)?.[0];
    const row = () => q('#receipt-rows [data-receipt-id="' + key + '"]');
    const shown = '#receipt-detail ';
    await wait('record ' + state, () => row()?.querySelector('.s-' + state) &&
      q('#task-detail .b80-item-head .s-' + state));
    const taskText = q('#task-detail').innerText;
    const rowState = row().querySelector('.b80-pill').className;
    const title = row().querySelector('strong').textContent;
    const deploymentRows = [...doc.querySelectorAll('#receipt-rows [data-receipt-id] strong')]
      .filter(node => node.textContent === title).length;
    row().click();
    await wait('detail ' + state, () => q(shown + '.b80-item-head .s-' + state) &&
      q('#b80-receipt-console') && !/正在读取|Loading command/.test(q('#b80-receipt-console').innerText));
    const record = q('#receipt-detail');
    entries.push({state,key,rowState,deploymentRows,notice:record.querySelector('.b80-notice').innerText,
                  log:q('#b80-receipt-console .b80-empty')?.innerText || '',request:taskText.includes(id),
                  waiting:/任务结束后|will be available/.test(taskText),
                  live:!!record.querySelector('.b80-live-dot'),
                  heading:q('.receipts-command-card h2').innerText});
  };
  await history(before,true);
  await observe({probe:'read',task,entries});
  language('en');
  q('#nav a[href="#/assets"]').click();
  await wait('back on assets', () => !q('#page-assets').hidden);
  await finished(after);
  const outcome = info.innerText;
  check(requestId.value === id && outcome.includes(task), 'same request after disconnect');
  check(!!info.querySelector('[data-deployed]') === (after === 'succeeded'), 'only linked when sealed');
  await history(after,after === 'interrupted');
  await observe({point,task,id,entries,outcome,calls});
"""


@pytest.mark.parametrize("live_studio", [WORKER.replace("__POINT__", step)
                          for step in ("queued", "linked", "sealed", "failed")],
                         indirect=True, ids=["queued", "linked", "sealed", "failed"])
def test_recover_deployment_from_other_process_without_retry(published, live_studio, tmp_path, record_property):
    import httpx
    from operonsi.assets.inspection import saved_match
    from test_deployment_recovery import stopped_worker

    observations, resume, accounts, url = live_studio
    first = observations.get(timeout=45)
    assert first.get("probe") == "prepared", first
    data = accounts.data_root
    _, document = saved_match(data, first["planId"])
    with httpx.Client(base_url=url, trust_env=False) as web:
        token = web.post("/api/auth/login", json={"account": "owner", "password": "Owner-Test-12345"}
                         ).raise_for_status().json()["token"]
        auth = {"Authorization": "Bearer " + token}
        web.headers.update(auth)
        path = web.post("/api/plans", json={"document": document}).raise_for_status().json()["path"]
        ref = {"plan_id": first["planId"], "content_sha256": document.get("content_sha256", first["planId"])}
        body = {"command": DEPLOY_ASSETS, "args": {"plan": path}, "request_id": "d" * 32, "plan_ref": ref}
        challenge = web.post("/api/tasks", json=body).raise_for_status().json()
        body["ticket"] = web.post("/api/elevated", json={
            "purpose": DEPLOY_ASSETS, "password": "Owner-Test-12345",
            "deployment_sha256": challenge["deployment_sha256"],
        }).raise_for_status().json()["ticket"]
    point = first["point"]
    if point == "failed":
        source = data / "workspaces/owner/m49-regions.csv"
        assert source.read_bytes() == RAW
        source.write_bytes(b"!" * len(RAW))
    with stopped_worker(tmp_path, point, auth, body):
        resume.set()
        active = observations.get(timeout=45)
        assert active.get("probe") == "read", active
        assert active["entries"][0]["state"] == ("queued" if point == "queued" else "running")
    resume.set()
    seen = observations.get(timeout=50)
    assert seen.get("point") == point, seen
    record_property("studio_worker_" + point, json.dumps(seen, ensure_ascii=False))
    task, = command_tasks.list_tasks(data)
    assert task["task_id"] == active["task"] == seen["task"] and task["recovered"]
    assert task["correlation"] == seen["id"] == body["request_id"]
    assert task["state"] == {"sealed": "succeeded", "failed": "failed"}.get(point, "interrupted")
    assert set(name for name, _ in seen["calls"]) <= {"lookup", "receipt"}
    initial, final = seen["entries"]
    assert initial["live"] and not final["live"]
    assert final["state"] == task["state"]
    for item in (initial, final):
        assert "s-" + item["state"] in item["rowState"]
        assert item["deploymentRows"] == 1
        assert item["request"] and not item["waiting"]
    if point == "queued":
        assert "排队" in initial["notice"] and "仍在执行" not in initial["log"]
    assert "still running" not in (final["log"] + final["notice"]).lower()
    assert "回执" not in final["heading"]
    if task["state"] == "interrupted":
        assert not task["receipt_id"] and "interrupted" in seen["outcome"].lower()
        assert "no sealed receipt" in final["notice"].lower()
    else:
        assert task["receipt_id"] in seen["outcome"]
        if point == "sealed":
            assert DIGEST in seen["outcome"] and "Linked" in seen["outcome"]
        else:
            assert task["error"]["code"] in seen["outcome"]


APPROVAL = DEPLOY + r"""
  await stage();
  const notice = el('plan-edit-status');
  const cases = [];
  for (const issue of ['missing-digest','conflicting','dismissed','lost-ticket','wrong-target','wrong-purpose']) {
    calls.length = 0;
    intercept = async (kind, next) => {
      const reply = await next();
      if (!['challenge','ticket'].includes(kind)) return reply;
      const body = await reply.json();
      if (kind === 'challenge' && issue === 'missing-digest') delete body.deployment_sha256;
      if (kind === 'challenge' && issue === 'conflicting') body.ok = true;
      if (kind === 'ticket' && issue === 'lost-ticket') return new win.Response('{');
      if (kind === 'ticket' && issue === 'wrong-target') body.target = 'peer';
      if (kind === 'ticket' && issue === 'wrong-purpose') body.purpose = 'account.disable';
      return new win.Response(JSON.stringify(body));
    };
    submit.click();
    await wait('decision', () => q('#credential-dialog').open || !submit.disabled);
    const opened = q('#credential-dialog').open;
    if (opened) {
      q('#credential-input').value = 'Owner-Test-12345';
      q(issue === 'dismissed' ? '#credential-cancel' : '#credential-confirm').click();
      await wait('ended', () => !q('#credential-dialog').open && !submit.disabled);
    }
    check(!q('#credential-detail').textContent && !q('#credential-input').value, 'no credential or review left');
    cases.push({issue,opened,kinds:calls.map(([name]) => name),text:notice.textContent,
                error:notice.classList.contains('error'),request:requestId.value});
  }
  await observe({cases});
"""


@pytest.mark.parametrize("live_studio", [APPROVAL], indirect=True, ids=["approval"])
def test_malformed_challenge_or_approval_stops_before_mutation(published, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert len(seen.get("cases", [])) == 6, seen
    record_property("deployment_approval", json.dumps(seen, ensure_ascii=False))
    assert not command_tasks.list_tasks(tmp_path / "data")
    for case in seen["cases"]:
        cancelled = case["issue"] == "dismissed"
        valid_review = case["issue"] not in ("missing-digest", "conflicting")
        assert case["opened"] == valid_review and not case["request"]
        assert case["kinds"] == (["challenge", "ticket"] if valid_review and not cancelled else ["challenge"])
        assert case["error"] != cancelled
        assert ("已取消部署" if cancelled else "未提交部署") in case["text"]

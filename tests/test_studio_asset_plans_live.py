"""Browser checks for docs/protocol/asset-plan.md."""

import json

import pytest

from operon.assets.plan import finalize_plan, load_plan, publish_plan
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_stage_file_live import CHOOSE
from test_table_asset_downloads import published


@pytest.fixture
def saved_library(tmp_path):
    plan = finalize_plan({
        "schema": "asset-plan",
        "source": {"type": "library", "library_id": "demo", "library_version": "1.3.0"},
        "created_by": {"username": "alice"},
        "operators": {"group": ["regions@any@1.0"], "report": []},
        "entries": [{"id": "regions", "version": "1.0", "kind": "resource",
                     "platform": "any", "unpack": "none", "size": 7, "sha256": "a" * 64,
                     "sources": [{"kind": "http", "url": "https://example.invalid/regions.csv"}]}],
    })
    return publish_plan(tmp_path / "data", plan)


INSPECT = r"""
  const q = selector => doc.querySelector(selector);
  const el = name => q('#asset-' + name);
  const assets = async () => {
    q('#nav a[href="#/assets"]').click();
    await wait('saved plans', () => !q('#page-assets').hidden && el('saved-count').textContent);
  };
  await assets();
  const edit = () => q('[data-asset-plan-action="edit"]');
  await wait('own saved plan', edit);
  edit().click();
  const rows = () => [...doc.querySelectorAll('[data-asset-dep-view]')];
  await wait('operator references', () => !el('plan-editor').hidden && rows().length === 2);
  check(el('plan-run').disabled && !el('plan-save').disabled, 'ordinary account');
  check(!el('dep-editor-requirements') && !el('dep-editor-apply'), 'no environment controls');
  rows()[0].click();
  const panel = el('dep-editor'), title = el('dep-editor-title'), keys = el('dep-editor-selector');
  check(!panel.hidden && title.innerText.includes('group') && title.innerText.includes('demo@1.3.0'),
    'inspect operator from library');
  check(keys.innerText.includes('regions@any@1.0') && !panel.querySelector('input,textarea,select'),
    'read-only references');
  el('dep-filter').value = 'report';
  el('dep-filter').dispatchEvent(new Event('input', {bubbles:true}));
  check(rows().length === 1 && panel.hidden && !keys.textContent, 'filter clears stale references');
  rows()[0].click();
  check(title.innerText.includes('report') && !keys.querySelector('li'), 'no assets');
  el('deps-toggle').click();
  check(panel.hidden && !keys.textContent && el('deps-list').hidden, 'collapse');
  el('deps-toggle').click();
  rows()[0].click();
  el('dep-editor-cancel').click();
  check(panel.hidden && rows()[0].getAttribute('aria-expanded') === 'false', 'close details');
  el('plan-save').click();
  await wait('save sources', () => !el('plan-save').disabled && !el('plan-edit-status').hidden);
  check(!el('plan-edit-status').classList.contains('error'), el('plan-edit-status').textContent);
  const saved = el('plan-edit-status').textContent;
  await logout();
  check(!keys.textContent && !title.textContent && !el('saved-rows').textContent, 'logout clears assets');
  doc.defaultView.location.hash = '#/analysis';
  await login('Bob');
  await assets();
  check(!edit() && el('plan-editor').hidden && !keys.textContent, 'second account cannot see plan');
  await observe({saved});
"""


@pytest.mark.parametrize("live_studio", [INSPECT], indirect=True, ids=["asset-references"])
def test_operator_assets_read_only_and_scoped_to_account(saved_library, live_studio, record_property):
    original = load_plan(saved_library)
    observed = live_studio[0].get(timeout=40)
    assert original["plan_id"] in observed.get("saved", ""), observed
    saved = load_plan(saved_library)
    assert saved["entries"] == original["entries"]
    assert saved["operators"] == original["operators"]
    assert saved["plan_id"] == saved["content_sha256"] == original["plan_id"]
    assert {"environment", "environments", "requirements"}.isdisjoint(saved)
    record_property("saved_plan", json.dumps(saved))


ASSET_REQUESTS = r"""
  const win = doc.defaultView, q = s => doc.querySelector(s), el = name => q('#asset-' + name);
  const panel = el('requests'), list = el('requests-list'), preview = el('requests-preview');
  const download = el('requests-download'), copy = el('requests-copy'), status = el('requests-status');
  const original = win.fetch.bind(win), commands = [];
  let mutate, release, hold, saved, staged, approvals = 0;
  win.fetch = async (url, init) => {
    const response = await original(url, init);
    if (url === '/api/asset-plans/save') saved = (await response.clone().json()).plan;
    if (url === '/api/plans' && init.method === 'POST') staged = JSON.parse(init.body).document;
    if (url === '/api/elevated') approvals++;
    if (url !== '/api/execute') return response;
    const {command,args} = JSON.parse(init.body);
    if (!['analysis.asset-requests','analysis.save-asset-request'].includes(command)) return response;
    commands.push({command,args});
    const body = await response.clone().json();
    check(body.ok, 'request operation ' + body.error?.code);
    if (mutate) mutate(body.result);
    if (hold) {
      hold = false;
      await new Promise(resolve => { release = resolve; });
    }
    return new win.Response(JSON.stringify(body));
  };
  const assets = async () => {
    q('#nav a[href="#/assets"]').click();
    await wait('assets', () => !q('#page-assets').hidden && el('saved-count').textContent);
  };
  const change = (node, value) => {
    node.value = value;
    node.dispatchEvent(new Event('change',{bubbles:true}));
  };
  const clear = () => !preview.textContent && preview.hidden && copy.disabled &&
    download.hidden && !download.hasAttribute('href');
  const revoked = async url => fetch(url).then(() => false, () => true);
  await observe({probe:'start'});
  await assets();
  check(panel.hidden && !commands.length, 'ordinary account');
  await logout();
  win.location.hash = '#/analysis';
  await login('Curator');
  await assets();
  check(!panel.hidden && !panel.open && !commands.length && clear(), 'on demand for local administrator');
  panel.querySelector('summary').click();
  await wait('request list', () => list.options.length === 2 && !list.disabled);
  const id = list.options[1].value;
  check(list.options[1].text.includes('alice') && !list.value && clear(), 'request only');
  change(q('#lang'), 'en');
  check(panel.querySelector('summary').textContent.includes('Asset requests'), 'English administrator labels');
  for (const mismatch of [r => r.request.run_id = 'run_' + '0'.repeat(32),
                          r => r.request.account = 'bob',
                          r => r.frozen_asset_plan.content += ' ',
                          r => r.frozen_asset_plan.sha256 = 'f'.repeat(64)]) {
    mutate = mismatch;
    change(list, id);
    await wait('reject unverified original', () => status.textContent.includes('Could not verify'));
    check(clear(), 'mismatch deactivates both actions');
    change(list, '');
  }
  mutate = null;
  hold = true;
  change(list, id);
  await wait('held detail', () => release);
  change(list, '');
  release();
  await new Promise(done => win.requestAnimationFrame(() => win.requestAnimationFrame(done)));
  check(clear(), 'ignore late selection');
  change(list, id);
  await wait('original verified', () => !download.hidden && !copy.disabled);
  const url = download.href, text = preview.textContent;
  const labels = {}, warning = el('requests-warning');
  const controls = [panel.querySelector('summary'), panel.querySelector('summary + p'),
                    list.previousElementSibling, el('requests-refresh'), download, copy];
  for (const [lang, access, verified, retained] of [
    ['zh', '缺件请求副本仅限创建它的管理员管理和部署', '查看不会触发部署', '资产补齐后仍保留请求记录'],
    ['en', 'Only the administrator who created a copy', 'Viewing it does not deploy assets',
      'Requests remain visible after assets are supplied']
  ]) {
    change(q('#lang'), lang);
    check(controls.every(node => node.checkVisibility()) && warning.hidden, 'request labels ' + lang);
    labels[lang] = {visible:controls.map(node => node.textContent.trim()), hidden:warning.textContent.trim()};
    check(el('saved-access-note').innerText.includes(access) && status.innerText.includes(verified) &&
          panel.innerText.includes(retained) && download.href === url, 'access and historical request ' + lang);
  }
  check(download.download === 'asset-plan.json' && text.includes('m49_regions') &&
        !text.includes('142,7') && !text.includes('binding') && !text.includes('def run') &&
        !el('saved-rows').querySelector('button') && el('plan-editor').hidden, 'only original, no copy');
  download.click();
  await observe({downloading:true,id,text,labels});
  el('requests-refresh').click();
  await wait('reloaded', () => list.options.length === 2);
  check(clear() && await revoked(url), 'refresh revokes old download');
  change(list,id);
  await wait('reselect', () => !copy.disabled);
  for (const mismatch of [r => r.plan.asset_request_id = 'f'.repeat(64),
                          r => r.plan.entries[0].sha256 = 'f'.repeat(64),
                          r => r.plan.plan_id = r.plan_id = '0'.repeat(64),
                          r => r.plan.created_by.account_created_at = 'other',
                          r => r.plan.content_sha256 = '0'.repeat(64),
                          r => {r.plan.entries[0].sources[0].path = 'other.csv'; r.local_edits = true;},
                          r => r.request.capsule_id = 'cap_' + 'f'.repeat(64)]) {
    mutate = mismatch;
    copy.click();
    await wait('rejected copy', () => !copy.disabled && status.textContent.includes('unconfirmed'));
    check(el('plan-editor').hidden, 'unverified copy cannot open editor');
  }
  mutate = null;
  copy.click();
  await wait('open verified copy', () => !el('plan-editor').hidden && !copy.disabled);
  const planId = q('.asset-plan-row').dataset.planId;
  check(!el('plan-run').disabled && el('editor-title').textContent.includes(planId), 'manual deployment only');
  q('[data-asset-resource-edit="1"]').click();
  check(!el('rs-path').value && !el('rs-urls'), 'no preset link or editable addresses');
  el('rs-path').value = '本根/地区.csv';
  q('[data-asset-resource-apply="1"]').click();
  el('plan-save').click();
  await wait('save local path', () => !el('plan-save').disabled && !copy.disabled);
  copy.click();
  await wait('keep edited path', () => !copy.disabled && status.textContent.includes('Local path edits kept'));
  check(el('resources-list').textContent.includes('本根/地区.csv') &&
        el('editor-title').textContent.includes(planId), 'reuse local edits');
  check(!staged && !approvals, 'selecting and editing did not stage or approve');
  q('[data-asset-plan-action="run"]').click();
  await wait('approval', () => q('#credential-dialog').open);
  check(staged && saved && q('#credential-detail').textContent.includes(planId), 'approval for saved copy');
  q('#credential-cancel').click();
  await wait('cancelled', () => !q('#credential-dialog').open && !q('[data-asset-plan-action="run"]').disabled);
  const last = download.href;
  hold = true;
  release = null;
  copy.click();
  await wait('hold copy', () => release);
  await logout();
  check(clear() && panel.hidden && !list.options.length && await revoked(last), 'logout revocation');
  win.location.hash = '#/analysis';
  await login('Bob');
  await assets();
  release();
  await new Promise(done => win.requestAnimationFrame(() => win.requestAnimationFrame(done)));
  check(clear() && panel.hidden && el('plan-editor').hidden && !q('#page-assets').textContent.includes(planId),
        'late copy after account change');
  await observe({commands,planId,staged,saved,approvals});
"""


@pytest.mark.parametrize("live_studio", [ASSET_REQUESTS], indirect=True, ids=["asset-requests"])
def test_local_admin_inspects_original_and_saves_separate_copy(live_studio, tmp_path, record_property):
    import hashlib
    import time

    from operon.analysis import Workspace
    from operon.analysis_delegation import Inbox, Outbox
    from operon.assets.plan import list_plans
    from operon.root_remote import RemoteAdapter
    from test_compute_asset_requests import _build

    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {"probe": "start"}
    data = accounts.data_root
    admin = accounts.create("curator", "admin", password="Curator-Test-12345")["account"]
    root_id = RemoteAdapter(tmp_path, data).local_root_id()
    accounts.set_compute_grant("alice", root_id, granted=True, actor="owner")
    sender = Outbox(Workspace(tmp_path / "sender/data", {"username": "author", "created_at": "test"}))
    peer = Inbox(accounts, root_id, accounts.issue_remote_session("alice")["session_token"])
    accounts.set_compute_limits("alice", root_id, actor="owner", binding=peer.target["binding"],
                                limits=dict(max_plan_bytes=4194304, max_runs=1, max_running=1, step_budget=4))
    cap = _build(sender.workspace)
    run = sender.prepare(cap, peer.target)
    request, plan = sender.submission(run, peer.target)
    assert peer.submit(request, plan)["state"] == "queued"
    assert peer.execute(request)["state"] == "failed"
    digest = plan["manifest"]["asset-plan.json"]
    assert peer.request_assets(request)["asset_plan_sha256"] == digest
    capsule = peer.directory / "capsules" / cap
    record, bundle = capsule / "runs" / (run + ".json"), capsule / "plan.json"
    before = record.read_bytes(), bundle.read_bytes()
    resume.set()
    download = observations.get(timeout=45)
    assert download.get("downloading") is True, download
    assert download["labels"] == {
        "zh": {"visible": ["本根收到的缺件请求", "资产补齐后仍保留请求记录。查看原件或建立副本不会自动部署或重跑。",
                           "请求账户与运行号", "刷新请求", "下载计划原件（JSON）", "建立或打开本根副本"],
               "hidden": "部分请求无法核验，列表可能不完整。"},
        "en": {"visible": ["Asset requests on this root",
                           "Requests remain visible after assets are supplied. Viewing the original or creating a copy "
                           "does not deploy assets or rerun the capsule.",
                           "Requesting account and run ID", "Refresh requests", "Download original plan (JSON)",
                           "Create or open local copy"],
               "hidden": "Some requests could not be verified. The list may be incomplete."},
    }
    assert all(value in download["text"] for value in (run, cap, digest, "alice"))
    assert not list_plans(data)
    file = tmp_path / "Downloads/asset-plan.json"
    deadline = time.monotonic() + 10
    while not file.is_file() and time.monotonic() < deadline:
        time.sleep(.05)
    raw = file.read_bytes()
    assert raw == plan["files"]["asset-plan.json"].encode() and hashlib.sha256(raw).hexdigest() == digest
    resume.set()
    done = observations.get(timeout=45)
    assert "commands" in done, done
    for command in done["commands"]:
        args = {"asset_request": download["id"]}
        if command["command"] == "analysis.save-asset-request":
            assert command["args"] == {**args, "asset_plan_sha256": digest}
        else:
            assert command["args"] in ({}, args)
    copy, = list_plans(data)
    assert copy["plan_id"] == done["planId"] and copy["asset_request_id"] == download["id"]
    assert copy["created_by"]["username"] == "curator" and copy["created_by"]["account_created_at"] == admin["created_at"]
    assert done["staged"] == done["saved"] == copy and done["approvals"] == 0
    original = json.loads(raw)["entries"]
    runtime, region = copy["entries"]
    assert runtime == original[0] and len(runtime["sources"]) == 2
    assert region["id"] == "m49_regions" and region["sources"][0]["path"] == "本根/地区.csv"
    assert region["sources"][1:] == original[1]["sources"]
    assert (record.read_bytes(), bundle.read_bytes()) == before
    assert not (data / "assets/store.json").exists() and peer.usage()["usage"]["accepted_runs"] == 1
    record_property("studio_admin_asset_request", json.dumps(dict(
        capsule_id=cap, run_id=run, request_id=download["id"], original_sha256=digest, bytes=len(raw),
        plan_id=copy["plan_id"], copy_sha256=copy["content_sha256"], local_path=region["sources"][0]["path"],
        commands=done["commands"], immutable=True, no_deployment=True, no_retry=True,
        staged_matches_saved=True, deployment_cancelled=True, approvals=done["approvals"],
        rejected_originals=4, rejected_copies=7, late_responses=2,
        access_and_history_languages=["zh", "en"], labels=download["labels"]), ensure_ascii=False))


def _upload(name):
    return finalize_plan({
        "schema": "asset-plan",
        "source": {"type": "library", "library_id": name, "library_version": "1.0.0"},
        "created_by": {"username": "bob", "root_id": "foreign"},
        "operators": {"report": []}, "entries": [],
    })


UPLOAD = r"""
  const win = doc.defaultView;
  const el = name => doc.getElementById('asset-' + name);
  const assets = async () => {
    doc.querySelector('#nav a[href="#/assets"]').click();
    await wait('no saved plans', () => !doc.querySelector('#page-assets').hidden &&
      el('saved-count').textContent.includes('0 ') && !el('saved-rows').querySelector('button'));
  };
  await assets();
  el('upload-panel').querySelector('summary').click();
  const file = el('upload-file'), submit = el('upload-submit'), notice = el('upload-status');
  const fileName = file.closest('label').querySelector('.canvas-file-status');
  check(fileName.innerText === '未选择文件', 'empty upload');
  const pick = plan => {
    const transfer = new win.DataTransfer();
    transfer.items.add(new win.File([JSON.stringify(plan)], '表资产.json', {type:'application/json'}));
    file.files = transfer.files;
    file.dispatchEvent(new win.Event('change', {bubbles:true}));
    check(fileName.innerText === '表资产.json', 'local plan filename');
    check(!submit.disabled && notice.hidden, 'can submit');
    submit.click();
  };
  const uploaded = async code => {
    await wait('upload response', () => !notice.hidden && !submit.disabled);
    check(notice.textContent.includes(code), notice.textContent);
    return notice.textContent;
  };
  const original = __FIRST__;
  pick({...original, source:{...original.source, name:'changed'}});
  const invalid = await uploaded('asset_plan_id_mismatch');
  check(el('plan-editor').hidden && !el('saved-rows').querySelector('button'), 'invalid not saved');
  pick(original);
  const saved = await uploaded('alice');
  check(fileName.textContent === '未选择文件', 'successful upload clears filename');
  check(!file.value && !el('plan-editor').hidden && el('plan-run').disabled && !el('plan-save').disabled,
        'own file can be edited but not deployed');
  pick(original);
  const duplicate = await uploaded('asset_plan_exists');
  check(el('saved-rows').querySelectorAll('[data-asset-plan-action="edit"]').length === 1, 'one file');
  const real = win.fetch.bind(win);
  let release, received, delivered;
  const blocked = new Promise(resolve => { release = resolve; });
  win.fetch = async (...args) => {
    const response = await real(...args);
    if (String(args[0]).endsWith('/api/asset-plans/save')) {
      received = await response.clone().json();
      await blocked;
      delivered = true;
    }
    return response;
  };
  pick(__SECOND__);
  await wait('second response', () => received?.plan?.plan_id);
  await logout();
  doc.defaultView.location.hash = '#/analysis';
  await login('Bob');
  await assets();
  release();
  await wait('late response released', () => delivered);
  await new Promise(resolve => win.requestAnimationFrame(() => win.requestAnimationFrame(resolve)));
  check(!file.value && !submit.disabled && notice.hidden && !notice.textContent &&
        el('plan-editor').hidden && !el('saved-rows').querySelector('button') &&
        !doc.querySelector('#page-assets').textContent.includes(received.plan.plan_id), 'account changed');
  check(fileName.textContent === '未选择文件' && fileName.title === '未选择文件', 'logout clears filename');
  await observe({invalid, saved, duplicate, late:received.plan.plan_id});
""".replace("__FIRST__", json.dumps(_upload("first"))).replace("__SECOND__", json.dumps(_upload("second")))


@pytest.mark.parametrize("live_studio", [UPLOAD], indirect=True, ids=["asset-upload"])
def test_upload_and_delayed_response_after_login(tmp_path, live_studio, record_property):
    observed = live_studio[0].get(timeout=45)
    assert "late" in observed, observed
    plans = [load_plan(p) for p in (tmp_path / "data/asset-plans").glob("*.json")]
    assert len(plans) == 2
    assert {doc["source"]["library_id"] for doc in plans} == {"first", "second"}
    for doc in plans:
        assert doc["created_by"]["username"] == "alice"
        assert doc["created_by"]["account_created_at"]
        assert doc["plan_id"] in observed["saved" if doc["source"]["library_id"] == "first" else "late"]
    record_property("asset_upload", json.dumps(observed, ensure_ascii=False))


EXTRACT = CHOOSE + r"""
  const q = selector => doc.querySelector(selector);
  const el = name => doc.getElementById('asset-' + name);
  const choose = async (name, value) => {
    field(name).value = value;
    field(name).dispatchEvent(new Event('change', {bubbles:true}));
    await wait(name, () => true);
  };
  const assets = async total => {
    q('#nav a[href="#/assets"]').click();
    await wait('asset list', () => !q('#page-assets').hidden &&
      el('saved-count').textContent.includes(total + ' ') && el('plan-library').value === 'tables');
  };
  const switchTo = async user => {
    await logout();
    doc.defaultView.location.hash = '#/analysis';
    await login(user);
  };
  await choose('mode','m49');
  input('csv','大区,金额\n142,4\n002,3\n142,8\n');
  input('group','大区'); input('value','金额');
  const revision = await save();
  await click('build');
  const capsule = field('capsule').value;
  await click('run');
  const failed = field('run-id').value;
  check(failed && field('result').hidden, 'initial failure');
  await assets(0);
  check(el('plan-capsule').value === capsule && el('plan-capsule').selectedOptions[0].text.includes('3 '),
        'own frozen graph');
  const selector = el('operators').querySelector('input[value="table.m49_region"]');
  check(selector && el('operators').querySelectorAll('input').length === 4, 'actual catalog');
  selector.click();
  el('resolve-library').click();
  await wait('library plan', () => !el('resolve-library').disabled);
  check(!el('plan-editor').hidden && el('saved-count').textContent.includes('1 ') &&
        el('resources-list').innerText.includes('m49-regions.csv'), el('status').textContent);
  const library = q('.asset-plan-row').dataset.planId;
  const checks = [];
  const inspect = async (who, state) => {
    const verify = el('plan-verify'), checked = el('verification');
    check(!verify.disabled && !verify.hidden, who + ' can check saved plan');
    verify.click();
    await wait('checked library', () => !verify.disabled);
    const items = [...checked.querySelectorAll('[data-asset-check]')];
    check(items.length === 2 && items.every(row => row.dataset.assetCheck === state), checked.textContent);
    const digests = Object.fromEntries(items.map(row =>
      [row.querySelector('strong').textContent, row.textContent.match(/SHA-256 ([a-f0-9]{64})/)?.[1] || null]));
    checks.push({who, state, digests});
  };
  await inspect('alice', 'missing');
  check(el('plan-run').disabled && el('plan-add-entry').disabled &&
        !el('resources-list').querySelector('.reference-picker'), 'locked pins');
  el('resolve-capsule').click();
  await wait('capsule plan', () => !el('resolve-capsule').disabled);
  const other = [...doc.querySelectorAll('.asset-plan-row')].find(row => row.dataset.planId !== library);
  check(other && el('saved-count').textContent.includes('2 ') &&
        el('editor-title').textContent.includes(other.dataset.planId), el('status').textContent);
  const plan = other.dataset.planId;
  check(!el('verification').querySelector('li'), 'new selection');
  await inspect('alice', 'missing');
  check(doc.querySelectorAll('[data-asset-dep-view]').length === 3 && el('plan-run').disabled,
        'all frozen operators');
  await switchTo('Bob');
  await assets(0);
  check(!el('plan-capsule').value && !el('saved-rows').querySelector('button') &&
        el('verification').hidden && !el('verification').textContent, 'no shared capsule or results');
  await switchTo('Owner');
  await assets(2);
  check(!el('plan-capsule').value, 'administrator gets plans, not raw inputs');
  q('[data-plan-id="' + plan + '"] [data-asset-plan-action="edit"]').click();
  await wait('admin editor', () => !el('plan-editor').hidden && !el('plan-run').disabled);
  q('[data-asset-resource-edit="0"]').click();
  check(!el('rs-urls') && !el('rs-path').value, 'runtime link is optional and blank');
  el('rs-path').value = 'my-python.zip';
  q('[data-asset-resource-apply="0"]').click();
  q('[data-asset-resource-edit="1"]').click();
  check(!el('rs-urls') && !el('rs-path').value, 'resource link is optional and blank');
  el('rs-path').value = '../bad.csv';
  q('[data-asset-resource-apply="1"]').click();
  check(el('plan-edit-status').classList.contains('error'), 'invalid relative path');
  el('rs-path').value = '基础数据/大区.csv';
  q('[data-asset-resource-apply="1"]').click();
  const card = q('#asset-resources-list [data-resource-index="1"] .reference-picker');
  check(card && card.innerText.includes('owner / 基础数据/大区.csv'), 'administrator source');
  pick(card);
  await wait('checked file', () => !ready(card).disabled);
  check(el('plan-run').disabled && !q('#credential-dialog').open, 'not deployed during staging');
  ready(card).click();
  await wait('independent preparation', () => message(card).includes('请另行确认部署'));
  check(!el('plan-run').disabled && !q('#credential-dialog').open, 'no automatic deployment');
  await observe({probe:'prepared', path:'基础数据/大区.csv'});
  el('plan-run').click();
  await wait('human confirmation', () => q('#credential-dialog').open ||
             el('plan-edit-status').classList.contains('error'));
  check(q('#credential-dialog').open, el('plan-edit-status').textContent);
  const detail = q('#credential-detail').textContent;
  check(detail.includes('my-python.zip') && detail.includes('基础数据/大区.csv') && /SHA-256 [a-f0-9]{64}/.test(detail), 'confirm source and digest');
  q('#credential-cancel').click();
  await wait('cancel', () => !el('plan-run').disabled);
  check(el('plan-edit-status').textContent.includes('已取消部署'), 'cancelled without submission');
  await inspect('owner', 'missing');
  el('plan-run').click();
  await wait('repeat confirmation', () => q('#credential-dialog').open);
  q('#credential-input').value = 'Owner-Test-12345';
  q('#credential-confirm').click();
  const deployment = () => el('plan-edit-status').textContent;
  await wait('deployment', () => !el('plan-run').disabled);
  const task = deployment().match(/task1_[0-9a-f]{16}/)?.[0];
  check(task, deployment());
  check(!el('verification').querySelector('li'), 'deployment clears previous checks');
  await observe({revision, capsule, task, plan, library, failed});
  await inspect('owner', 'verified');
  await switchTo('Alice');
  await assets(2);
  for (const id of [plan, library]) {
    q('[data-plan-id="' + id + '"] [data-asset-plan-action="edit"]').click();
    await wait('open saved selection', () => el('editor-title').textContent.includes(id));
    check(el('plan-run').disabled && !el('resources-list').querySelector('.reference-picker'), 'verification only');
    await inspect('alice', 'verified');
  }
  q('#nav a[href="#/analysis"]').click();
  await wait('analysis again', () => !q('#page-analysis').hidden && !field('find').disabled);
  input('group', '大区'); input('value','金额');
  await click('find');
  await choose('matches',failed);
  await click('open-match');
  check(field('capsule').value === capsule, 'resume same capsule');
  await click('capsule-files');
  check(!field('file-list').textContent.includes('asset_not_found'), 'recheck installation');
  await click('run');
  const success = await result();
  check(success.run !== failed && success.capsule === capsule, 'fresh run');
  for (const kind of ['chart','report']) field('download-' + kind).click();
  await observe({...success, checks});
"""


@pytest.mark.parametrize("live_studio", [EXTRACT], indirect=True, ids=["asset-extraction"])
def test_extract_from_library_and_capsule_approve_deployment_then_recover(published, live_studio, tmp_path, record_property):
    import shutil
    import time

    from runtime_assets import runtime_path
    from operon import command_tasks
    from operon.analysis import AnalysisError, Workspace
    from operon.assets.plan import list_plans, prepare_store_plan
    from test_studio_analysis_live import verify_exports, wait_for_downloads

    observations, resume, accounts, url = live_studio
    data = tmp_path / "data"
    source = data / "workspaces/owner/基础数据/大区.csv"
    prepared = observations.get(timeout=60)
    assert prepared == {"probe": "prepared", "path": "基础数据/大区.csv"}, prepared
    assert source.stat().st_size == published["bytes"] and source.stat().st_nlink == 1
    runtime = data / "workspaces/owner/my-python.zip"
    shutil.copyfile(runtime_path(), runtime)
    assert not (data / "assets/blobs").exists() and not command_tasks.list_tasks(data)
    resume.set()
    first = observations.get(timeout=60)
    assert "task" in first, first
    deadline = time.monotonic() + 18
    while time.monotonic() < deadline:
        task = command_tasks.read(data, first["task"])
        if task and task["state"] in command_tasks.TERMINAL:
            break
        time.sleep(.05)
    assert task["state"] == "succeeded" and task["receipt_id"], task
    assert len(command_tasks.list_tasks(data)) == 1
    plans = {doc["plan_id"]: doc for doc in list_plans(data)}
    assert set(plans) == {first["plan"], first["library"]}
    assert list(plans[first["library"]]["operators"]) == ["tables@1.4.1:table.m49_region"]
    saved = plans[first["plan"]]
    assert saved["created_by"]["username"] == "alice" and saved["capsule_id"] == first["capsule"]
    assert prepare_store_plan(saved, data / "assets")["status"] == "plan_ready"
    for entry, chosen, original in zip(saved["entries"], (runtime, source), plans[first["library"]]["entries"], strict=True):
        assert entry["sources"][0]["path"] == chosen.relative_to(data / "workspaces/owner").as_posix()
        assert entry["sources"][1:] == original["sources"] and len(original["sources"]) == 2
        assert (data / "assets/blobs" / entry["sha256"]).samefile(chosen)
    workspace = Workspace(data, accounts.list(only="alice")[0])
    with pytest.raises(AnalysisError) as failure:
        workspace.result(first["capsule"], first["failed"])
    assert failure.value.code == "environment_failed" and failure.value.details["failed_step"] is None
    path = workspace.capsules / first["capsule"] / "runs" / (first["failed"] + ".json")
    failed = json.loads(path.read_bytes())["record"]
    assert failed["status"] == "failed" and not failed.get("result")
    assert failed["error"]["code"] == "environment_failed" and failed["steps"] == []
    resume.set()
    observed = observations.get(timeout=35)
    assert observed.get("rows") == [["Africa", "1", "3", "3"], ["Asia", "2", "12", "6"]], observed
    assert observed["checks"] == [
        {"who": who, "state": "missing" if i < 3 else "verified",
         "digests": {e["id"]: None if i < 3 else e["sha256"] for e in saved["entries"]}}
        for i, who in enumerate(["alice", "alice", "owner", "owner", "alice", "alice"])
    ]
    assert len(command_tasks.list_tasks(data)) == 1
    record_property("approval_checks", json.dumps(observed["checks"]))
    listing = verify_exports(tmp_path, accounts, url, observed, wait_for_downloads(tmp_path))
    capsule, = listing["capsules"]
    assert set(capsule["runs"]) == {first["failed"], observed["run"]}
    record_property("extraction", json.dumps({**first, "prepared": published, "run": observed["run"], "receipt": task["receipt_id"]}))

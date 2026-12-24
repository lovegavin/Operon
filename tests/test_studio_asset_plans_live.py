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
        "schema": "asset-plan/1",
        "source": {"type": "library", "name": "demo", "library_version": "1.2.0"},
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
  check(!panel.hidden && title.innerText.includes('demo.group') && title.innerText.includes('1.2.0'),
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


def _upload(name):
    return finalize_plan({
        "schema": "asset-plan/1",
        "source": {"type": "library", "name": name, "library_version": "1.0.0"},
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
  const pick = plan => {
    const transfer = new win.DataTransfer();
    transfer.items.add(new win.File([JSON.stringify(plan)], '表资产.json', {type:'application/json'}));
    file.files = transfer.files;
    file.dispatchEvent(new win.Event('change', {bubbles:true}));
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
  await observe({invalid, saved, duplicate, late:received.plan.plan_id});
""".replace("__FIRST__", json.dumps(_upload("first"))).replace("__SECOND__", json.dumps(_upload("second")))


@pytest.mark.parametrize("live_studio", [UPLOAD], indirect=True, ids=["asset-upload"])
def test_upload_and_delayed_response_after_login(tmp_path, live_studio, record_property):
    observed = live_studio[0].get(timeout=45)
    assert "late" in observed, observed
    plans = [load_plan(p) for p in (tmp_path / "data/asset-plans").glob("*.json")]
    assert len(plans) == 2
    assert {doc["source"]["name"] for doc in plans} == {"first", "second"}
    for doc in plans:
        assert doc["created_by"]["username"] == "alice"
        assert doc["created_by"]["account_created_at"]
        assert doc["plan_id"] in observed["saved" if doc["source"]["name"] == "first" else "late"]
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
  check(el('plan-capsule').value === capsule && el('plan-capsule').selectedOptions[0].text.includes('4 '),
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
    check(checked.querySelector('[data-asset-check="' + state + '"]'), checked.textContent);
    checks.push({who, state, digest:checked.textContent.match(/SHA-256 ([a-f0-9]{64})/)?.[1] || null});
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
  check(doc.querySelectorAll('[data-asset-dep-view]').length === 4 && el('plan-run').disabled,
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
  check(!el('rs-urls'), 'local file only');
  el('rs-path').value = '../bad.csv';
  q('[data-asset-resource-apply="0"]').click();
  check(el('plan-edit-status').classList.contains('error'), 'invalid relative path');
  el('rs-path').value = '基础数据/大区.csv';
  q('[data-asset-resource-apply="0"]').click();
  const card = q('#asset-resources-list .reference-picker');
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
  check(detail.includes('基础数据/大区.csv') && /SHA-256 [a-f0-9]{64}/.test(detail), 'confirm source and digest');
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
  for (const kind of ['groups','chart','report']) field('download-' + kind).click();
  await observe({...success, checks});
"""


@pytest.mark.parametrize("live_studio", [EXTRACT], indirect=True, ids=["asset-extraction"])
def test_extract_from_library_and_capsule_approve_deployment_then_recover(published, live_studio, tmp_path, record_property):
    import time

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
    assert list(plans[first["library"]]["operators"]) == ["table.m49_region"]
    saved = plans[first["plan"]]
    assert saved["created_by"]["username"] == "alice" and saved["capsule_id"] == first["capsule"]
    assert saved["entries"][0]["sources"][0]["path"] == "基础数据/大区.csv"
    assert prepare_store_plan(saved, data / "assets")["status"] == "plan_ready"
    assert (data / "assets/blobs" / saved["entries"][0]["sha256"]).samefile(source)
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
        {"who": who, "state": "missing" if i < 3 else "verified", "digest": None if i < 3 else published["sha256"]}
        for i, who in enumerate(["alice", "alice", "owner", "owner", "alice", "alice"])
    ]
    assert len(command_tasks.list_tasks(data)) == 1
    record_property("approval_checks", json.dumps(observed["checks"]))
    listing = verify_exports(tmp_path, accounts, url, observed, wait_for_downloads(tmp_path))
    capsule, = listing["capsules"]
    assert set(capsule["runs"]) == {first["failed"], observed["run"]}
    record_property("extraction", json.dumps({**first, "prepared": published, "run": observed["run"], "receipt": task["receipt_id"]}))

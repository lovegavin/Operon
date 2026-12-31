"""Check saved plan contents from Studio, per docs/protocol/asset-library.md."""

import hashlib
import io
import json
import zipfile

import pytest

from operonsi import command_tasks
from operonsi.assets import plan, saved
from operonsi.assets.install import install_plan
from operonsi.assets.materialize import tree_sha256
from operonsi.assets.store import AssetStore
from operonsi.libraries import deploy_assets
from test_asset_publication import _entry, _plan
from test_stage_table_file import RAW
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_stage_file_live import CHECK_VIEW
from test_table_asset_downloads import published


VIEW = CHECK_VIEW + r"""
  const card = await openPlan();
  const el = name => doc.getElementById('asset-' + name);
  const verify = el('plan-verify'), panel = el('verification');
  const row = state => panel.querySelector('[data-asset-check="' + state + '"]');
  check(verify && !verify.disabled && !verify.hidden && panel && !panel.hidden &&
        panel.getAttribute('role') === 'status', 'can verify saved plan');
  const send = win.fetch.bind(win), requests = [], changes = [];
  let intercept;
  win.fetch = async (url, options) => {
    const request = url === '/api/execute' ? JSON.parse(options.body) : {};
    if (request.command === 'analysis.verify-assets') {
      requests.push(request.args);
      check(Object.keys(request.args).sort().join() === 'content_sha256,plan_id' &&
          Object.values(request.args).every(x => /^[0-9a-f]{64}$/.test(x)), 'precise reference only');
      const reply = await send(url, options);
      return intercept ? intercept(reply) : reply;
    }
    if (request.command === 'analysis.stage-file' || options?.method === 'POST' &&
        ['/api/tasks', '/api/asset-plans/save', '/api/plans'].includes(url)) changes.push(request.command || url);
    return send(url, options);
  };
  const read = async state => {
    const before = requests.length;
    check(!verify.disabled && !verify.hidden, 'enabled');
    verify.click();
    verify.click();
    check(verify.disabled && panel.getAttribute('aria-busy') === 'true' && !panel.querySelector('li'), 'busy');
    await wait('check finished', () => !verify.disabled);
    check(requests.length === before+1 && panel.getAttribute('aria-busy') === 'false', 'one read');
    if (state) check(row(state) && panel.querySelector('time[datetime]'), state + ' ' + panel.innerText);
    else check(!panel.querySelector('li') && panel.classList.contains('error'), 'unconfirmed response');
  };
"""


LIFETIME = VIEW + r"""
  const samples = [];
  const sample = async state => {
    await read(state);
    const text = panel.innerText;
    const good = state === 'verified';
    const count = good ? 2 : state === 'missing' ? 0 : 1;
    const region = [...panel.querySelectorAll('[data-asset-check]')]
      .find(item => item.querySelector('strong').textContent === 'm49_regions');
    check(region.dataset.assetCheck === state && text.includes(count + ' / 2') &&
          good === /SHA-256 [a-f0-9]{64}/.test(region.textContent), text);
    for (const lang of ['en','zh']) {
      language(lang);
      await new Promise(resolve => setTimeout(resolve, 45));
      const label = row(state).querySelector('.asset-badge').innerText;
      check(lang === 'en' ? ['Verified','Missing','Stored content changed'].includes(label)
                          : ['已核实','缺失','登记内容已变化'].includes(label), label);
      for (const width of [320,390,540,800,1240]) {
        frame.width = width;
        const root = doc.documentElement;
        for (const item of [root, panel, row(state), verify]) {
          check(item.scrollWidth <= item.clientWidth + 1, [item.id, state, lang, width, item.scrollWidth]);
        }
        samples.push([state, lang, width, root.scrollWidth, root.clientWidth]);
      }
    }
    check(!changes.length && !q('#credential-dialog').open, 'read only');
    return text;
  };
  pick(card);
  await wait('pending local source', () => !ready(card).disabled);
  await sample('missing');
  check(card.querySelector('input').files.length === 1 && !ready(card).disabled &&
        el('plan-run').disabled, 'file retained and submission blocked');
  card.querySelector('button.ghost').click();
  await observe({probe:'before', ref:requests[0]});
  const verified = await sample('verified');
  check(verified.includes('68 字节'), verified);
  await observe({probe:'installed', verified});
  await sample('changed');
  await observe({probe:'damaged'});
  await sample('verified');
  check(requests.every(args => args.plan_id === requests[0].plan_id &&
        args.content_sha256 === requests[0].content_sha256), 'one selection');
  q('[data-asset-resource-edit]').click();
  check(verify.disabled && !row('verified'), 'editing clears the result');
  q('[data-asset-resource-cancel]').click();
  await read('verified');
  q('[data-asset-resource-edit="1"]').click();
  el('rs-path').value = 'revised.csv';
  q('[data-asset-resource-apply]').click();
  check(verify.disabled && !row('verified') && q('[data-asset-plan-action="run"]').disabled, 'unpublished edit');
  el('plan-save').click();
  await wait('saved', () => !el('plan-save').disabled);
  check(changes.join() === '/api/asset-plans/save' && !row('verified'), 'only save the change');
  await read('verified');
  await observe({samples, requests});
"""


def saved_selection(data):
    path, = (data / "asset-plans").glob("*.json")
    doc = plan.load_plan(path)
    return path, doc, {"plan_id": doc["plan_id"], "content_sha256": doc.get("content_sha256") or doc["plan_id"]}


@pytest.mark.parametrize("live_studio", [LIFETIME], indirect=True, ids=["installed"])
def test_verify_workspace_link_damage_repair_and_revision(published, live_studio, tmp_path, record_property):
    observations, resume, accounts, _ = live_studio
    data = tmp_path / "data"
    before = observations.get(timeout=45)
    assert before.get("probe") == "before", before
    path, _, original = saved_selection(data)
    assert before["ref"] == original
    assert not (data / "assets/blobs").exists()
    owner, = accounts.list(only="owner")
    source = data / "workspaces/owner" / published["name"]
    source.parent.mkdir(parents=True, exist_ok=True)
    assert not source.exists()
    from runtime_assets import runtime_path
    from operonsi.assets.inspection import reference
    source.write_bytes(RAW)
    (source.parent / "independent.zip").write_bytes(runtime_path().read_bytes())
    deploy_assets(data, plan=str(path), account=owner, expected_plan=reference(plan.load_plan(path)))
    assert source.samefile(data / "assets/blobs" / published["sha256"])
    resume.set()
    good = observations.get(timeout=45)
    assert good.get("probe") == "installed" and published["sha256"] in good["verified"], good
    source.write_bytes(b"!" + RAW[1:])
    resume.set()
    assert (damaged := observations.get(timeout=45)) == {"probe": "damaged"}, damaged
    assert source.read_bytes() == b"!" + RAW[1:]
    source.write_bytes(RAW)
    resume.set()
    final = observations.get(timeout=45)
    assert "samples" in final, final
    _, doc, updated = saved_selection(data)
    assert doc["entries"][1]["sources"][0]["path"] == "revised.csv"
    assert updated["plan_id"] == original["plan_id"] and updated != original
    assert final["requests"] == [original] * 5 + [updated]
    assert len(final["samples"]) == 40 and not command_tasks.list_tasks(data)
    assert not (source.parent / "revised.csv").exists()
    record_property("saved_checks", json.dumps(final))


RACES = VIEW + r"""
  const deferred = () => {
    let resolve, arrived, sent;
    intercept = async reply => {
      await reply.clone().json();
      arrived = true;
      await new Promise(done => { resolve = done; });
      sent = true;
      return reply;
    };
    return {
      hold: async () => {
        verify.click();
        await wait('delayed response', () => arrived);
        intercept = null;
      },
      release: async () => {
        resolve();
        await wait('delivered', () => sent);
        await new Promise(done => setTimeout(done, 150));
      }
    };
  };
  const old = deferred();
  await old.hold();
  el('editor-close').click();
  check(panel.hidden && !panel.textContent && el('plan-editor').hidden, 'closed');
  q('[data-asset-plan-action="edit"]').click();
  await wait('reopened', () => !el('plan-editor').hidden);
  await old.release();
  check(!panel.querySelector('li') && !verify.disabled, 'reopen discards old selection');
  await read('missing');
  await observe({probe:'update'});
  el('saved-refresh').click();
  await wait('new digest', () => el('saved-status').textContent.includes('已读取'));
  check(verify.disabled && !panel.querySelector('li') && panel.textContent.includes('重新打开') &&
        el('plan-save').disabled && el('plan-run').disabled, 'stale selection');
  q('[data-asset-plan-action="edit"]').click();
  await wait('current version', () => !verify.disabled && el('resources-list').innerText.includes('other.csv'));
  await read('missing');
  const signedOut = deferred();
  await signedOut.hold();
  await logout();
  win.location.hash = '#/analysis';
  await login('Bob');
  await signedOut.release();
  q('#nav a[href="#/assets"]').click();
  await wait('another account', () => el('saved-count').textContent.includes('0 '));
  check(panel.hidden && !panel.textContent && verify.hidden && !el('saved-rows').querySelector('button') &&
        !doc.body.textContent.includes(requests[0].plan_id), 'late result not visible after logout');
  await observe({requests, changes});
"""


@pytest.mark.parametrize("live_studio", [RACES], indirect=True, ids=["races"])
def test_late_reply_close_refresh_and_logout(published, live_studio, tmp_path, record_property):
    observations, resume, accounts, _ = live_studio
    before = observations.get(timeout=45)
    assert before == {"probe": "update"}, before
    data = tmp_path / "data"
    _, doc, original = saved_selection(data)
    owner, = accounts.list(only="owner")
    access = saved.PlanAccess(accounts, owner, saved.local_identity(tmp_path, data))
    doc["entries"][1]["sources"][0]["path"] = "other.csv"
    saved.save_plan(data, doc, access)
    _, _, current = saved_selection(data)
    assert original != current
    resume.set()
    seen = observations.get(timeout=45)
    assert seen == {"requests": [original, original, current, current], "changes": []}, seen
    record_property("verification_epoch", json.dumps(seen))


REPLIES = VIEW + r"""
  const invalid = [
    v => {v.content_sha256 = 'f'.repeat(64);},
    v => {v.plan_id = 'e'.repeat(64);},
    v => {v.entry_count = 1;},
    v => {v.verified_count = 0;},
    v => {v.entries = [];},
    v => {v.entries[1].platform = 'win-x64';},
    v => {v.entries[1].state = 'installed';},
    v => {v.entries[1].bytes++;},
    v => {v.entries[1].sha256 = 'b'.repeat(64);},
    v => {v.entries[1].sha256 = [v.entries[1].sha256];},
    v => {v.entries[1].artifact_type = 'tree';},
    v => {v.entries[1].recorded_source_bytes = 12;},
    v => {v.entries[1].state = 'changed'; v.verified_count = 0;},
  ];
  language('en');
  const original = '__DIGEST__';
  for (const mutate of invalid) {
    intercept = async reply => {
      const body = await reply.json(), v = body.result;
      Object.assign(v.entries[1], {state:'verified', artifact_type:'file', bytes:68, sha256:original});
      v.verified_count = 1;
      mutate(v);
      return new win.Response(JSON.stringify(body));
    };
    await read(null);
    check(!panel.innerText.includes('SHA-256') && panel.innerText.includes('try again'), panel.innerText);
  }
  intercept = () => new win.Response('{"ok":');
  await read(null);
  intercept = null;
  await read('missing');
  await observe({rejected:invalid.length+1, reads:requests.length, changes});
""".replace("__DIGEST__", hashlib.sha256(RAW).hexdigest())


@pytest.mark.parametrize("live_studio", [REPLIES], indirect=True, ids=["mismatches"])
def test_refuse_different_or_incomplete_reports(published, live_studio, record_property):
    seen = live_studio[0].get(timeout=45)
    assert seen == {"rejected": 14, "reads": 15, "changes": []}, seen
    record_property("verification_denials", json.dumps(seen))


@pytest.fixture
def mixed_assets(tmp_path):
    raw = b"city,amount\nA,3\n"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("member.csv", raw)
    zipped = tmp_path / "source.zip"
    zipped.write_bytes(archive.getvalue())
    packed = {**_entry("bundle", archive.getvalue()), "unpack": "zip",
              "sources": [{"kind": "local", "path": str(zipped)}]}
    entries = [packed]
    for platform in ("linux-x64", "win-x64"):
        entry, = _plan(tmp_path / platform, "rows", raw)["entries"]
        entries.append({**entry, "platform": platform})
    doc = {"schema": "asset-plan", "source": {"type": "library", "name": "tables-test"},
           "created_by": {"username": "alice"}, "entries": entries}
    data = tmp_path / "data"
    store = AssetStore(data / "assets")
    install_plan(plan.finalize_plan(doc), store.root, mode="copy")
    zipped.unlink()
    for source in [entries[-1], *entries[-1]["sources"]]:
        del source["sha256"]
    plan.publish_plan(data, plan.finalize_plan(doc))
    return {"archive": packed["sha256"], "tree": tree_sha256(store.entry_path(packed)),
            "file": entries[1]["sha256"], "bytes": len(raw), "packed": packed["size"]}


MIXED = r"""
  const q = s => doc.querySelector(s);
  q('#nav a[href="#/assets"]').click();
  await wait('plan', () => q('[data-asset-plan-action="edit"]'));
  q('[data-asset-plan-action="edit"]').click();
  await wait('editor', () => !q('#asset-plan-editor').hidden);
  const verify = q('#asset-plan-verify'), panel = q('#asset-verification');
  check(verify && !verify.disabled && !verify.hidden && q('#asset-plan-run').disabled, 'ordinary user');
  verify.click();
  await wait('checks', () => !verify.disabled);
  check(panel.querySelectorAll('[data-asset-check="verified"]').length === 2 &&
        panel.querySelector('[data-asset-check="unconfirmed"]'), panel.innerText);
  const zh = panel.innerText;
  q('#lang').value = 'en';
  q('#lang').dispatchEvent(new Event('change', {bubbles:true}));
  const en = panel.innerText;
  await observe({zh, en});
"""


@pytest.mark.parametrize("live_studio", [MIXED], indirect=True, ids=["archive"])
def test_archive_and_installed_tree_with_distinct_platforms(mixed_assets, live_studio, record_property):
    seen = live_studio[0].get(timeout=45)
    assert "en" in seen, seen
    for key in ("archive", "tree", "file"):
        assert mixed_assets[key] in seen["en"] and mixed_assets[key] in seen["zh"]
    assert mixed_assets["archive"] != mixed_assets["tree"]
    assert all(word in seen["zh"] for word in ["缺少预期摘要", "已安装目录", "安装时记录的原包", "2 / 3"])
    assert all(word in seen["en"] for word in ["Installed tree", "Source recorded at installation",
                                                "No expected digest", "2 of 3", "win-x64", "linux-x64",
                                                f"{mixed_assets['bytes']} bytes", f"{mixed_assets['packed']} bytes"])
    record_property("archive_check", json.dumps(seen, ensure_ascii=False))


OUTDATED = VIEW + r"""
  await read('missing');
  const before = requests[0];
  const draft = 'pending-change.csv';
  q('[data-asset-resource-edit]').click();
  el('rs-path').value = draft;
  await observe({probe:'draft', before});
  el('saved-refresh').click();
  await wait('removed', () => el('saved-count').textContent.includes('0 '));
  language('en');
  check(el('rs-path').value === draft && el('plan-run').disabled && el('plan-save').disabled && verify.disabled &&
        !panel.querySelector('li') && panel.innerText.includes('reopen'), 'keep unpublished changes');
  q('[data-asset-resource-apply]').click();
  el('plan-run').click();
  verify.click();
  el('plan-save').click();
  check(!q('#credential-dialog').open, 'no stale submission');
  await observe({reads:requests.length, changes});
"""


@pytest.mark.parametrize("live_studio", [OUTDATED], indirect=True, ids=["removed"])
def test_refresh_keeps_unsaved_changes_after_removal(published, live_studio, tmp_path):
    observations, resume, accounts, _ = live_studio
    seen = observations.get(timeout=45)
    assert seen.get("probe") == "draft", seen
    owner, = accounts.list(only="owner")
    data = tmp_path / "data"
    access = saved.PlanAccess(accounts, owner, saved.local_identity(tmp_path, data))
    assert saved.delete_plan(data, seen["before"]["plan_id"], access) == 1
    resume.set()
    assert (after := observations.get(timeout=45)) == {"reads": 1, "changes": []}, after
    assert not plan.list_plans(data)


@pytest.fixture
def empty_and_resolved(tmp_path):
    from test_asset_resolver_plan_v0 import _resolved_plan

    from test_asset_document_identity import _archived
    from test_asset_resolver_plan_v0 import _resource_plan

    legacy, sample = _resolved_plan(tmp_path)
    prior = _archived({**_resource_plan(sample), "created_by": {"username": "alice"}})
    folder = tmp_path / "data" / "asset-plans"
    folder.mkdir(exist_ok=True)
    (folder / (prior["plan_id"] + ".json")).write_text(json.dumps(prior), encoding="utf-8")
    empty = plan.finalize_plan({
        "schema": "asset-plan", "source": {"type": "library", "name": "empty"},
        "created_by": {"username": "alice"}, "entries": [],
    })
    plan.publish_plan(tmp_path / "data", empty)
    return [legacy["plan_id"], prior["plan_id"], empty["plan_id"]]


UNSUPPORTED = r"""
  const q = s => doc.querySelector(s);
  q('#nav a[href="#/assets"]').click();
  await wait('saved plans', () => doc.querySelectorAll('[data-asset-plan-action="edit"]').length === 3);
  const verify = q('#asset-plan-verify'), panel = q('#asset-verification'), ids = [];
  const send = doc.defaultView.fetch.bind(doc.defaultView);
  let reads = 0;
  doc.defaultView.fetch = (url, options) => {
    if (url === '/api/execute' && JSON.parse(options.body).command === 'analysis.verify-assets') reads++;
    return send(url, options);
  };
  for (const kind of ["legacy", "archive", "empty"]) {
    const old = kind !== "empty";
    const action = [...doc.querySelectorAll('[data-asset-plan-action="edit"]')].find(
      b => kind === "legacy" ? b.dataset.planId.startsWith('asp1_') :
           !b.dataset.planId.startsWith('asp1_') && b.textContent.includes('查看') === old);
    check(action, kind);
    action.click();
    ids.push(action.dataset.planId);
    await wait('editor', () => q('#asset-editor-title').textContent.includes(action.dataset.planId));
    check(verify.hidden && verify.disabled && !panel.querySelector('li'), 'no installed claim');
    if (old) {
      const row = action.closest('.asset-plan-row');
      check(action.textContent.includes('查看') && !action.disabled, 'view historical record');
      check(row.querySelector('[data-asset-plan-action="delete"]').disabled &&
            row.querySelector('[data-asset-plan-action="run"]').disabled, 'history has no mutation actions');
      check(q('#asset-plan-save').disabled && q('#asset-plan-add-entry').disabled &&
            q('#asset-plan-run').hidden && !q('[data-asset-resource-edit]'), 'historical viewer is read-only');
    }
    check(old ? panel.innerText.includes('不支持') : panel.hidden && !panel.textContent, 'explanation');
    verify.click();
  }
  await observe({ids, reads});
"""


@pytest.mark.parametrize("live_studio", [UNSUPPORTED], indirect=True, ids=["empty"])
def test_no_claim_for_empty_or_unsupported_plan(empty_and_resolved, live_studio, record_property):
    seen = live_studio[0].get(timeout=45)
    assert seen == {"ids": empty_and_resolved, "reads": 0}, seen
    record_property("history_browser", json.dumps(seen))

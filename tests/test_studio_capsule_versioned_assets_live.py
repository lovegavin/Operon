"""Studio inspection of frozen references per docs/protocol/asset-plan.md."""

import hashlib
import json
import time

import pytest

from operonsi.assets import plan
from test_capsule_versioned_assets import NEW, OLD, _frozen_versions
from test_studio_analysis_live import live_studio, studio_chrome


INSPECT = r"""
  await observe({probe:true});
  const q = selector => doc.querySelector(selector);
  const el = name => doc.getElementById('asset-' + name);
  q('#nav a[href="#/assets"]').click();
  await wait('my frozen graph', () => el('plan-capsule').value && !el('resolve-capsule').disabled &&
     el('saved-count').textContent.includes('0 '));
  el('resolve-capsule').click();
  const rows = () => [...doc.querySelectorAll('.asset-dep-row')];
  await wait('read frozen assets', () => !el('resolve-capsule').disabled && rows().length === 3);
  check(el('plan-run').disabled && !el('plan-editor').hidden, 'ordinary account');
  const query = el('dep-filter'), version = el('dep-version-filter');
  query.value = 'count';
  query.dispatchEvent(new Event('input', {bubbles:true}));
  check(rows().length === 2, 'two distinct versions');
  const seen = [];
  for (const value of ['2.0.0','3.0.0']) {
    const option = [...version.options].find(item => item.value === 'sample-sales@' + value);
    check(option && !option.text.includes('tables'), 'capsule should not be attributed to tables');
    version.value = option.value;
    version.dispatchEvent(new Event('change', {bubbles:true}));
    check(rows().length === 1 && el('dep-editor').hidden, 'filter resets stale references');
    const row = rows()[0];
    row.querySelector('[data-asset-dep-view]').click();
    const title = el('dep-editor-title').textContent;
    check(title.includes(value) && !title.includes('tables'), 'frozen library release');
    seen.push({name:row.querySelector('.asset-dep-id').textContent, version:value,
               references:[...el('dep-editor-selector').querySelectorAll('li')].map(item => item.textContent)});
  }
  version.value = '';
  version.dispatchEvent(new Event('change', {bubbles:true}));
  query.value = 'sample-sales@2.0.0:count';
  query.dispatchEvent(new Event('input', {bubbles:true}));
  check(rows().length === 1 && rows()[0].innerText.includes('2.0.0'), 'exact implementation key');
  await observe({seen, capsule:el('plan-capsule').value});
"""


@pytest.mark.parametrize("live_studio", [INSPECT], indirect=True, ids=["frozen-implementations"])
def test_studio_filters_each_implementation_with_its_own_assets(live_studio, tmp_path, record_property):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=40) == {"probe": True}
    alice, = accounts.list(only="alice")
    ws, capsule = _frozen_versions(tmp_path, alice)
    resume.set()
    observed = observations.get(timeout=45)
    assert observed.get("capsule") == capsule, observed
    document, = plan.list_plans(ws.data)
    assert observed["seen"] == [{"name": "count", "version": document["source"]["implementations"][key]["library_version"],
                                 "references": document["operators"][key]} for key in (OLD, NEW)]
    record_property("studio_frozen_versions", json.dumps(observed))


ORIGINAL_PLAN = r"""
  await observe({probe:'start'});
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const el = name => doc.getElementById('asset-' + name);
  const link = el('original-download'), resolve = el('resolve-capsule'), picker = el('plan-capsule');
  const choose = (input, value) => {
    input.value = value;
    input.dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const assets = async count => {
    q('#nav a[href="#/assets"]').click();
    await wait('assets', () => !q('#page-assets').hidden && el('saved-count').textContent &&
      picker.options.length === count && picker.value && !resolve.disabled);
  };
  const extract = async () => {
    check(!resolve.disabled, 'extract available');
    resolve.click();
    await wait('resolution', () => !resolve.disabled);
  };
  const clear = () => link.hidden && !link.hasAttribute('href');
  const revoked = async url => fetch(url).then(() => false, () => true);
"""


DOWNLOAD_ORIGINAL = ORIGINAL_PLAN + r"""
  await assets(1);
  const capsule = picker.value;
  await extract();
  check(link.getClientRects().length && link.download === 'asset-plan.json' &&
        el('copy-note').textContent.includes('本地副本') && el('plan-edit-summary').textContent.includes(capsule),
        'copy and frozen original ' + el('status').textContent);
  const id = q('.asset-plan-row').dataset.planId, first = link.href;
  const resource = name => [...el('resources-list').querySelectorAll('[data-resource-index]')]
    .find(row => row.querySelector('.asset-resource-id')?.textContent === name);
  const prices = resource('prices');
  check(prices.innerText.includes('备用/prices.csv') &&
        prices.innerText.includes('https://example.invalid/prices.csv'), 'mixed sources are visible');
  prices.querySelector('[data-asset-resource-edit]').click();
  check(el('rs-path').value === '备用/prices.csv' && !el('rs-urls'), 'only the local path can change');
  el('rs-path').value = 'cancel.csv';
  q('[data-asset-resource-cancel]').click();
  check(resource('prices').innerText.includes('备用/prices.csv') &&
        resource('prices').innerText.includes('https://example.invalid/prices.csv'), 'cancel preserves both sources');
  await observe({probe:'copy', capsule, id});
  await extract();
  check(!clear() && await revoked(first) && el('copy-note').textContent.includes('已保留'),
        'preserve local path within mixed sources ' + el('status').textContent);
  resource('regions').querySelector('[data-asset-resource-edit]').click();
  check(el('rs-path').value === '现有/regions.csv', 'original local path');
  el('rs-path').value = '本地/地区.csv';
  q('[data-asset-resource-apply]').click();
  el('plan-save').click();
  await wait('saved local copy', () => !el('plan-save').disabled);
  check(!el('plan-edit-status').classList.contains('error'), el('plan-edit-status').textContent);
  await extract();
  check(el('editor-title').textContent.includes(id) && el('resources-list').textContent.includes('本地/地区.csv') &&
        el('status').textContent.includes('保留') && !el('result').textContent &&
        el('original').innerText.includes('副本') && link.textContent.includes('原件'), 'show edited copy');
  choose(q('#lang'), 'en');
  check(el('copy-note').textContent.includes('Local edits were kept') && link.innerText.includes('original') &&
        el('status').textContent.includes('Kept local edits'), 'English copy notice');
  const url = link.href;
  link.click();
  await observe({downloading:true, capsule, id});
  q('#nav a[href="#/analysis"]').click();
  await wait('leave assets', () => q('#page-assets').hidden);
  check(clear() && await revoked(url), 'leaving assets clears original');
  await observe({done:true});
"""


@pytest.mark.parametrize("live_studio", [DOWNLOAD_ORIGINAL], indirect=True, ids=["download-original"])
def test_download_frozen_plan_and_preserve_local_paths(live_studio, tmp_path, monkeypatch, record_property):
    import sales_library
    from operonsi.analysis import Workspace
    from operonsi.assets import saved
    from test_frozen_asset_plan import _sales

    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=40) == {"probe": "start"}
    user, = accounts.list(only="alice")
    ws = Workspace(tmp_path / "data", user)
    original_entry = sales_library._entry

    def with_alternate(name, url):
        entry = original_entry(name, url)
        if name == "prices":
            entry["sources"].append({"kind": "local", "mode": "link", "path": "备用/prices.csv"})
        return entry

    with monkeypatch.context() as patch:
        patch.setattr(sales_library, "_entry", with_alternate)
        path = _sales(tmp_path, ws)
    before = path.read_bytes()
    bundle = json.loads(before)
    capsule = bundle["capsule_id"]
    raw = bundle["files"]["asset-plan.json"].encode("utf-8")
    assert "现有/regions.csv" in raw.decode()
    resume.set()
    first = observations.get(timeout=45)
    assert first.get("probe") == "copy" and first.get("capsule") == capsule, first
    copy, = plan.list_plans(ws.data)
    assert copy["plan_id"] == first["id"] and copy["entries"] == json.loads(raw)["entries"]
    mirror, local = copy["entries"][0]["sources"]
    assert mirror["kind"] == "https" and local["mode"] == "hardlink"
    local["path"] = "备用/本地价格.csv"
    access = saved.PlanAccess(accounts, user, saved.local_identity(tmp_path, ws.data))
    saved.save_plan(ws.data, copy, access)
    resume.set()
    download = observations.get(timeout=45)
    assert download == {"downloading": True, "capsule": capsule, "id": first["id"]}, download
    file = tmp_path / "Downloads/asset-plan.json"
    deadline = time.monotonic() + 10
    while not file.is_file() and time.monotonic() < deadline:
        time.sleep(.05)
    assert file.read_bytes() == raw
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    assert digest == bundle["manifest"]["asset-plan.json"] and path.read_bytes() == before
    edited, = plan.list_plans(ws.data)
    assert edited["plan_id"] == first["id"] and edited["entries"][0]["sources"] == [mirror, local]
    assert edited["entries"][1]["sources"][0]["path"] == "本地/地区.csv"
    resume.set()
    assert (done := observations.get(timeout=30)) == {"done": True}, done
    record_property("studio_original", json.dumps({**first, "download_sha256": digest, "bytes": len(raw),
                    "copy_sha256": edited["content_sha256"], "sources": edited["entries"],
                    "bundle_unchanged": True, "url_revoked": True}, ensure_ascii=False))


LATE_ORIGINAL = ORIGINAL_PLAN + r"""
  await save();
  await click('build');
  const other = field('capsule').value;
  await assets(2);
  const capsule = Array.from(picker.options, row => row.value).find(id => id !== other);
  check(other && capsule, 'two real capsules');
  choose(picker, capsule);
  const send = win.fetch.bind(win);
  let change, hold, released;
  win.fetch = async (url, init) => {
    const reply = await send(url, init);
    if (url !== '/api/execute' || JSON.parse(init.body).command !== 'asset.resolve') return reply;
    const payload = await reply.json();
    if (change) await change(payload.result);
    if (hold) {
      hold = false;
      await new Promise(resolve => { released = resolve; });
    }
    return new win.Response(JSON.stringify(payload));
  };
  const delay = async () => {
    released = null;
    hold = true;
    resolve.click();
    await wait('response held', () => released);
    return async () => {
      released();
      await new Promise(done => win.requestAnimationFrame(() => win.requestAnimationFrame(done)));
    };
  };
  const late = await delay();
  choose(picker, other);
  choose(picker, capsule);
  await extract();
  const current = link.href;
  await late();
  check(!clear() && current === link.href && !resolve.disabled, 'late response cannot replace current URL');
  choose(picker, other);
  check(clear() && await revoked(current), 'switch clears original');
  choose(picker, capsule);
  el('editor-close').click();
  const rejected = [];
  for (const [problem, alter] of Object.entries({
    capsule: result => result.plan.capsule_id = other,
    owner: result => result.plan.created_by.username = 'bob',
    digest: result => result.frozen_asset_plan.sha256 = '0'.repeat(64),
    plan: result => result.plan.entries[0].sha256 = '0'.repeat(64),
    path: result => { result.local_edits = true; result.plan.entries[0].sources[0].path = '../other.csv'; },
    edits: result => result.local_edits = true,
    content: async result => {
      const original = result.frozen_asset_plan, parsed = JSON.parse(original.content);
      parsed.bytes_total++;
      original.content = JSON.stringify(parsed);
      const digest = await win.crypto.subtle.digest('SHA-256', new TextEncoder().encode(original.content));
      original.sha256 = Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2,'0')).join('');
    }
  })) {
    change = alter;
    await extract();
    check(clear() && el('original').hidden && el('plan-editor').hidden && el('status').classList.contains('error') &&
          el('status').textContent.includes('核对') && !el('result').textContent, 'reject ' + problem);
    rejected.push(problem);
  }
  change = null;
  Object.defineProperty(win.crypto, 'subtle', {value:undefined, configurable:true});
  await extract();
  check(clear() && !el('plan-editor').hidden && !el('plan-save').disabled &&
        el('copy-note').textContent.includes('下载已停用'), 'no unchecked downloads');
  delete win.crypto.subtle;
  el('editor-close').click();
  const previous = await delay();
  await logout();
  win.location.hash = '#/analysis';
  await login('Alice');
  await assets(2);
  choose(picker, capsule);
  await previous();
  check(clear() && el('plan-editor').hidden && !el('status').textContent && !resolve.disabled,
        'same account, different session');
  await extract();
  const active = link.href;
  check(!clear(), 'new session can extract');
  await logout();
  check(clear() && !el('copy-note').textContent && await revoked(active), 'logout clears original');
  await observe({capsule, other, rejected, relogin:true});
"""


@pytest.mark.parametrize("live_studio", [LATE_ORIGINAL], indirect=True, ids=["late-original"])
def test_reject_unverified_or_late_original(live_studio, tmp_path, record_property):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=40) == {"probe": "start"}
    alice, = accounts.list(only="alice")
    ws, capsule = _frozen_versions(tmp_path, alice)
    resume.set()
    observed = observations.get(timeout=60)
    assert observed.get("capsule") == capsule and observed["other"] != capsule and observed["relogin"], observed
    assert observed["rejected"] == ["capsule", "owner", "digest", "plan", "path", "edits", "content"]
    assert not list((tmp_path / "Downloads").iterdir())
    copy, = plan.list_plans(ws.data)
    assert copy["capsule_id"] == capsule and copy["created_by"]["username"] == "alice"
    record_property("studio_original_rejections", json.dumps(observed))

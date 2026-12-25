"""Read-only download inspection in Studio. See docs/protocol/asset-library.md."""

import json
from pathlib import Path

import pytest

from operon.assets.plan import finalize_plan
from operon.libraries import fetch_library_assets, install_library, verify_library_assets
from operon.libraries.package import build_library_wheel
from test_asset_install_cli import local_mirror
from test_libraries_v0 import _make_source, _manifest
from test_library_acquisition import _entry
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_asset_plans_live import saved_library


def download_owner(live_studio):
    observations, _, accounts, _ = live_studio
    assert observations.get(timeout=40) == {"probe": "downloads"}
    actor, = accounts.list(only="alice")
    return actor


@pytest.fixture
def downloads(tmp_path, local_mirror, live_studio):
    actor = download_owner(live_studio)
    mirror, data, calls = local_mirror
    root = tmp_path / "data"
    entries = []
    name = "sample-prices"
    for number in range(1, 10):
        path = f"/prices-{number}.csv"
        data[path] = f"item,price\nlocal,{number}\n".encode()
        entries.append(_entry(f"price{number}", (path, data[path]), base=mirror))
    operator, = _manifest(name)["operators"]
    for entry in entries:
        item, = entry["sources"]
        identifier = entry["id"]
        operator["assets"].append({
            "id": identifier, "kind": "file", "mount": item["url"].rsplit("/", 1)[1], "required": True,
            "selector": {"sha256": item["sha256"], "min_bytes": item["size"], "max_bytes": item["size"],
                         "media_type": "text/csv"},
        })
        operator["environment"].append(identifier)
    plan = finalize_plan({"schema": "asset-plan", "source": {"type": "library", "library_id": name,
                                                                 "library_version": "1.0.0"},
                          "entries": entries, "operators": {
                              operator["id"]: [item["id"] + "@any@1" for item in entries]}})
    source = _make_source(tmp_path / "source", name, operators=[operator])
    (source / "asset-plan.json").write_text(json.dumps(plan), encoding="utf-8")
    install_library(root, Path(build_library_wheel(source)))
    fetched = fetch_library_assets(root, library=name, account=actor)
    dest = Path(fetched["dest"])
    assert fetched["verified"] and sorted(calls) == sorted(data)
    report = verify_library_assets(root, library=name, account=actor)
    assert report["plan_id"] == fetched["plan_id"] and report["plan_path"] is None
    assert report["verified"] and report["files"] == report["digest_checked"] == 9
    calls.clear()
    return dest, report, calls


OPEN = r"""
  const q = selector => doc.querySelector(selector);
  const win = doc.defaultView, send = win.fetch.bind(win);
  const status = q('#fetch-status-btn'), verify = q('#verify-assets-btn');
  const folder = q('#fetch-dest'), out = q('#fetch-result'), note = q('#fetch-summary');
  const open = async () => {
    q('#nav a[href="#/assets"]').click();
    await wait('installed library list', () => q('#asset-saved-count').textContent);
    q('.asset-fetched').open = true;
  };
  await open();
"""


WAIT_FOR_DOWNLOADS = "await observe({probe: 'downloads'});" + OPEN


INSPECTION = WAIT_FOR_DOWNLOADS + r"""
  const queries = [];
  win.fetch = async (url, options) => {
    if (url === '/api/execute') {
      const request = JSON.parse(options.body);
      if (['library-installer.fetch-status', 'library-installer.verify-assets'].includes(request.command)) {
        queries.push(request);
      }
    }
    return send(url, options);
  };
  const language = code => {
    q('#lang').value = code;
    q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const read = async (n, state) => {
    const prior = queries.length;
    verify.click();
    check(verify.disabled && note.getAttribute('aria-busy') === 'true' && out.hidden, 'pending');
    verify.click();
    await wait('check complete ' + state, () => !out.hidden && !verify.disabled && out.textContent);
    check(queries.length === prior + 1 && note.getAttribute('aria-busy') === 'false', 'one request');
    check(note.classList.contains('success') === (state === 'ok'), 'verified files only');
    q('#fetch-raw').open = true;
    const result = JSON.parse(out.textContent);
    const details = q('#fetch-files'), filter = q('#fetch-filter'), problems = q('#fetch-problems');
    const listed = () => [...doc.querySelectorAll('#fetch-rows li')];
    check(!details.hidden && !details.open && !filter.value && !problems.checked && !listed().length, 'new file list');
    details.open = true;
    await wait('all nine file details', () => listed().length === 9);
    check(!listed()[0].querySelector('.error') && listed()[8].innerText.includes(result.results[8].sha256), 'digest');
    if (result.results[8].observed_sha256) {
      check(listed()[8].innerText.includes(result.results[8].observed_sha256), 'observed');
    }
    filter.value = 'PRICES-9';
    filter.dispatchEvent(new win.Event('input', {bubbles:true}));
    check(listed().length === 1 && listed()[0].innerText.includes('price9'), 'filter');
    filter.value = '';
    problems.click();
    check(listed().length === Number(state !== 'ok'), 'only problems');
    check(result.verified === (state === 'ok') && result.digest_checked === n, 'full check');
    check(!('digest-limit' in queries.at(-1).args), 'full digest coverage');
    check(result.files === 9 && result.results[8].id === 'price9' &&
          result.results[8].status === state, 'final file');
    for (const lang of ['zh','en']) {
      language(lang);
      await wait('read status', () => note.textContent.includes(lang === 'zh' ? '摘要' : 'digest'));
      check(note.textContent.includes(n+' / 9'), note.textContent);
      if (state !== 'ok') {
        check(note.textContent.includes(lang === 'zh' ? '摘要相符 8 / 9' : 'Matching digests for 8 / 9'), note.textContent);
      }
      check(note.classList.contains('error') === (state !== 'ok'), state);
      check(q('#fetch-tally').innerText.includes(lang === 'zh' ? '显示' : 'Showing'), 'translated tally');
      check(q('#fetch-files summary').innerText === (lang === 'zh' ? '逐件核验明细' : 'File verification details'), lang);
      check(problems.checked, 'kept filter when translating');
      if (state !== 'ok') {
        check(note.innerText.includes('price9') && note.innerText.includes('prices-9.csv'), note.innerText);
      }
      win.frameElement.width = 320;
      const page = doc.documentElement;
      check(page.scrollWidth <= page.clientWidth+1, 'width ' + page.scrollWidth);
    }
    await observe({probe:state, count:n, verified:result.verified, id:result.results[8].id,
                   bytes:result.results[8].bytes, sha256:result.results[8].observed_sha256});
  };
  await read(9,'ok');
  await read(9,'digest_mismatch');
  await read(8,'missing');
  await read(9,'ok');
  status.click();
  await wait('download status', () => !out.hidden && out.textContent.includes('files_verified'));
  check(q('#fetch-files').hidden && !q('#fetch-rows').textContent && !q('#fetch-problems').checked, 'cleared files');
  const snapshot = JSON.parse(out.textContent);
  check(snapshot.files_verified === 9 && snapshot.files_expected === 9, 'status report');
  await observe({queries});
"""


@pytest.mark.parametrize("live_studio", [INSPECTION], indirect=True, ids=["all-files"])
def test_real_download_verification_across_the_eighth_file(downloads, live_studio, record_property):
    folder, report, calls = downloads
    observations, resume, _, _ = live_studio
    resume.set()
    last = folder / "price9/prices-9.csv"
    raw = last.read_bytes()
    data = []
    for state in ("ok", "digest_mismatch", "missing", "ok"):
        row = observations.get(timeout=40)
        assert row.get("probe") == state and row["id"] == "price9", row
        data.append(row)
        if len(data) == 1:
            last.write_bytes(b"X" + raw[1:])
        elif len(data) == 2:
            last.unlink()
        elif len(data) == 3:
            last.write_bytes(raw)
        resume.set()
    assert data[0] == data[3] and data[0]["sha256"] == report["results"][8]["sha256"]
    assert data[1]["sha256"] != data[0]["sha256"] and data[1]["bytes"] == data[0]["bytes"]
    assert data[2]["bytes"] is None and data[2]["sha256"] is None
    final = observations.get(timeout=30)
    assert [q["command"] for q in final.get("queries", [])] == ["library-installer.verify-assets"]*4 + [
        "library-installer.fetch-status"
    ], final
    assert all(q["args"] == {"library": "sample-prices", "version": "1.0.0"} for q in final["queries"])
    assert not calls
    record_property("download_inspection", json.dumps(data))


SESSION = WAIT_FOR_DOWNLOADS + r"""
  const go = method => method === 'status' ? status : verify;
  const change = path => {
    folder.value = path;
    folder.dispatchEvent(new win.Event('input', {bubbles:true}));
  };
  const cmd = method => 'library-installer.' + (method === 'status' ? 'fetch-status' : 'verify-assets');
  const late = pending => {
    const original = win.fetch;
    let release, ready;
    const paused = new Promise(resolve => ready = resolve);
    const gate = new Promise(resolve => release = resolve);
    win.fetch = async (url, options) => {
      const response = await send(url, options);
      if (url === '/api/execute' && JSON.parse(options.body).command === cmd(pending)) {
        win.fetch = original;
        ready(true);
        await gate;
      }
      return response;
    };
    go(pending).click();
    return {paused, release};
  };
  const cleared = msg => check(!out.textContent && !note.textContent && out.hidden && note.hidden &&
    q('#fetch-raw').hidden && q('#fetch-files').hidden && !q('#fetch-rows').textContent &&
    !q('#fetch-filter').value && !q('#fetch-tally').textContent && !q('#fetch-problems').checked, msg);
  const tick = () => new Promise(resolve => setTimeout(resolve, 150));
  const method = 'METHOD';
  change('Alice-only-history');
  go(method).click();
  await wait('history read', () => !out.hidden && out.textContent.includes('Alice-only-history'));
  if (method === 'verify') {
    q('#fetch-files').open = true;
    await wait('list before logout', () => q('#fetch-rows li'));
    q('#fetch-filter').value = 'Alice-private-filter';
    q('#fetch-problems').click();
  }
  await logout();
  cleared('logout');
  check(!folder.value && !q('.asset-fetched').open, 'private folder');
  win.location.hash = '#/analysis';
  await login('Bob');
  await open();
  const reply = late(method);
  await reply.paused;
  change('Bob-only-history');
  reply.release();
  await tick();
  cleared('late response after directory change');
  const older = late(method);
  await older.paused;
  await logout();
  win.location.hash = '#/analysis';
  await login('Owner');
  await open();
  older.release();
  await tick();
  cleared('late response after account change');
  check(!folder.value, 'no folder after switching');
  const other = method === 'status' ? 'verify' : 'status';
  const earlier = late(method);
  await earlier.paused;
  go(other).click();
  await wait('other command succeeds', () => !out.hidden &&
    out.textContent.includes(other === 'status' ? 'files_verified' : 'digest_checked'));
  const text = out.textContent;
  earlier.release();
  await tick();
  check(out.textContent === text, 'older response replaced the current result');
  await observe({settled:method});
"""


@pytest.mark.parametrize("live_studio", [SESSION.replace("METHOD", name) for name in ("status", "verify")],
                         indirect=True, ids=["download-status", "offline-check"])
def test_download_results_belong_to_the_selected_directory_and_login(downloads, live_studio, record_property):
    live_studio[1].set()
    observed = live_studio[0].get(timeout=60)
    assert observed.get("settled") in ("status", "verify"), observed
    assert not downloads[-1]
    record_property("downloader_session", observed["settled"])


ROLE_CONTROLS = r"""
  const q = selector => doc.querySelector(selector);
  const frame = document.querySelector('iframe');
  const visible = el => el && el.getClientRects().length > 0;
  const languages = ['zh','en'];
  const cases = [], posts = [];
  const win = doc.defaultView, send = win.fetch.bind(win);
  win.fetch = async (url, options) => {
    if (url === '/api/elevated' || url === '/api/tasks' && options?.method === 'POST') posts.push(url);
    return send(url, options);
  };
  const plans = async (who, privileged) => {
    q('#nav a[href="#/assets"]').click();
    await wait('saved plans for ' + who, () => q('[data-asset-plan-action="edit"]'));
    q('[data-asset-plan-action="edit"]').click();
    await wait('asset editor for ' + who, () => !q('#asset-plan-editor').hidden);
    const editRun = q('#asset-plan-run');
    for (const lang of languages) {
      q('#lang').value = lang;
      q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
      await wait('translated plan', () => doc.documentElement.lang.startsWith(lang) &&
         q('[data-asset-plan-action="edit"]'));
      const rowRun = q('[data-asset-plan-action="run"]');
      const note = q('#asset-saved-access-note').innerText;
      check(visible(editRun) === privileged, who + ' editor action');
      check(Boolean(visible(rowRun)) === privileged, who + ' row action');
      check(!editRun.disabled === privileged && (rowRun ? !rowRun.disabled === privileged : !privileged),
            who + ' deployment access');
      check(!q('#asset-plan-save').disabled && !q('#asset-plan-verify').hidden, who + ' save and verify');
      check(q('#asset-deployment').hidden !== privileged, who + ' deployment history');
      check(q('.asset-saved > p.muted:not(#asset-saved-access-note) strong') === null, 'duplicated access message');
      if (privileged) {
        check(note.includes(lang === 'zh' ? '所有账户' : 'all accounts'), note);
        check(editRun.innerText === (lang === 'zh' ? '保存并部署' : 'Save and deploy'), editRun.innerText);
        check(rowRun.innerText === (lang === 'zh' ? '部署已保存的计划' : 'Deploy saved plan'), rowRun.innerText);
      } else {
        check(note.includes(lang === 'zh' ? '自己的计划' : 'your own plans'), note);
        editRun.click();
        if (rowRun) rowRun.click();
        check(!q('#credential-dialog').open && !posts.length, 'no approval or submission');
      }
      for (const width of [320,390,1030]) {
        frame.width = width;
        const host = doc.documentElement;
        check(host.scrollWidth <= host.clientWidth+1, [who, width, lang, host.scrollWidth, host.clientWidth]);
        cases.push([who, lang, width, visible(editRun), Boolean(visible(rowRun))]);
      }
    }
    await logout();
    check(!q('#asset-saved-access-note').textContent && !q('#asset-saved-rows').textContent &&
          editRun.hidden && editRun.disabled, 'cleared permissions on logout');
    win.location.hash = '#/analysis';
  };
  await plans('alice',false);
  await observe({probe:'admin'});
  await login('Curator');
  await plans('curator',true);
  await login('Owner');
  await plans('owner',true);
  await login('Alice');
  await plans('alice',false);
  await observe({cases, posts});
"""


@pytest.mark.parametrize("live_studio", [ROLE_CONTROLS], indirect=True, ids=["roles"])
def test_plan_actions_follow_the_signed_in_role_across_languages(saved_library, live_studio, record_property):
    observations, resume, accounts, _ = live_studio
    first = observations.get(timeout=45)
    assert first == {"probe": "admin"}, first
    accounts.create("curator", "admin", password="Curator-Test-12345")
    resume.set()
    result = observations.get(timeout=65)
    assert not result.get("posts") and len(result.get("cases", [])) == 24, result
    for role, lang, width, edit, row in result["cases"]:
        assert edit == row == (role != "alice")
    record_property("plan_role_actions", json.dumps(result["cases"]))


@pytest.fixture
def versions(tmp_path, downloads, live_studio):
    actor, = live_studio[2].list(only="alice")
    root = tmp_path / "data"
    folder, report, calls = downloads
    name = "sample-prices"
    for index in range(2, 6):
        version = f"{index}.0.0"
        operator, = _manifest(name, version)["operators"]
        identifier = f"price{index}"
        raw = (folder / identifier / f"prices-{index}.csv").read_bytes()
        entry = _entry(identifier, (f"/prices-{index}.csv", raw))
        if index in (2, 3):
            # A mirror without a digest is still pinned by the operator declaration.
            entry["sources"][0].pop("sha256")
            entry["sources"][0].pop("size")
            limits = ({"min_bytes": len(raw) - 1, "max_bytes": len(raw) + 1} if index == 2
                      else {"max_bytes": len(raw) - 1})
            operator["assets"].append({
                "id": identifier, "kind": "file", "mount": f"prices-{index}.csv", "required": True,
                "selector": {"sha256": report["results"][index - 1]["sha256"], **limits},
            })
            operator["environment"].append(identifier)
        source = _make_source(tmp_path / version, name, version, operators=[operator])
        if index != 5:
            # Version 4 has a source for a file the operator never declared.
            plan = finalize_plan({"schema": "asset-plan", "source": {"type": "library", "library_id": name},
                                  "entries": [entry], "operators": {operator["id"]: [identifier + "@any@1"]}})
            (source / "asset-plan.json").write_text(json.dumps(plan), encoding="utf-8")
        install_library(root, Path(build_library_wheel(source)))
        if index in (2, 3):
            preview = fetch_library_assets(root, library=name, version=version, account=actor, dry_run=True)
            destination = Path(preview["dest"]) / identifier / f"prices-{index}.csv"
            assert destination.parent.parent != folder
            destination.parent.mkdir(parents=True)
            destination.write_bytes(raw)
    return calls


VERSIONS = WAIT_FOR_DOWNLOADS + r"""
  const select = q('#fetch-library'), raw = q('#fetch-raw');
  const selectVersion = number => {
    const option = [...select.options].find(item => item.textContent === 'sample-prices · ' + number + '.0.0');
    check(option, 'version ' + number);
    select.value = option.value;
    select.dispatchEvent(new win.Event('change', {bubbles:true}));
    check(out.hidden && !out.textContent && note.hidden && !note.textContent && !raw.open && raw.hidden, 'reset');
    check(!verify.disabled && !status.disabled, 'ready');
  };
  const english = on => {
    q('#lang').value = on ? 'en' : 'zh';
    q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const requests = [];
  let release;
  const gate = new Promise(resolve => release = resolve);
  win.fetch = async (url, options) => {
    const answer = await send(url, options);
    if (url === '/api/execute') {
      const query = JSON.parse(options.body);
      if (query.command === 'library-installer.verify-assets') {
        requests.push(query.args);
        if (requests.length === 1) await gate;
      }
    }
    return answer;
  };
  check(!select.value && verify.disabled && status.disabled, 'choose exactly one version');
  english(true);
  check(select.options[0].textContent === 'Choose a library and version', 'prompt');
  check(verify.innerText === 'Verify all files' && status.innerText === 'View download history', 'English actions');
  selectVersion(1);
  verify.click();
  await wait('pending report', () => requests.length === 1);
  selectVersion(2);
  release();
  await new Promise(resolve => setTimeout(resolve, 100));
  check(!out.textContent && !note.textContent && !verify.disabled, 'late reply');
  const checked = [];
  for (const [n, state, en, zh] of [
    [2,'ok','Verified digests for 1 / 1','摘要核验通过 1 / 1'],
    [3,'size_mismatch','Size mismatch','大小不符'],
    [4,null,'conflict','来源与文件声明不符'],
    [5,'empty','No downloaded files','没有可核验的下载文件']]) {
    selectVersion(n);
    verify.click();
    check(verify.disabled && note.getAttribute('aria-busy') === 'true', 'checking all');
    await wait('verified result', () => !verify.disabled && note.getAttribute('aria-busy') === 'false');
    check(note.classList.contains('error') === (n !== 2) && note.classList.contains('success') === (n === 2), note.innerText);
    for (const [lang, expected] of [[true, en],[false, zh]]) {
      english(lang);
      check(note.innerText.includes(expected) && select.selectedIndex === n, note.innerText);
      check(doc.documentElement.scrollWidth <= doc.documentElement.clientWidth+1, 'fit');
    }
    if (!state) {
      check(out.hidden && !out.textContent && raw.hidden, 'conflicting source');
      continue;
    }
    check(!raw.hidden && !out.hidden, 'raw report');
    raw.open = true;
    const item = JSON.parse(out.textContent);
    check(item.verified === (n === 2) && item.library_version === n+'.0.0' &&
          item.digest_checked === Number(n === 2), 'actual row');
    if (state === 'empty') check(!item.results.length && !item.link_files, 'no assets');
    else {
      const row = item.results[0];
      check(row.status === state && row.expected_bytes === null && row.max_bytes === row.bytes + (n === 2 ? 1 : -1),
            'expected size bounds');
      const details = q('#fetch-files');
      details.open = true;
      await wait('bounds visible', () => q('#fetch-rows li code'));
      const label = q('#fetch-rows li code').innerText;
      check(label.includes(n === 2 ? row.min_bytes+'–'+row.max_bytes+' B' : '≤ '+row.max_bytes+' B'), label);
    }
    checked.push([item.library_version,state,item.verified]);
  }
  await observe({requests, checked});
"""


@pytest.mark.parametrize("live_studio", [VERSIONS], indirect=True, ids=["multiple-versions"])
def test_downloads_require_an_explicit_version_and_declared_digest(versions, live_studio, record_property):
    live_studio[1].set()
    observed = live_studio[0].get(timeout=50)
    assert observed.get("requests") == [
        {"library": "sample-prices", "version": f"{n}.0.0"} for n in range(1, 6)
    ], observed
    assert observed["checked"] == [
        ["2.0.0", "ok", True], ["3.0.0", "size_mismatch", False], ["5.0.0", "empty", False]
    ]
    assert not versions
    record_property("versions", json.dumps(observed))


NO_DOWNLOADS = OPEN + r"""
  check(q('#fetch-controls').hidden && !q('#fetch-library').value, 'no installed library');
  check(status.disabled && verify.disabled && !folder.value && out.hidden && note.hidden, 'no implicit commands');
  for (const [lang, words] of [['zh','已保存的计划'],['en','saved plan']]) {
    q('#lang').value = lang;
    q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
    check(q('#fetch-hint').innerText.includes(words), 'link guidance');
  }
  await logout();
  check(!q('#fetch-hint').textContent && !q('#fetch-library').options.length, 'clear hint');
  await observe({empty:true});
"""


@pytest.mark.parametrize("live_studio", [NO_DOWNLOADS], indirect=True, ids=["no-library"])
def test_linked_files_are_checked_from_saved_plans(live_studio):
    assert live_studio[0].get(timeout=45) == {"empty": True}


INCONSISTENT = WAIT_FOR_DOWNLOADS + r"""
  const refused = [];
  let mutate = null;
  win.fetch = async (url, options) => {
    const answer = await send(url, options);
    if (url !== '/api/execute') return answer;
    const {command} = JSON.parse(options.body);
    if (!['library-installer.verify-assets','library-installer.fetch-status'].includes(command)) return answer;
    const data = await answer.json();
    if (!data.ok || !data.result || !mutate) throw Error('fixture returned no data');
    mutate(data.result, data);
    return new win.Response(JSON.stringify(data), {headers:{'Content-Type':'application/json'}});
  };
  const invalid = async (label, change, button=verify) => {
    mutate = change;
    button.click();
    await wait('settled ' + label, () => note.getAttribute('aria-busy') === 'false');
    check(!note.hidden && note.classList.contains('error') && !note.classList.contains('success') &&
        !out.textContent && out.hidden && !q('#fetch-rows').textContent && q('#fetch-files').hidden &&
        q('#fetch-raw').hidden, label);
    refused.push(label);
  };
  await invalid('wrong version', r => r.library_version = '1.0.1');
  await invalid('wrong library', r => r.library = 'another-library');
  await invalid('wrong operation', r => r.action = 'library_assets_status');
  await invalid('missing final row', r => r.results.pop());
  await invalid('missing hash', r => r.results[8].observed_sha256 = null);
  await invalid('different hash', r => r.results[8].observed_sha256 = 'e'.repeat(64));
  await invalid('repeated file', r => r.results[8] = r.results[0]);
  await invalid('bad link count', r => r.link_files = -1);
  await invalid('missing link count', r => delete r.link_files);
  await invalid('bad history link count', r => r.link_files = 0.5, status);
  await invalid('history link type', r => r.link_files = '0', status);
  await invalid('wrong file size', r => r.results[8].bytes += 1);
  await invalid('negative upper bound', r => r.results[8].max_bytes = -1);
  await invalid('string lower bound', r => r.results[8].min_bytes = '1');
  await invalid('contradictory bounds', r => r.results[8].min_bytes = r.results[8].max_bytes + 1);
  await invalid('incorrect range', r => {
    const row = r.results[8];
    row.expected_bytes = null;
    row.min_bytes = 0;
    row.max_bytes = row.bytes - 1;
  });
  await invalid('wrong total', r => r.digest_checked = 8);
  await invalid('mismatch count', r => r.counts.digest_mismatch = 1);
  await invalid('unverified bundle', r => r.verified = false);
  await invalid('wrong completion', (r, d) => d.exit_code = 4);
  await invalid('unconfirmed operation', (r, d) => d.ok = false);
  await invalid('invalid history', r => r.files_done++, status);
  await invalid('wrong coverage', r => r.files_verified++, status);
  await invalid('stale history', r => r.library_version = '2.0.0', status);
  await invalid('negative bytes', r => r.bytes_done = -1, status);
  await invalid('length checks', r => r.length_checked--);
  await invalid('expected total', r => r.bytes_expected++);
  await invalid('length count', r => r.length_expected--);
  // Exercise incomplete per-file responses without treating an invalid library as installed.
  for (const issue of ['unpinned','no_source']) {
    mutate = (r, reply) => {
      reply.exit_code = 4;
      reply.ok = r.verified = false;
      r.digest_expected--;
      r.digest_checked--;
      const row = r.results[8];
      if (issue === 'unpinned') {
        row.observed_sha256 = row.sha256 = null;
      } else {
        r.files--; r.files_total--; r.counts.ok--; r.counts.no_source++;
        r.bytes_seen -= row.bytes; r.bytes_expected -= row.expected_bytes;
        r.length_checked--; r.length_expected--;
        r.results[8] = {id:row.id,status:'no_source'};
        r.failures = [r.results[8]];
      }
    };
    verify.click();
    await wait(issue, () => !verify.disabled && !out.hidden && note.classList.contains('error'));
    for (const lang of ['zh','en']) {
      q('#lang').value = lang;
      q('#lang').dispatchEvent(new win.Event('change',{bubbles:true}));
      const label = issue === 'unpinned' ? ['未声明摘要','No declared digest'] : ['缺少下载来源','No download source'];
      check(note.innerText.includes(label[Number(lang === 'en')]) && !note.classList.contains('success'), issue);
    }
  }
  mutate = () => {};
  verify.click();
  await wait('successful retry', () => !out.hidden && note.classList.contains('success'));
  await observe({refused, retry:JSON.parse(out.textContent).digest_checked});
"""


@pytest.mark.parametrize("live_studio", [INCONSISTENT], indirect=True, ids=["inconsistent-report"])
def test_download_count_never_overrides_a_contradictory_file_report(downloads, live_studio, record_property):
    live_studio[1].set()
    observed = live_studio[0].get(timeout=55)
    assert len(set(observed.get("refused", []))) == 28 and observed["retry"] == 9, observed
    assert not downloads[-1]
    record_property("inconsistent_replies", json.dumps(observed))

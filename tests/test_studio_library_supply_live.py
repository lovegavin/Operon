"""Multi-version asset selection and approval from Studio. See docs/protocol/asset-plan.md."""

import json

import pytest

from operonsi.accounts import Accounts
from operonsi.libraries import fetch_library_assets, verify_library_assets
from sales_library import RUNTIME, asset_bytes
from scripts.build_operator_runtime import FILENAME
from test_asset_install_cli import local_mirror
from test_selected_library_assets import FILES, NAME, _install
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_fetch_inspection_live import OPEN, WAIT_FOR_DOWNLOADS, download_owner


@pytest.fixture
def two_versions(tmp_path, local_mirror):
    base, data, calls = local_mirror
    data.update({f"/{name}.csv": raw for name, raw in FILES.items() if name != "regions"})
    for version in ("1.9.0", "1.10.0"):
        _install(tmp_path, base, version=version, union=True)
    return base, calls


PICK = OPEN + r"""
  const picker = q('#asset-plan-library');
  const boxes = () => [...doc.querySelectorAll('#asset-operators input[data-asset-operator]')];
  const selectLibrary = version => {
    const option = [...picker.options].find(r => r.textContent === 'sample-sales · ' + version);
    check(option, 'separate library version ' + version + ': ' + picker.textContent);
    picker.value = option.value;
    picker.dispatchEvent(new win.Event('change',{bubbles:true}));
  };
  const loaded = async () => {
    await wait('installed operators', () => boxes().length === 3);
    const release = picker.selectedOptions[0].textContent.replace(' · ', '@');
    check(boxes().every(n => n.closest('label').textContent.includes(release)), 'library releases');
    check(boxes().every(n => !n.checked), 'fresh selection');
    check(new Set(boxes().map(n => n.value)).size === 3, 'unique operator names');
  };
  const changeLanguage = code => {
    q('#lang').value = code;
    q('#lang').dispatchEvent(new win.Event('change',{bubbles:true}));
  };
"""

MIXED = PICK + r"""
  const picks = [], tasks = [], versions = [];
  win.fetch = async (url, options) => {
    if (url === '/api/execute') {
      const req = JSON.parse(options.body);
      if (req.command === 'asset.resolve') picks.push(req.args);
      if (req.command === 'operator.list') versions.push(req.args.library_version);
    }
    if (url === '/api/tasks' && options?.method === 'POST') {
      const body = JSON.parse(options.body);
      tasks.push([body.request_id,!!body.ticket]);
    }
    return send(url, options);
  };
  selectLibrary('1.10.0');
  await loaded();
  boxes()[0].click();
  selectLibrary('1.9.0');
  await loaded();
  q('#asset-select-visible').click();
  q('#asset-resolve-library').click();
  await wait('plan from older release', () => !q('#asset-plan-editor').hidden &&
    !q('#asset-resolve-library').disabled && q('#asset-resources-list').textContent);
  check(versions.slice(-2).join() === '1.10.0,1.9.0', 'query exact versions ' + versions);
  check(picks.length === 1 && picks[0].library === 'sample-sales' && picks[0].version === '1.9.0',
    'pinned older release');
  const editor = () => q('#asset-resources-list');
  const rows = () => [...editor().querySelectorAll('[data-resource-index]')];
  check(rows().length === 4 && q('#asset-plan-run').hidden, 'ordinary account cannot deploy');
  check(q('#asset-plan-edit-summary').textContent.includes('sample-sales') &&
    q('#asset-plan-edit-summary').textContent.includes('1.9.0'), 'selected library');
  check(q('#asset-dependencies').textContent.includes('sample-sales'), 'library dependency label');
  const edits = [...editor().querySelectorAll('[data-asset-resource-edit]')];
  const editable = edits.map(node => node.closest('[data-resource-index]').textContent);
  check(edits.length === 4 && ['regions.csv', 'cpython-3.12.16', 'prices.csv', 'totals.csv'].every(name =>
    editable.some(label => label.includes(name))), 'workspace override for each source');
  for (const code of ['zh','en']) {
    changeLanguage(code);
    check(q('#asset-file-guidance').textContent.includes('HTTPS'), 'approved sources');
    for (const w of [320,390,1024]) {
      win.frameElement.width = w;
      const el = doc.documentElement;
      check(el.scrollWidth <= el.clientWidth+1, 'width ' + el.scrollWidth);
    }
  }
  const id = q('.asset-plan-row').dataset.planId;
  await logout();
  win.location.hash = '#/analysis';
  await login('Owner');
  await open();
  await wait('shared plan', () => q('[data-asset-plan-action="edit"]'));
  q('[data-asset-plan-action="edit"]').click();
  const submit = q('#asset-plan-run');
  await wait('admin editor', () => !submit.disabled && !submit.hidden && rows().length === 4);
  changeLanguage('en');
  submit.click();
  await wait('approval', () => q('#credential-dialog').open);
  const confirmation = q('#credential-detail').innerText;
  check(confirmation.includes('https://') && confirmation.includes('regions.csv') &&
    confirmation.includes('cpython-3.12.16') &&
    confirmation.includes(id) && /download/i.test(confirmation) && /hard[- ]?link/i.test(confirmation), 'sources');
  q('#credential-cancel').click();
  await wait('cancelled', () => !submit.disabled);
  check(!tasks.some(item => item[1]), 'no deployment on cancellation');
  await observe({probe:'cancelled',id});
  submit.click();
  await wait('approve', () => q('#credential-dialog').open);
  q('#credential-input').value = 'Owner-Test-12345';
  q('#credential-confirm').click();
  const reply = q('#asset-request-report');
  await wait('deployed', () => !submit.disabled &&
    ['failed', 'unknown', 'succeeded', 'interrupted'].includes(reply.dataset.state));
  check(reply.dataset.state === 'succeeded', reply.textContent + ' ' + q('#asset-plan-edit-status').textContent);
  const received = [...reply.querySelectorAll('[data-deployed="installed"] strong')].map(node => node.textContent);
  check(received.filter(text => text === 'Downloaded and installed').length === 2 &&
    received.filter(text => text === 'Linked').length === 2, 'actual methods ' + received);
  q('#asset-plan-verify').click();
  await wait('checked', () => q('#asset-verification').innerText.includes('4 of 4 verified'));
  await observe({id,picks,versions,received,approvals:tasks.filter(row=>row[1]).length});
"""


@pytest.mark.parametrize("live_studio", [MIXED], indirect=True, ids=["choose-release"])
def test_studio_approves_selected_release_and_protects_declared_sources(two_versions, live_studio, tmp_path,
                                                                      record_property):
    _, calls = two_versions
    observations, resume, _, _ = live_studio
    cancelled = observations.get(timeout=45)
    assert cancelled.get("probe") == "cancelled", cancelled
    stock = Accounts.workspace_directory(tmp_path / "data", "owner") / "现有/regions.csv"
    stock.parent.mkdir(parents=True, exist_ok=True)
    stock.write_bytes(FILES["regions"])
    runtime = stock.parents[1] / FILENAME
    runtime.write_bytes(asset_bytes(RUNTIME))
    assert not calls and not (tmp_path / "data/assets/store.json").exists()
    resume.set()
    done = observations.get(timeout=45)
    assert done.get("id") == cancelled["id"] and done["approvals"] == 1, done
    request, = done["picks"]
    assert request["library"] == NAME and request["version"] == "1.9.0" and request["save"]
    assert sorted(request["operators"].split(",")) == ["count", "empty", "total"]
    assert sorted(calls) == ["/prices.csv", "/totals.csv"]
    assert stock.read_bytes() == FILES["regions"] and stock.stat().st_nlink == 2
    assert runtime.read_bytes() == asset_bytes(RUNTIME) and runtime.stat().st_nlink == 2
    record_property("pinned_release", json.dumps({**done, "downloads": sorted(calls)}))


DIRECTORY = WAIT_FOR_DOWNLOADS + r"""
  const pick = q('#fetch-library');
  const item = [...pick.options].find(row => row.textContent === 'sample-sales · 1.9.0');
  check(item, 'download version');
  pick.value = item.value;
  pick.dispatchEvent(new win.Event('change',{bubbles:true}));
  for (const btn of [status, verify]) {
    btn.click();
    await wait('summary', () => !out.hidden && !btn.disabled);
    const result = JSON.parse(out.textContent);
    check(result.link_files === 2, 'local count');
    for (const lang of ['zh','en']) {
      q('#lang').value = lang;
      q('#lang').dispatchEvent(new win.Event('change',{bubbles:true}));
      const summary = note.textContent;
      check(summary.includes(lang === 'zh' ? '2 个本地文件' : '2 local files'), 'local scope ' + summary);
      check(summary.includes('2 / 2') && summary.includes(lang === 'zh' ? '已安装' : 'installed'), 'scope');
    }
  }
  await observe({history:true});
"""


@pytest.fixture
def staged(two_versions, tmp_path, live_studio):
    _, calls = two_versions
    root = tmp_path / "data"
    args = {"library": NAME, "version": "1.9.0", "account": download_owner(live_studio)}
    staged = fetch_library_assets(root, **args)
    assert staged["verified"] and staged["files_total"] == 2 and staged["link_files"] == 2
    assert sorted(calls) == ["/prices.csv", "/totals.csv"]
    assert verify_library_assets(root, **args)["verified"]
    calls.clear()
    return calls


@pytest.mark.parametrize("live_studio", [DIRECTORY], indirect=True, ids=["download-scope"])
def test_studio_counts_link_only_files_separately(staged, live_studio):
    live_studio[1].set()
    row = live_studio[0].get(timeout=40)
    assert row == {"history": True}, row
    assert not staged


LATE = PICK + r"""
  let release;
  const versions = [];
  win.fetch = async (url, options) => {
    const response = await send(url, options);
    if (url === '/api/execute') {
      const req = JSON.parse(options.body);
      if (req.command === 'operator.list') {
        versions.push(req.args.library_version);
        if (versions.length === 1) {
          await response.clone().arrayBuffer();
          await new Promise(done => { release = done; });
        }
      }
    }
    return response;
  };
  selectLibrary('1.9.0');
  await wait('hold older reply', () => release);
  selectLibrary('1.10.0');
  await loaded();
  selectLibrary('1.9.0');
  await loaded();
  boxes()[1].click();
  const selected = boxes()[1];
  release();
  await new Promise(resolve => setTimeout(resolve, 250));
  check(selected.isConnected && selected.checked, 'late results cleared an active selection');
  await observe({versions});
"""


@pytest.mark.parametrize("live_studio", [LATE], indirect=True, ids=["pending-choice"])
def test_reply_from_same_version_cannot_reset_a_later_selection(two_versions, live_studio):
    actual = live_studio[0].get(timeout=45)
    assert actual == {"versions": ["1.9.0", "1.10.0", "1.9.0"]}, actual
    assert not two_versions[1]


@pytest.fixture
def local_sources(tmp_path):
    from operonsi.assets.plan import finalize_plan
    from operonsi.libraries import install_library
    from library_fixtures import legacy_wheel
    from test_selected_library_assets import _source

    folder = tmp_path / "local"
    _source(folder, "https://example.invalid", separate=False, union=True)
    path = folder / "asset-plan.json"
    document = json.loads(path.read_bytes())
    for entry in document["entries"]:
        if entry["id"] != RUNTIME:
            entry["sources"] = [{"kind": "local", "path": entry["id"] + ".csv", "mode": "link"}]
    path.write_text(json.dumps(finalize_plan(document)), encoding="utf-8")
    install_library(tmp_path / "data", legacy_wheel(folder))


ONLY_LINKS = OPEN + r"""
  verify.click();
  await wait('no downloads', () => !out.hidden && !verify.disabled);
  const value = JSON.parse(out.textContent);
  check(value.link_files === 4 && value.files_total === 0 && value.verified === false, 'scope');
  check(!note.classList.contains('success') && q('#fetch-files').hidden, 'no false success');
  for (const lang of ['en','zh']) {
    q('#lang').value = lang;
    q('#lang').dispatchEvent(new win.Event('change',{bubbles:true}));
    const label = note.textContent;
    check(label.includes(lang === 'zh' ? '4 个本地文件' : '4 local files') &&
      label.includes(lang === 'zh' ? '没有可核验的下载文件' : 'No downloaded files'), label);
  }
  await observe({links:value.link_files});
"""


@pytest.mark.parametrize("live_studio", [ONLY_LINKS], indirect=True, ids=["no-downloads"])
def test_local_files_cannot_acquire_download_verified_status(local_sources, live_studio):
    row = live_studio[0].get(timeout=40)
    assert row == {"links": 4}, row

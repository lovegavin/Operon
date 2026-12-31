"""Deploy selected downloads through Studio under docs/protocol/asset-plan.md."""

import json
from pathlib import Path
import socket
from urllib.parse import urlsplit

import pytest

from operonsi import command_tasks
from operonsi.accounts import Accounts, DEPLOY_ASSETS
from operonsi.assets import blob_store
from operonsi.assets.inspection import reference, saved_match
from operonsi.libraries import fetch_library_assets, verify_library_assets
from operonsi.receipts import ReceiptStore
from sales_library import FILES, NAME, RUNTIME, asset_bytes
from scripts.build_operator_runtime import FILENAME
from test_asset_install_cli import local_mirror
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_library_supply_live import PICK, local_sources, two_versions


@pytest.fixture
def mirror_connections(monkeypatch, local_mirror):
    """Observe actual connection attempts, including failures before an HTTP request."""
    mirror = urlsplit(local_mirror[0])
    observed = []
    connect = socket.socket.connect

    def track(sock, address):
        if isinstance(address, tuple) and address[:2] == (mirror.hostname, mirror.port):
            observed.append("connect")
        return connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", track)
    return observed


SELECT = PICK + r"""
  const panel = q('#asset-offline'), use = q('#asset-offline-use'), path = q('#asset-offline-path');
  const fill = q('#asset-offline-default'), run = q('#asset-plan-run');
  const typeFolder = value => {
    path.value = value;
    path.dispatchEvent(new win.Event('input', {bubbles:true}));
  };
  const choose = async version => {
    selectLibrary(version);
    await loaded();
    boxes().find(box => box.value === 'count').click();
    q('#asset-resolve-library').click();
    await wait('saved selection', () => !q('#asset-plan-editor').hidden &&
      !q('#asset-resolve-library').disabled && q('#asset-plan-edit-summary').textContent.includes(version));
    check(doc.querySelectorAll('#asset-resources-list [data-resource-index]').length === 3, 'subset');
    return q('.asset-plan-row').dataset.planId;
  };
"""


OFFLINE = SELECT + r"""
  const id = await choose('1.9.0');
  check(panel.hidden && use.disabled && path.disabled && run.hidden, 'standard user');
  await logout();
  await observe({probe:'selected', id});
  win.location.hash = '#/analysis';
  await login('Curator');
  q('#nav a[href="#/commands"]').click();
  const command = () => q('#command-list [data-id="library-installer.fetch-assets"]');
  await wait('prefetch command', () => !q('#page-commands').hidden && command());
  command().click();
  q('#arg-library').value = 'sample-sales';
  q('#arg-version').value = '1.9.0';
  q('#arg-only').value = 'prices';
  q('#command-form').requestSubmit();
  const output = q('#command-result');
  await wait('prefetch', () => output.textContent && !output.textContent.includes('running…'));
  const prefetched = JSON.parse(output.textContent).result;
  check(prefetched?.fetched === 1 && prefetched.verified, 'prefetch failed ' + output.textContent);
  const dest = prefetched.dest;
  await open();
  const edit = () => q('[data-asset-plan-action="edit"]');
  await wait('shared plan', () => edit() && edit().dataset.planId === id);
  edit().click();
  await wait('editor', () => !panel.hidden && !run.disabled);
  check(!use.checked && path.disabled && !path.value, 'explicit choice');
  const posts = [], reads = [], widths = [];
  win.fetch = async (url, options) => {
    if (url === '/api/execute') {
      const body = JSON.parse(options.body);
      if (body.command === 'library-installer.fetch-status') reads.push(body.args);
    }
    if (url === '/api/tasks' && options.method === 'POST') {
      const {args,request_id,plan_ref,ticket} = JSON.parse(options.body);
      posts.push({args,request_id,plan_ref,signed:!!ticket});
    }
    return send(url,options);
  };
  use.click();
  typeFolder('   ');
  check(run.disabled && !fill.disabled && q('[data-asset-plan-action="run"]').disabled, 'empty folder');
  run.click();
  check(!posts.length && !q('#credential-dialog').open, 'no fallback');
  fill.click();
  await wait('exact default folder', () => !fill.disabled && path.value === dest);
  for (const code of ['en','zh']) {
    changeLanguage(code);
    check(!run.disabled && use.checked && path.value === dest, 'choice retained');
    check(run.textContent.includes(code === 'zh' ? '离线' : 'offline') &&
      panel.innerText.includes(code === 'zh' ? '绝对路径' : 'Absolute path'), 'translated choice');
    for (const width of [320,390,1024]) {
      win.frameElement.width = width;
      for (const node of [doc.documentElement,panel]) {
        check(node.scrollWidth <= node.clientWidth+1, 'width ' + width + ' ' + node.scrollWidth);
      }
      widths.push([code,width]);
    }
  }
  const challenge = async directory => {
    run.click();
    run.click();
    await wait('ticket', () => q('#credential-dialog').open);
    const review = q('#credential-detail').innerText;
    check(path.disabled && use.disabled && fill.disabled, 'locked during approval');
    check(review.includes(id) && review.includes(directory) && !review.includes('https://') &&
      review.includes('cpython-3.12.16') && review.includes('regions.csv') && review.includes('prices') && !review.includes('totals') &&
      review.includes('SHA-256') && /不会下载|No downloads/.test(review) &&
      /硬链接|hardlink/.test(review), 'review only offline sources');
  };
  await challenge(dest);
  q('#credential-cancel').click();
  await wait('cancelled', () => !run.disabled && !q('#credential-dialog').open);
  check(posts.length === 1 && !posts[0].signed && !q('#credential-detail').textContent, 'cancelled');
  await observe({probe:'cancelled', dest});
  changeLanguage('en');
  const info = q('#asset-request-report');
  const approve = async (directory, expected) => {
    typeFolder(directory);
    await challenge(directory);
    q('#credential-input').value = 'Curator-Test-12345';
    q('#credential-confirm').click();
    await wait('task', () => !run.disabled && info.dataset.state === expected);
    const [first,second] = posts.slice(-2);
    check(!first.signed && second.signed && second.request_id === first.request_id &&
      first.plan_ref.plan_id === id && second.plan_ref.plan_id === id &&
      JSON.stringify(first.args) === JSON.stringify(second.args) &&
      second.args['fetched-dir'] === directory, 'same directory in challenge and request');
    check(!info.innerText.includes(directory) && !q('#credential-detail').textContent, 'private folder');
    return second.request_id;
  };
  const failed = await approve(dest + '/missing', 'failed');
  check(info.innerText.includes('asset_source_missing'), 'missing folder');
  await observe({probe:'missing',failed});
  fill.click();
  await wait('restore folder', () => !fill.disabled && path.value === dest);
  const done = await approve(dest, 'succeeded');
  const linked = [...info.querySelectorAll('[data-deployed="installed"] strong')].map(node => node.textContent);
  check(linked.join() === 'Linked,Linked,Linked' && !info.innerText.includes('totals'), 'links only');
  q('#asset-plan-verify').click();
  await wait('verification', () => q('#asset-verification').innerText.includes('3 of 3 verified'));
  check(!q('#asset-saved-rows').textContent.includes(dest), 'private selection');
  await logout();
  check(panel.hidden && !path.value && !use.checked && !q('#command-result').textContent, 'logout clears paths');
  await observe({id,done,linked,reads,widths,posts:posts.length});
"""


@pytest.mark.parametrize("live_studio", [OFFLINE], indirect=True, ids=["offline"])
def test_studio_subset_deploys_only_selected_downloads(two_versions, live_studio, local_mirror, tmp_path,
                                                        mirror_connections, record_property):
    _, calls = two_versions
    events, resume, accounts, _ = live_studio
    data = tmp_path / "data"
    first = events.get(timeout=45)
    assert first.get("probe") == "selected", first
    _, document = saved_match(data, first["id"])
    assert document["origin"]["publisher"] == "alice" and set(document["operators"]) == {NAME + "@1.9.0:count"}
    accounts.create("curator", "admin", password="Curator-Test-12345")
    workspace = Accounts.workspace_directory(data, "curator")
    local = workspace / "现有/regions.csv"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(FILES["regions"])
    runtime = workspace / FILENAME
    runtime.write_bytes(asset_bytes(RUNTIME))
    resume.set()
    cancelled = events.get(timeout=60)
    assert cancelled.get("probe") == "cancelled", cancelled
    assert not blob_store.list_assets(data) and calls == ["/prices.csv"]
    dest = Path(cancelled["dest"])
    assert dest.is_relative_to(workspace) and not (dest / "totals").exists()
    assert mirror_connections
    mirror_connections.clear()
    calls.clear()
    local_mirror[1].clear()
    resume.set()
    missing = events.get(timeout=45)
    assert missing.get("probe") == "missing", missing
    assert not mirror_connections and not calls and not blob_store.list_assets(data)
    resume.set()
    final = events.get(timeout=45)
    assert final.get("id") == first["id"] and final["posts"] == 5, final
    assert final["reads"] == [{"library": NAME, "version": "1.9.0"}] * 2
    assert not mirror_connections and not calls and len(blob_store.list_assets(data)) == 3
    _, published = saved_match(data, first["id"])
    assert reference(published) == reference(document)
    assert json.dumps(str(dest), ensure_ascii=False)[1:-1] not in json.dumps(published, ensure_ascii=False)
    for item, source in zip(document["entries"], (dest / "prices/prices.csv", local, runtime), strict=True):
        assert (data / "assets/blobs" / item["sha256"]).samefile(source)
    receipts = {row["request_id"]: row for row in ReceiptStore(data).list() if row["command"] == DEPLOY_ASSETS}
    assert set(receipts) == {missing["failed"], final["done"]}
    assert receipts[missing["failed"]]["state"] == "failed"
    receipt = receipts[final["done"]]
    task = command_tasks.read(data, receipt["task_id"])
    assert task["state"] == receipt["state"] == "succeeded" and task["result"]["network_downloads"] == 0
    assert task["plan_ref"] == reference(document) and task["receipt_id"] == receipt["receipt_id"]
    assert receipt["executor"]["account"] == "curator" and receipt["plan_id"] == first["id"]
    record_property("studio_offline_selection", json.dumps({**final, "task_id": task["task_id"],
        "failed_receipt": receipts[missing["failed"]]["receipt_id"], "receipt": receipt["receipt_id"],
        "artifacts": receipt["artifacts"], "network_downloads": task["result"]["network_downloads"],
        "mirror_requests_after_prefetch": len(calls), "mirror_connects_after_prefetch": len(mirror_connections),
        "prefetched": ["prices"]}))


PERSONAL = "/* deploy with lost replies */" + SELECT + r"""
  await logout();
  await observe({probe:'create'});
  const enter = async () => {
    win.location.hash = '#/analysis';
    await login('Curator');
    await open();
    changeLanguage('en');
  };
  await enter();
  const id = await choose('1.9.0');
  await observe({probe:'prepared',id});
  const info = q('#asset-request-report'), request = q('#asset-request-id'), lookup = q('#asset-request-check');
  const signed = [], unsigned = [], reads = [];
  let release, hold = false;
  win.fetch = async (url, options) => {
    if (url === '/api/tasks' && options.method === 'POST') {
      const payload = JSON.parse(options.body);
      (payload.ticket ? signed : unsigned).push(payload.request_id);
      check(payload.args['fetched-dir'] === path.value, 'directory challenge');
    }
    if (url.startsWith('/api/tasks?request_id=')) reads.push(url.split('=').pop());
    const response = await send(url,options);
    if (hold && url === '/api/execute' && JSON.parse(options.body).command === 'library-installer.fetch-status') {
      await response.clone().arrayBuffer();
      await new Promise(done => { release = done; });
    }
    return response;
  };
  use.click();
  fill.click();
  await wait('personal folder', () => !run.disabled && path.value);
  const prior = path.value;
  const prompt = async () => {
    run.click();
    await wait('directory approval', () => q('#credential-dialog').open);
    const message = q('#credential-detail').innerText;
    check(message.includes(prior) && message.includes(id) && message.includes('No downloads'), 'review');
  };
  await prompt();
  q('#credential-cancel').click();
  await wait('cancelled', () => !run.disabled);
  check(!signed.length && !request.value, 'no task');
  await observe({probe:'cancelled'});
  const deploy = async method => {
    await prompt();
    q('#credential-input').value = 'Curator-Test-12345';
    q('#credential-confirm').click();
    await wait('recover after lost response', () => !run.disabled && info.dataset.state === 'succeeded');
    const observed = [...info.querySelectorAll('[data-deployed] strong')].map(el => el.innerText);
    check(observed.length === 3 && observed.every(text => text === method), 'recovered ' + method);
    const token = request.value;
    check(token === signed.at(-1) && token === unsigned.at(-1) && reads.includes(token), 'correlated');
    const before = signed.length;
    lookup.click();
    await wait('request lookup', () => info.dataset.state === 'succeeded' && !lookup.disabled);
    check(signed.length === before && request.value === token, 'lookup never redeploys');
    return token;
  };
  const first = await deploy('Linked');
  const second = await deploy('Reused');
  check(first !== second && signed.length === 2 && unsigned.length === 3, 'one submission each');
  hold = true;
  fill.click();
  await wait('hold default directory', () => release && run.disabled && !path.value);
  typeFolder('manual');
  hold = false;
  release();
  await new Promise(done => setTimeout(done,100));
  check(path.value === 'manual', 'late folder lost to manual edit');
  q('#asset-editor-close').click();
  check(!use.checked && !path.value && panel.hidden, 'editor closed');
  q('[data-asset-plan-action="edit"]').click();
  await wait('editor reopened', () => !panel.hidden && !use.disabled);
  check(!use.checked && !path.value, 'new editor');
  use.click();
  release = null;
  hold = true;
  fill.click();
  await wait('hold former directory', () => release && run.disabled);
  await logout();
  await observe({probe:'retired',first,second});
  await enter();
  hold = false;
  release();
  await new Promise(done => setTimeout(done,100));
  check(!use.checked && !path.value && !request.value && !info.textContent, 'retired account cleared');
  request.value = first;
  request.dispatchEvent(new win.Event('input', {bubbles:true}));
  lookup.click();
  await wait('cannot resume earlier identity', () => info.dataset.state === 'unknown' && !lookup.disabled);
  check(!info.textContent.includes('task1_') && !info.textContent.includes('rcp1_'), 'old task private');
  q('[data-asset-plan-action="edit"]').click();
  await wait('new administrator editor', () => !panel.hidden && !use.disabled);
  use.click();
  fill.click();
  await wait('new personal folder', () => !run.disabled && path.value);
  check(path.value !== prior, 'generation-specific directory');
  typeFolder(prior);
  run.click();
  await wait('former workspace refused', () => !run.disabled && q('#asset-plan-edit-status').classList.contains('error'));
  check(!q('#credential-dialog').open && signed.length === 2, 'no approval for previous identity');
  await observe({id,first,second,signed,lookups:reads.length,retiredDirectoryRejected:true});
"""


@pytest.mark.parametrize("live_studio", [PERSONAL], indirect=True, ids=["own-plan"])
def test_studio_offline_recovery_and_account_generation(two_versions, live_studio, local_mirror, tmp_path,
                                                         mirror_connections, record_property):
    _, calls = two_versions
    events, resume, accounts, _ = live_studio
    data = tmp_path / "data"
    assert events.get(timeout=45) == {"probe": "create"}
    admin = accounts.create("curator", "admin", password="Curator-Test-12345")["account"]
    resume.set()
    selection = events.get(timeout=60)
    assert selection.get("probe") == "prepared", selection
    path, document = saved_match(data, selection["id"])
    assert document["origin"]["publisher"] == admin["username"]
    downloaded = fetch_library_assets(data, account=admin, library=NAME, version="1.9.0", only=["prices"])
    assert downloaded["verified"] and calls == ["/prices.csv"]
    assert mirror_connections
    mirror_connections.clear()
    calls.clear()
    local_mirror[1].clear()
    verified = verify_library_assets(data, account=admin, plan=str(path), dest=downloaded["dest"])
    assert verified["verified"] and verified["digest_checked"] == 1 and verified["link_files"] == 2
    workspace = Accounts.workspace_directory(data, "curator")
    source = workspace / "现有/regions.csv"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(FILES["regions"])
    (workspace / FILENAME).write_bytes(asset_bytes(RUNTIME))
    resume.set()
    cancelled = events.get(timeout=60)
    assert cancelled == {"probe": "cancelled"}, cancelled
    assert not mirror_connections and not calls and not command_tasks.list_tasks(data) and not blob_store.list_assets(data)
    resume.set()
    deliveries = [events.get(timeout=60), events.get(timeout=60)]
    retired = events.get(timeout=60)
    assert retired.get("probe") == "retired", (retired, deliveries)
    assert [r["transport"] for r in deliveries] == ["disconnect", "truncate"]
    assert [r["request"] for r in deliveries] == [retired["first"], retired["second"]]
    assert not mirror_connections and not calls and len(blob_store.list_assets(data)) == 3
    accounts.delete("curator")
    new = accounts.create("curator", "admin", password="Curator-Test-12345")["account"]
    assert new["created_at"] != admin["created_at"]
    assert Accounts.workspace_directory(data, "curator") != workspace
    resume.set()
    done = events.get(timeout=60)
    assert done.get("signed") == [retired["first"], retired["second"]], done
    assert not mirror_connections and not calls and len(command_tasks.list_tasks(data)) == 2
    store = ReceiptStore(data)
    assert len([row for row in store.list() if row["command"] == DEPLOY_ASSETS]) == 2
    for row, method in zip(deliveries, ["hardlink", "existing"], strict=True):
        task = command_tasks.read(data, row["task"])
        assert task["account_created_at"] == admin["created_at"]
        assert task["state"] == "succeeded" and task["correlation"] == row["request"]
        assert task["plan_ref"] == reference(document) and task["result"]["network_downloads"] == 0
        receipt = store.get(task["receipt_id"])
        assert {item["id"]: item["mode"] for item in receipt["artifacts"]} == {
            "prices": method, "regions": method, RUNTIME: method}
        row.update(receipt=task["receipt_id"], method=method, network_downloads=task["result"]["network_downloads"])
    record_property("studio_offline_selection", json.dumps({**done, "responses": deliveries,
        "verified_downloads": verified["digest_checked"], "mirror_requests_after_prefetch": len(calls),
        "mirror_connects_after_prefetch": len(mirror_connections)}))


LOCAL = SELECT + r"""
  await logout();
  win.location.hash = '#/analysis';
  await login('Owner');
  await open();
  await choose('1.0.0');
  check(panel.hidden && use.disabled && fill.disabled && path.disabled && !run.disabled, 'local plan');
  await observe({localOnly:true});
"""


@pytest.mark.parametrize("live_studio", [LOCAL], indirect=True, ids=["local-only"])
def test_studio_local_links_do_not_ask_for_a_download_directory(local_sources, live_studio):
    assert live_studio[0].get(timeout=45) == {"localOnly": True}

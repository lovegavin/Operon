"""Real Chrome and MCP integration under docs/protocol/{graph,remote-connection,identity}.md."""

import base64
import hashlib
import json
import os
from queue import Queue
import socket
import subprocess
from threading import Event

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
import httpx
import pytest

from operonsi.accounts import Accounts
from operonsi.lan_identity import ensure_identity
from operonsi.serve import create_gateway
from test_studio_analysis_live import DRIVER, _serve_studio, _studio_ca, operator_runtime, studio_chrome
from test_workspace_contract_review import Gateway


SCENARIO = r"""
  const q = selector => doc.querySelector(selector);
  const win = doc.defaultView;
  const tabs = () => Array.from(doc.querySelectorAll('#canvas-tab-list [role="tab"]'));
  const active = () => tabs().find(el => el.getAttribute('aria-selected') === 'true')?.dataset.canvasId;
  const tab = id => tabs().find(el => el.dataset.canvasId === id);
  const zoom = () => q('#canvas-zoom-label').textContent;
  const name = () => q('#canvas-name').value;
  const node = () => q('#canvas-nodes .workflow-node[data-node="from_agent"]');
  const fork = () => q('#canvas-tab-fork');
  const rename = title => {
    q('#canvas-name').value = title;
    q('#canvas-name').dispatchEvent(new win.Event('input', {bubbles:true}));
  };
  async function select(id) {
    tab(id).click();
    await wait('select ' + id, () => active() === id);
  }
  await loginAs('alice','alice-Test-12345','canvas');
  await wait('initial tab', () => active() && !q('#page-canvas').inert);
  check(tabs().length === 1 && zoom() === '100%', 'initial tab');
  const a = active(), firstID = q('#canvas-graph-id').value, firstLabel = tab(a).textContent;
  check(firstID === 'graph_' + a.slice(3) && !firstLabel.includes('graph_') &&
        !q('#canvas-graph-id').getClientRects().length && firstLabel.trim(), 'automatic graph ID and title');
  q('#canvas-details').click();
  check(q('#canvas-graph-id').getClientRects().length, 'ID visible on demand');
  q('#canvas-details').click();
  rename('A');
  check(tab(a).textContent === 'A' && q('#canvas-graph-id').value === firstID, 'immediate title, stable ID');
  q('#canvas-zoom-in').click();
  q('#canvas-tab-new').click();
  await wait('second tab', () => tabs().length === 2 || !fork().hidden);
  check(fork().hidden && active() !== a && name() === '' && zoom() === '100%', 'clean second tab');
  const b = active(), secondID = q('#canvas-graph-id').value;
  check(secondID !== firstID && tab(b).textContent !== firstLabel, 'different unnamed drafts');
  rename('A');
  check(tab(a).textContent === tab(b).textContent && q('#canvas-graph-id').value === secondID, 'duplicate names allowed');
  rename('B');
  q('#canvas-zoom-out').click();
  await select(a);
  check(name() === 'A' && zoom() === '115%', 'first view restored');
  await observe({step:'agent', a, b});
  await wait('MCP edit displayed', () => name() === 'MCP' && node());
  check(tab(a).textContent === 'MCP' && tab(a).title === 'MCP · ' + firstID &&
    tab(a).nextElementSibling.getAttribute('aria-label').endsWith('MCP'), 'MCP changes the tab title, preserving the ID');
  check(active() === a && node().style.left === '120px' && zoom() === '115%', 'MCP on first tab');
  node().querySelector('[data-remove]').click();
  check(!node() && !q('#canvas-undo').disabled, 'remove on first tab');
  await select(b);
  check(name() === 'B' && zoom() === '87%' && !node() && q('#canvas-undo').disabled, 'second view intact');
  await select(a);
  check(!node() && !q('#canvas-undo').disabled, 'first history restored');
  q('#canvas-undo').click();
  check(node() && !q('#canvas-redo').disabled, 'undo in first');
  await select(b);
  await select(a);
  check(node() && !q('#canvas-redo').disabled, 'redo history retained');

  // Hold one future write until the second real client commits its own edit.
  const send = win.fetch.bind(win);
  win.fetch = async (url, init) => {
    if (url === '/api/execute' && JSON.parse(init.body).command === 'canvas.update') {
      win.fetch = send;
      await observe({step:'race', a});
    }
    return send(url, init);
  };
  rename('pending');
  await wait('stale draft conflict', () => !fork().hidden);
  check(active() === a && name() === 'pending' && node(), 'retained local draft');
  fork().click();
  await wait('preserved as new tab', () => tabs().length === 3 && active() !== a);
  const c = active();
  check(name() === 'pending' && zoom() === '115%' && node(), 'fork matches local draft');
  await select(a);
  check(name() === 'server' && node(), 'MCP edit preserved');
  await select(b);
  check(name() === 'B' && !node() && zoom() === '87%', 'second view after conflict');
  let warnings = 0;
  win.confirm = () => ++warnings > 1;
  tab(b).nextElementSibling.click();
  await wait('cancel close', () => warnings === 1);
  check(active() === b && tabs().length === 3, 'cancel keeps tab');
  tab(b).nextElementSibling.click();
  await wait('close second', () => warnings === 2 && tabs().length === 2 && !tab(b) && !q('#page-canvas').inert);
  await logout();
  await loginAs('bob', 'bob-Test-12345', 'canvas');
  await wait('new account draft', () => active() && !q('#page-canvas').inert);
  check(![a,b,c].includes(active()) && tabs().length === 1 && !name() && !node() &&
    q('#canvas-undo').disabled && q('#canvas-redo').disabled && zoom() === '100%', 'no account carry-over');
  await logout();
  await loginAs('alice','alice-Test-12345','canvas');
  await wait('original drafts recovered', () => tabs().length === 2 && tab(a) && tab(c) && !q('#page-canvas').inert);
  await select(c);
  check(name() === 'pending' && node() && zoom() === '115%' && q('#canvas-graph-id').value === firstID, 'durable draft after login');
  await observe({step:'done', a, b, c});
"""


@pytest.fixture
def browser(tmp_path, studio_chrome, request):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("owner")
    reports = Queue()
    resume = Event()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
        cert, key, _ = ensure_identity(tmp_path, ["127.0.0.1"])
        public = x509.load_pem_x509_certificate(cert.read_bytes()).public_key()
        spki = public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        pin = base64.b64encode(hashlib.sha256(spki).digest()).decode("ascii")
        gateway = create_gateway(tmp_path, allow_configured_mcp=True, advertised_endpoint=origin + "/mcp")
        app = FastAPI(lifespan=gateway.router.lifespan_context)

        @app.get("/_driver", response_class=HTMLResponse)
        def driver():
            script = DRIVER.replace("/* root */", '""').replace("/* sep */", '"/"')
            return ('<!doctype html><meta charset="utf-8"><iframe width="1460" height="900" src="/"></iframe>'
                    + script.replace("/* scenario */", "{" + getattr(request, "param", SCENARIO) + "}"))

        @app.post("/_observe")
        def observe(data: dict):
            reports.put(data)
            if data.get("pause") or data.get("step") in ("agent", "race", "setup", "loaded", "closed"):
                assert resume.wait(30)
                resume.clear()

        app.mount("/", gateway)
        with _serve_studio(app, listener, ssl_certfile=cert, ssl_keyfile=key), \
                httpx.Client(base_url=origin, trust_env=False, verify=_studio_ca(tmp_path), timeout=20) as client:
            site = Gateway(tmp_path, accounts, client, owner)
            accounts.create("bob", password="bob-Test-12345")
            with subprocess.Popen([studio_chrome, "--headless", "--no-first-run", "--disable-background-networking",
                                   "--ignore-certificate-errors-spki-list=" + pin,
                                   "--window-size=1500,980", f"--user-data-dir={tmp_path / 'chrome'}",
                                   origin + "/_driver"], env={**os.environ, "HOME": str(tmp_path)}) as chrome:
                try:
                    yield site, reports, resume
                finally:
                    resume.set()
                    chrome.terminate()


def test_chrome_edits_same_canvas_as_mcp_and_forks_stale_edits(browser):
    site, reports, resume = browser

    def observe(step):
        result = reports.get(timeout=35)
        assert result.get("step") == step, result
        return result

    opened = observe("agent")
    a, b = opened["a"], opened["b"]
    first = site.mcp("canvas__get", canvas_id=a)
    second = site.mcp("canvas__get", canvas_id=b)
    assert first["draft"]["name"] == "A" and first["draft"]["view"]["zoom"] == pytest.approx(1.15)
    assert second["draft"]["name"] == "B" and second["draft"]["view"]["zoom"] == pytest.approx(1 / 1.15)
    node = {"key": "from_agent", "title": "table.group", "x": 120, "y": 80, "params": {}, "finals": {},
            "operator": {"library_id": "tables", "library_version": "1.4.2", "operator_id": "table.group"}}
    site.mcp("canvas__update", canvas_id=a, base=first["sequence"], request_id="agent1",
             draft=first["draft"] | {"name": "MCP", "nodes": [node]})
    resume.set()

    assert observe("race")["a"] == a
    current = site.mcp("canvas__get", canvas_id=a)
    assert site.mcp("canvas__get", canvas_id=b) == second
    assert current["draft"]["nodes"][0]["key"] == node["key"]
    site.mcp("canvas__update", canvas_id=a, base=current["sequence"], request_id="agent2",
             draft=current["draft"] | {"name": "server"})
    resume.set()

    closed = observe("done")
    rows = site.mcp("canvas__list")["canvases"]
    assert {row["canvas_id"]: row["name"] for row in rows} == {a: "server", closed["c"]: "pending"}
    fork = site.mcp("canvas__get", canvas_id=closed["c"])
    assert fork["draft"] == current["draft"] | {"name": "pending"}


BINDING = r"""
  const q = selector => doc.querySelector(selector);
  const busy = () => q('#page-canvas').inert;
  const revision = () => q('#canvas-revision').textContent;
  const status = () => q('#canvas-result').textContent + q('#canvas-status').textContent;
  await observe({step:'setup'});
  await loginAs('alice','alice-Test-12345','canvas');
  await wait('initial canvas', () => q('#canvas-tab-list [aria-selected="true"]') && !busy());
  q('#canvas-open').click();
  await wait('existing revision', () => q('#canvas-saved-rows [data-canvas-graph-load]'));
  q('#canvas-saved-rows [data-canvas-graph-load]').click();
  await wait('load first revision', () => !busy() && revision() && !q('#canvas-save').disabled);
  const base = revision();
  const input = () => q('.workflow-node[data-node="input.csv"]');
  check(input().textContent.includes('original.csv'), 'private input restored');
  await observe({step:'loaded', base});
  q('#canvas-name').value = 'local edit';
  q('#canvas-name').dispatchEvent(new doc.defaultView.Event('input', {bubbles:true}));
  q('#canvas-save').click();
  await wait('binding conflict', () => !busy());
  check(!q('#canvas-compare').hidden && input().textContent.includes('original.csv'), 'conflict ' + status());
  q('#canvas-compare').click();
  await wait('compare inputs', () => !busy());
  check(!q('#canvas-keep').hidden && status().includes('original.csv') && status().includes('replacement.csv'),
        'review both bindings ' + status());
  q('#canvas-keep').click();
  await wait('accept draft after review', () => !busy());
  check(revision() && revision() !== base && input().textContent.includes('original.csv'), 'save ' + status());
  const saved = revision();
  const first = q('#canvas-tab-list [aria-selected="true"]').dataset.canvasId;
  q('#canvas-tab-new').click();
  await wait('new graph', () => q('#canvas-tab-list [aria-selected="true"]').dataset.canvasId !== first);
  check(!input() && !revision(), 'no inherited input');
  q('[data-canvas-id="' + first + '"]').click();
  await wait('return to saved graph', () => !busy() && q('#canvas-tab-list [aria-selected="true"]').dataset.canvasId === first);
  check(revision() === saved && input().textContent.includes('original.csv'), 'binding and saved state intact');
  const originalID = q('#canvas-graph-id').value;
  q('#canvas-details').click();
  q('#canvas-duplicate').click();
  await wait('independent copy', () => q('#canvas-graph-id').value !== originalID && input());
  check(!revision() && input().textContent.includes('original.csv') && q('#canvas-name').value.includes('local edit'), 'copy content');
  q('#canvas-save').click();
  await wait('save new graph', () => !busy() && revision() && revision() !== saved);
  const copy = revision();
  q('[data-canvas-id="' + first + '"]').click();
  await wait('original intact', () => q('#canvas-graph-id').value === originalID && revision() === saved);
  await observe({step:'saved', revision:saved, copy});
"""


@pytest.mark.parametrize("browser", [BINDING], indirect=True, ids=["binding-review"])
def test_browser_keeps_local_binding_only_after_reviewing_mcp_change(browser):
    site, reports, resume = browser
    assert reports.get(timeout=35) == {"step": "setup"}
    key = site.headers(site.call("api-token.issue", scope="@all")["key"])
    example = site.call("analysis.discover", auth=key)["example"]
    graph = example["graph"]
    files = []
    for name in ("original.csv", "replacement.csv"):
        assert site.upload(name, example["inputs"]["csv"].encode(), auth=key).status_code == 201
        files.append({"csv": site.call("analysis.inspect", auth=key, path="~/data/" + name, graph_inputs=True)})
    first = site.call("analysis.save", auth=key, graph=json.dumps(graph), files=files[0], create_only=True)
    assert first["graph"]["inputs"] == {"csv": {"type": "text"}}
    resume.set()
    assert reports.get(timeout=35) == {"step": "loaded", "base": first["revision"]}
    changed = site.mcp("analysis__save", graph=json.dumps(first["graph"]), files=files[1],
                       base_revision=first["revision"], base_binding=first["binding_sha256"])
    assert changed["revision"] == first["revision"] and changed["binding_sha256"] != first["binding_sha256"]
    resume.set()
    outcome = reports.get(timeout=35)
    assert outcome.get("step") == "saved", outcome
    saved = site.cli("analysis", "show", "--args", json.dumps({
        "revision": outcome["revision"], "graph_inputs": True}))["result"]
    duplicate = site.call("analysis.show", auth=key, graph_inputs=True, revision=outcome["copy"])
    assert duplicate["graph"]["graph_id"] != saved["graph"]["graph_id"] == graph["graph_id"]
    assert duplicate["files"] == files[0] and duplicate["graph"]["nodes"] == saved["graph"]["nodes"]
    assert saved["files"] == files[0] and saved["graph"]["name"] == "local edit"
    assert site.call("analysis.show", auth=key, graph_inputs=True, revision=first["revision"])["files"] == files[1]
    path = "~/graphs/shared.opgraph"
    site.call("workspace.save-graph", auth=key, graph=json.dumps(saved["graph"]), path=path)
    document = site.download(path, key).raise_for_status().content
    assert b"original.csv" not in document and b"~/" not in document and b"binding_sha256" not in document
    bob = site.login("bob", "bob-Test-12345")
    assert site.upload("shared.opgraph", document, "~/graphs/", auth=bob).status_code == 201
    imported = site.client.post("/api/execute", headers=bob, json={"command": "analysis.import-graph",
                                "args": {}, "source_path": path}).raise_for_status().json()["result"]
    assert json.loads(document) == saved["graph"]
    assert imported["inputs"] == {} and "original.csv" not in json.dumps(imported)
    copy = site.call("analysis.save", auth=bob, graph=json.dumps(imported["graph"]), create_only=True)
    assert copy["revision"] == saved["revision"]
    shown = site.call("analysis.show", auth=bob, revision=copy["revision"], graph_inputs=True)
    assert shown["graph"] == saved["graph"] and shown["files"] == {}
    denied = site.request("analysis.build-files", auth=bob, revision=copy["revision"], files={})
    assert not denied.json()["ok"] and denied.json()["error"]["code"] == "invalid_inputs"
    assert site.call("analysis.list", auth=bob)["capsules"] == []

    unknown = json.loads(document)
    missing = []
    for node in unknown["nodes"]:
        node["operator"]["library_version"] = "99.0.0"
        if node["operator"] not in missing:
            missing.append(node["operator"])
    assert len(missing) > 1
    assert site.upload("missing.opgraph", json.dumps(unknown).encode(), "~/graphs/", auth=bob).status_code == 201
    prior = site.call("analysis.list", auth=bob)
    rejected = site.client.post("/api/execute", headers=bob, json={"command": "analysis.import-graph",
                                "args": {}, "source_path": "~/graphs/missing.opgraph"}).json()
    assert not rejected["ok"] and rejected["error"]["code"] == "invalid_graph"
    reported = rejected["error"]["detail"]["missing_operators"]
    assert sorted(reported, key=lambda op: op["operator_id"]) == sorted(missing, key=lambda op: op["operator_id"])
    assert site.call("analysis.list", auth=bob) == prior


LATE_FILES = r"""
  const q = selector => doc.querySelector(selector), win = doc.defaultView;
  const active = () => q('#canvas-tab-list [aria-selected="true"]')?.dataset.canvasId;
  const file = (host, path) => q('#' + host + ' [data-personal-path="' + path + '"]');
  const graph = '~/graphs/alice.opgraph';
  await observe({step:'setup'});
  await loginAs('alice','alice-Test-12345','canvas');
  await wait('canvas', () => active() && !q('#page-canvas').inert);
  const first = active(), send = win.fetch.bind(win), actions = [];
  let releaseGraph, releaseFiles, inspected = false, waiting = 0, delivered = 0;
  const delayedGraph = new Promise(resolve => { releaseGraph = resolve; });
  const delayedFiles = new Promise(resolve => { releaseFiles = resolve; });
  win.fetch = async (url, init) => {
    const response = await send(url, init);
    if (url === '/api/execute') {
      const body = JSON.parse(init.body);
      if (body.source_path || ['analysis.submit','analysis.run'].includes(body.command)) actions.push(body.command);
      if (body.command === 'analysis.import-graph' && body.source_path === graph) {
        inspected = Boolean((await response.clone().json()).result?.graph);
        await delayedGraph;
      }
    }
    if (url.startsWith('/api/files?') && ['graph','capsule'].includes(new URL(url, win.location).searchParams.get('kind'))
        && waiting < 2 && !q('#page-capsules').hidden) {
      const read = response.json.bind(response);
      response.json = async () => {
        const payload = await read();
        waiting++;
        await delayedFiles;
        delivered++;
        return payload;
      };
    }
    return response;
  };
  q('#canvas-open').click();
  await wait('personal draft', () => file('canvas-graph-files', graph));
  check(!actions.length, 'listing loaded a document');
  file('canvas-graph-files', graph).click();
  await wait('hold verified graph', () => inspected);
  q('#canvas-saved-pool').hidePopover();
  q('#canvas-tab-new').click();
  await wait('switch while graph pending', () => active() && active() !== first && !q('#page-canvas').inert);
  const second = active();
  releaseGraph();
  await wait('discard late graph', () => !q('#canvas-graph-files').inert);
  check(active() === second && !q('#canvas-nodes .workflow-node') && !q('#canvas-name').value, 'graph on wrong tab');
  await workspacePage('capsules');
  await wait('hold both personal lists', () => waiting === 2);
  await logout();
  await loginAs('bob','bob-Test-12345','canvas');
  await workspacePage('capsules');
  const bob = () => file('capsule-graph-files','~/graphs/bob.opgraph');
  await wait('Bob workspace', () => bob() && !q('#capsule-files').inert);
  releaseFiles();
  await wait('discard old file lists', () => delivered === 2);
  check(bob() && !q('[data-personal-path*="alice"]') && actions.join() === 'analysis.import-graph',
        'personal files crossed logins or triggered an import');
  await observe({step:'files', first, second});
"""


@pytest.mark.parametrize("browser", [LATE_FILES], indirect=True, ids=["late-personal-files"])
def test_personal_file_responses_cannot_cross_tabs_or_logins(browser):
    site, reports, resume = browser
    assert reports.get(timeout=35) == {"step": "setup"}
    graph = site.call("analysis.discover")["example"]["graph"]
    bob = site.login("bob", "bob-Test-12345")
    for user, auth in (("alice", site.alice), ("bob", bob)):
        site.call("workspace.save-graph", auth=auth, graph=json.dumps(graph), path=f"~/graphs/{user}.opgraph")
    (site.workspace / "capsules/alice.opcapsule").write_bytes(b"not an archive")
    resume.set()
    event = reports.get(timeout=45)
    assert event.get("step") == "files", event
    tabs = site.mcp("canvas__list")["canvases"]
    assert {row["canvas_id"] for row in tabs} == {event["first"], event["second"]}
    for tab in tabs:
        assert not site.mcp("canvas__get", canvas_id=tab["canvas_id"])["draft"]["nodes"]
    for auth in (site.alice, bob):
        history = site.call("analysis.list", auth=auth)
        assert not history["graphs"] and not history["capsules"]


LATE_SUBMISSION = r"""
  const q = selector => doc.querySelector(selector), win = doc.defaultView;
  const active = () => q('#canvas-tab-list [aria-selected="true"]')?.dataset.canvasId;
  const tab = id => q('[data-canvas-id="' + id + '"]');
  const card = () => q('#canvas-receipt');
  await observe({step:'setup'});
  await loginAs('alice','alice-Test-12345','canvas');
  await wait('first tab', () => active() && !q('#page-canvas').inert);
  const a = active();
  q('#canvas-open').click();
  await wait('existing graph', () => q('[data-canvas-graph-load]'));
  q('[data-canvas-graph-load]').click();
  await wait('loaded', () => !q('#canvas-build').disabled);
  const revision = q('#canvas-revision').textContent;
  q('#canvas-build').click();
  await wait('preview', () => q('#canvas-confirm-submit') && !q('#canvas-confirm-submit').disabled);
  let release, run, capsule, submissions = 0;
  const delayed = new Promise(resolve => { release = resolve; });
  const send = win.fetch.bind(win);
  win.fetch = async (url, init) => {
    const response = await send(url, init);
    if (url === '/api/execute' && JSON.parse(init.body).command === 'analysis.submit') {
      submissions++;
      const payload = await response.clone().json();
      run = payload.result?.run_id;
      capsule = payload.result?.capsule_id;
      await delayed;
    }
    return response;
  };
  q('#canvas-confirm-submit').click();
  await wait('root accepted', () => run && card().dataset.state === 'submitting');
  q('#canvas-tab-new').click();
  await wait('new canvas', () => active() && active() !== a);
  const b = active();
  const clean = () => active() === b && !q('#canvas-revision').textContent &&
     q('#canvas-submit').disabled && !q('#canvas-nodes .workflow-node');
  check(clean() && !card().textContent, 'no submission in new canvas');
  q('#canvas-name').value = 'Second';
  q('#canvas-name').dispatchEvent(new win.Event('input', {bubbles:true}));
  win.confirm = () => true;
  tab(a).nextElementSibling.click();
  await wait('close original', () => !tab(a) && !q('#page-canvas').inert);
  await observe({step:'closed', a, b, run, revision, capsule});
  release();
  const job = () => q('#canvas-job-list [data-run="' + run + '"]');
  await wait('original run finished', () => job()?.dataset.state === 'succeeded');
  check(clean() && !card().textContent && q('#canvas-name').value === 'Second', 'late reply not applied');
  check(job().dataset.capsule === capsule && job().getAttribute('aria-pressed') === 'false', 'original job retained');
  job().click();
  await wait('select receipt', () => card().dataset.state === 'succeeded' && q('#canvas-log-json')?.textContent);
  check(clean() && card().dataset.run === run && card().dataset.capsule === capsule, 'inspect without rebinding');
  await observe({step:'done', run, submissions});
"""


@pytest.mark.parametrize("browser", [LATE_SUBMISSION], indirect=True, ids=["delayed-reply"])
def test_accepted_run_survives_tab_close_and_late_reply_leaves_second_tab_alone(operator_runtime, browser):
    site, reports, resume = browser
    assert reports.get(timeout=35) == {"step": "setup"}
    example = site.call("analysis.discover")["example"]
    assert site.upload("input.csv", example["inputs"]["csv"].encode()).status_code == 201
    item = site.call("analysis.inspect", path="~/data/input.csv", graph_inputs=True)
    graph = site.call("analysis.save", graph=json.dumps(example["graph"]), files={"csv": item}, create_only=True)
    resume.set()
    event = reports.get(timeout=35)
    assert event.get("step") == "closed", event
    assert graph["revision"] == event["revision"]
    run = event["run"]
    row, = site.mcp("canvas__list")["canvases"]
    assert row["canvas_id"] == event["b"] and row["name"] == "Second"
    receipt = site.call("workspace.receipt", run=run)
    assert receipt["state"] in {"queued", "started", "succeeded"} and receipt["capsule_id"] == event["capsule"]
    assert receipt["revision"] == graph["revision"]
    resume.set()
    result = reports.get(timeout=35)
    assert result == {"step": "done", "run": run, "submissions": 1}, result
    final = site.mcp("workspace__receipt", run=run)
    assert final["state"] == "succeeded" and final["completed"] == receipt["total"]
    assert final["result_sha256"] and final["capsule_id"] == receipt["capsule_id"]
    assert site.call("analysis.show", revision=receipt["revision"], graph_inputs=True)["files"] == {"csv": item}
    assert site.request("workspace.receipt", run=run, auth=site.login("bob", "bob-Test-12345")).status_code != 200


REVIEW = r"""
  const q = selector => doc.querySelector(selector), win = doc.defaultView;
  const mail = () => q('dialog.personal-mail[open]');
  const idle = () => mail() && !mail().hasAttribute('aria-busy');
  const action = key => mail()?.querySelector('[data-mail-action="' + key + '"]');
  const letter = subject => [...(mail()?.querySelectorAll('[data-mail-action=open]') || [])]
     .find(button => button.textContent === subject);
  const status = () => mail().querySelector('[role=status]').textContent;
  const enter = async () => {
    await loginAs('bob','bob-Test-12345','canvas');
    q('#menu-workspace').click();
    await wait('workspace', () => q('#page-workspace [data-mail]') && !q('#page-workspace').hasAttribute('aria-busy'));
    q('#page-workspace [data-mail]').click();
    await wait('both submissions', () => idle() && letter('first') && letter('second'));
  };
  const read = async subject => {
    letter(subject).click();
    await wait('mail details', () => idle() && action('save'));
    check(mail().textContent.includes('alice') && mail().textContent.includes(subject + '.opcapsule'), 'exact sender and file');
  };
  const leave = async () => {
    mail().querySelector('[data-close]').click();
    await logout();
  };
  await observe({step:'setup'});
  await enter();
  await read('first');
  const confirmations = [];
  win.confirm = text => { confirmations.push(text); return true; };
  action('reject').click();
  await wait('first rejected', () => idle() && status());
  check(!status().includes('@root/'), 'no material on rejection');
  action('back').click();
  await wait('back to inbox', () => idle() && letter('second'));
  await read('second');
  check(action('accept'), 'initial review grant');
  await observe({step:'rejected', pause:true});
  action('accept').click();
  await wait('permission changed', () => idle() && status());
  check(!status().includes('@root/'), 'no material after demotion');
  await leave();
  await enter();
  await read('second');
  check(!action('accept') && !action('reject'), 'ordinary user keeps mail only');
  await leave();
  await observe({step:'denied', pause:true});
  await enter();
  await read('second');
  action('accept').click();
  await wait('accepted snapshot', () => idle() && status() === '@root/capsules/second.opcapsule');
  check(confirmations.length === 3 && confirmations[0].includes('first.opcapsule') &&
    confirmations[1] === confirmations[2], 'review confirmations');
  await observe({step:'done', digest:confirmations[2].split('\n').pop()});
"""


@pytest.mark.parametrize("browser", [REVIEW], indirect=True, ids=["adoption"])
def test_studio_mail_review_rechecks_role_before_publishing_the_selected_snapshot(browser):
    site, reports, resume = browser
    assert reports.get(timeout=35) == {"step": "setup"}
    bob = site.login("bob", "bob-Test-12345")
    recipient = {"name": "bob", "created_at": site.usage(bob)["created_at"]}
    site.manage("account.set-role", role="admin", **recipient)
    example = site.call("analysis.discover")["example"]
    assert site.upload("sample.csv", example["inputs"]["csv"].encode()).status_code == 201
    item = site.call("analysis.inspect", path="~/data/sample.csv", graph_inputs=True)
    graph = site.call("analysis.save", graph=json.dumps(example["graph"]), files={"csv": item}, create_only=True)
    frozen = site.call("analysis.build-files", revision=graph["revision"], files={}, binding_sha256=graph["binding_sha256"])
    for name in ("first", "second"):
        archive = site.call("workspace.save-capsule", path=f"~/capsules/{name}.opcapsule", capsule=frozen["capsule_id"])
        sent = site.mcp("mail__send", to="bob", created_at=recipient["created_at"], attachments=[archive["path"]],
                        body="Review", subject=name, confirm_private=True)
        site.call("workspace.change", action="delete", path=archive["path"])
    folder = site.shared / "capsules"
    resume.set()
    event = reports.get(timeout=35)
    assert event.get("step") == "rejected", event
    assert not list(folder.iterdir())
    assert site.call("mail.list", auth=bob, folder="notifications")["total"] == 1
    site.manage("account.set-role", role="user", **recipient)
    resume.set()
    event = reports.get(timeout=35)
    assert event.get("step") == "denied", event
    assert not list(folder.iterdir())
    assert site.call("mail.list", auth=bob, folder="notifications")["total"] == 1
    site.manage("account.set-role", role="admin", **recipient)
    resume.set()
    event = reports.get(timeout=35)
    assert event == {"step": "done", "digest": sent["attachments"][0]["sha256"]}, event
    result, = folder.iterdir()
    assert result.name == "second.opcapsule"
    preview = site.call("library.adopt", auth=bob, file="@root/capsules/" + result.name)
    assert preview["sha256"] == event["digest"] and preview["capsule_id"] == frozen["capsule_id"]
    assert not list((site.shared / "operator-packages").iterdir())
    assert site.call("mail.list", auth=bob, folder="notifications")["total"] == 2

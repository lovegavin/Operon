"""Check explicit Studio delegation with a second root serving HTTPS on loopback."""

import hashlib
import json
import socket
import threading
from types import SimpleNamespace

import pytest

from operonsi import analysis, root_remote
from operonsi.accounts import Accounts
from operonsi.capsules import interpreter
from operonsi.root_maintenance import tls_rotate
from operonsi.root_remote import RemoteAdapter
from operonsi.root_state import root_fingerprint
from src.web.v0 import create_app
from runtime_assets import install as install_runtime
from test_iris_table_capsule import TABLE_RELEASE
from test_studio_analysis_live import _serve_studio, live_studio, studio_chrome


@pytest.fixture
def receiver(tmp_path, monkeypatch):
    root = tmp_path / "receiver"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("supervisor", "owner", password="Supervisor-Test-12345")
    accounts.create("worker", "agent", password="Worker-Test-12345")
    tls_rotate(root / "data")
    tls = root / "data/tls"
    monkeypatch.setenv("SSL_CERT_FILE", str(tls / "ca.pem"))
    root_id = RemoteAdapter(root, accounts.data_root).local_root_id()
    peer = SimpleNamespace(accounts=accounts, root_id=root_id, calls=[])
    app = create_app(root)

    @app.middleware("http")
    async def observe(request, call_next):
        assert request.method == "POST" and request.url.scheme == "https" and not request.url.query
        data = await request.json()
        method = data["method"]
        peer.calls.append(method)
        if request.url.path == "/api/compute/access":
            assert method in ("root.info", "auth.login", "compute.access")
            assert "cap_" not in json.dumps(data)
        else:
            assert request.url.path == "/api/compute/run"
            assert ("plan" in data) == (method == "submit")
        return await call_next(request)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        with _serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"), ssl_keyfile=str(tls / "server.key")):
            peer.address = f"https://127.0.0.1:{sock.getsockname()[1]}/"
            alice = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
            registered = alice.add("lab", "https", target=peer.address)
            assert not registered["root_id"] and not registered["accounts"]
            verified = alice.connect("lab")
            assert verified["root_id"] == root_id and verified["verified_address"] == peer.address
            assert not verified["accounts"]
            yield peer


def provision_receiver(request):
    peer = request.getfixturevalue("receiver")
    install_runtime(peer.accounts.data_root)
    return peer


def _request_assets(request):
    from operonsi.analysis import Workspace
    from operonsi.analysis_delegation import Outbox
    from test_compute_asset_requests import _build

    peer = request.getfixturevalue("receiver")
    root = request.getfixturevalue("tmp_path")
    adapter = RemoteAdapter(root, root / "data", actor="alice")
    adapter.login("lab", "Worker-Test-12345", username="worker", expected_root_id=peer.root_id,
                  expected_service_address=peer.address)
    alice, = Accounts(root / "data", root / "secrets").list(only="alice")
    ws = Workspace(root / "data", alice)
    capsule = _build(ws)
    plan = json.loads((ws.capsules / capsule / "plan.json").read_bytes())
    out = Outbox(ws)
    target = dict(target="lab", expected_root_id=peer.root_id, expected_account="worker")
    preview = out.transfer(adapter, "review", capsule=capsule, **target)
    assert preview["analysis_submission"] and not preview["sent"] and "submit" not in peer.calls
    submitted = out.transfer(adapter, "delegate", capsule=capsule, confirmation=preview["confirmation"],
                             request_id="pending-asset-request", **target)
    assert peer.calls.count("submit") == 1 and "fetch" not in peer.calls and "request_assets" not in peer.calls
    expected = dict(capsule=capsule, run=submitted["run_id"], digest=plan["manifest"]["asset-plan.json"],
                    executor=peer.root_id, service=peer.address)
    return f"const {{capsule,run,digest,executor,service}} = {json.dumps(expected)};\n" + REQUEST_ASSETS


REQUEST_ASSETS = r"""
  const win = doc.defaultView, post = win.fetch.bind(win), attempts = [];
  win.fetch = async (url, init) => {
    const response = await post(url, init);
    if (url === '/api/execute') {
      const {command, args} = JSON.parse(init.body);
      if (command === 'analysis.request-assets') {
        const data = await response.clone().json();
        attempts.push({args,reply:data.result});
        if (attempts.length === 1) throw new win.TypeError('test lost response');
      }
    }
    return response;
  };
  const c = id => doc.getElementById('canvas-' + id);
  const row = () => c('job-list').querySelector('[data-run="' + run + '"]');
  const ask = () => c('request-assets');
  const status = () => c('request-status')?.textContent || '';
  const visible = el => el?.getClientRects().length && !el.matches(':disabled') && !el.closest('[inert]');
  const missing = () => {
    const card = c('receipt');
    return visible(ask()) && card.dataset.run === run && card.dataset.capsule === capsule &&
      card.dataset.state === 'failed' && ['worker',executor,'asset_not_found'].every(t => card.textContent.includes(t)) &&
      !c('outputs') && !c('retry-remote') && !c('refresh');
  };
  await wait('original pending handoff', () => visible(row()) && row().dataset.state === 'unconfirmed');
  row().click();
  await wait('offer to collect', () => visible(c('refresh')));
  check(!ask() && !attempts.length && !c('outputs'), 'no request before verified failure');
  c('refresh').click();
  await wait('collected missing assets', missing);
  check(ask().textContent.includes('申请补齐资产') && !attempts.length, 'explicit request in Chinese');
  let consent = false;
  const prompts = [];
  win.confirm = message => {
    prompts.push(message);
    return consent;
  };
  const reviewed = index => ['lab','worker',executor,service,capsule,run,digest].every(v => prompts[index]?.includes(v));
  ask().click();
  await wait('decline supply', () => prompts.length === 1 && missing());
  check(reviewed(0) && prompts[0].includes('管理员') && prompts[0].includes('不会重发') &&
    !attempts.length, 'identity and effect before declining');
  await observe({probe:'declined',run,capsule,digest});
  consent = true;
  const lang = doc.getElementById('lang');
  lang.value = 'en';
  lang.dispatchEvent(new win.Event('change', {bubbles:true}));
  ask().click();
  await wait('lost response stays unconfirmed', () => attempts.length === 1 && missing() &&
    status().includes('unconfirmed') && status().includes('this run ID'));
  check(reviewed(1) && prompts[1].includes('administrator') && prompts[1].includes('remain stopped'),
    'review the same failure in English');
  await observe({probe:'lost',run});
  await logout();
  await login('Alice', 'canvas');
  await wait('restored failed job', () => visible(row()) && row().dataset.state === 'failed');
  check(!ask() && !c('receipt').dataset.run && !c('outputs'), 'no selection or request after login');
  await observe({probe:'before-history',run});
  row().click();
  check(!ask(), 'selection alone does not activate a request');
  await wait('restore failure from local record', missing);
  check(ask().textContent.includes('Request missing assets') && prompts.length === 2 && attempts.length === 1 &&
    !status(), 'verified history without implicit retry');
  await observe({probe:'after-history',run});
  ask().click();
  await wait('confirmed after manual retry', () => attempts.length === 2 && !ask() &&
    status().includes('Request submitted') && status().includes('after deployment'));
  check(prompts.length === 3 && reviewed(2) && !c('outputs') && c('receipt').dataset.run === run &&
    c('receipt').dataset.state === 'failed' && c('job-list').querySelectorAll('[data-run]').length === 1,
    'request leaves the original run stopped');
  await observe({attempts,run,capsule,digest});
"""


@pytest.mark.parametrize("live_studio", [_request_assets], indirect=True, ids=["request-remote-assets"])
def test_request_after_verified_remote_failure_and_lost_response(live_studio, receiver, tmp_path, record_property):
    observations, resume, _, _ = live_studio
    failed = observations.get(timeout=45)
    assert failed.get("probe") == "declined", failed
    run, capsule, digest = (failed[key] for key in ("run", "capsule", "digest"))
    incoming = receiver.accounts.data_root / "incoming"
    saved, = incoming.glob(f"*/capsules/{capsule}/runs/{run}.json")
    marker = saved.parents[3] / "jobs" / run / "asset-request.json"
    collected, = (tmp_path / "data/analysis").glob(f"*/capsules/{capsule}/runs/{run}.json")
    before = saved.read_bytes()
    assert collected.read_bytes() == before
    record = json.loads(before)["record"]
    assert record["steps"] == [] and record["error"]["reason"] == "asset_not_found"
    assert "request_assets" not in receiver.calls and not marker.exists()
    resume.set()
    assert (lost := observations.get(timeout=35)) == {"probe": "lost", "run": run}, lost
    first = marker.read_bytes()
    assert receiver.calls.count("request_assets") == 1
    resume.set()
    assert (started := observations.get(timeout=35)) == {"probe": "before-history", "run": run}, started
    calls = list(receiver.calls)
    resume.set()
    assert (ended := observations.get(timeout=35)) == {"probe": "after-history", "run": run}, ended
    assert receiver.calls == calls
    resume.set()
    done = observations.get(timeout=35)
    args = dict(run=run, target="lab", expected_root_id=receiver.root_id, expected_account="worker")
    reply = dict(target=dict(name="lab", account="worker", root_id=receiver.root_id),
                 capsule_id=capsule, run_id=run, asset_plan_sha256=digest, submitted=True)
    assert done == dict(run=run, capsule=capsule, digest=digest, attempts=[dict(args=args, reply=reply)] * 2), done
    assert receiver.calls.count("request_assets") == 2
    assert receiver.calls.count("submit") == receiver.calls.count("fetch") == 1
    assert list(incoming.rglob("asset-request.json")) == [marker]
    assert marker.read_bytes() == first and saved.read_bytes() == collected.read_bytes() == before
    assert not (receiver.accounts.data_root / "assets/store.json").exists()
    record_property("studio_request_assets", json.dumps({**done, "methods": receiver.calls,
                    "restored_after_login": True, "history_remote_calls": 0, "alias_owner": "alice",
                    "local_and_remote_record_unchanged": True, "request_markers": 1, "asset_store_created": False,
                    "confirmation_languages": ["zh", "en", "en"], "first_reply_discarded": True,
                    "marker_sha256": hashlib.sha256(first).hexdigest(), "run_sha256": hashlib.sha256(before).hexdigest()}))


def test_studio_declines_invalid_offers_and_keeps_retry_identity(record_property):
    from pathlib import Path
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise Studio's command replies")
    script = Path(__file__).with_name("studio_delegation_runtime.mjs")
    output = subprocess.check_output([node, str(script)], timeout=30, text=True)
    assert json.loads(output)["status"] == "passed"
    record_property("studio_delegation", output.strip())

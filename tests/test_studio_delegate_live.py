"""Check explicit Studio delegation with a second root serving HTTPS on loopback."""

import hashlib
import json
import socket
from types import SimpleNamespace

import pytest

from operon.accounts import Accounts
from operon.analysis_delegation import compute_usage
from operon.root_maintenance import tls_rotate
from operon.root_remote import RemoteAdapter
from operon.root_state import root_fingerprint
from src.web.v0 import create_app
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
    accounts.set_compute_grant("worker", root_id, granted=True, actor="supervisor")
    accounts.set_compute_limits("worker", root_id, actor="supervisor", binding=accounts.compute_binding("worker", root_id),
                                limits=dict(max_plan_bytes=131072, max_runs=1, max_running=1, step_budget=3))
    peer = SimpleNamespace(accounts=accounts, root_id=root_id, calls=[])
    app = create_app(root, accept_capsules=True)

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
            owner = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner")
            owner.add("lab", "https", target=f"https://127.0.0.1:{sock.getsockname()[1]}/")
            assert owner.connect("lab")["root_id"] == root_id
            yield peer


def _delegate(request):
    peer = request.getfixturevalue("receiver")
    return f"const executor = {json.dumps(peer.root_id)};\n" + DELEGATE


DELEGATE = r"""
  const el = id => doc.getElementById(id);
  el('lang').value = 'en';
  el('lang').dispatchEvent(new Event('change', {bubbles:true}));
  const locationStatus = () => doc.querySelector('[data-remote-status=lab]')?.textContent || '';
  const probe = () => doc.querySelector('[data-remote-check=lab]');
  const identity = el('workspace-identity').textContent;
  doc.querySelector('a[href="#/remotes"]').click();
  const signIn = () => doc.querySelector('[data-remote-login=lab]');
  await wait('shared address', () => !el('page-remotes').hidden && signIn());
  check(el('remote-management').hidden && !probe(), 'ordinary local account');
  signIn().click();
  for (const [type, value] of [['text','worker'], ['password','Worker-Test-12345']]) {
    await wait(type, () => el('credential-dialog').open && el('credential-input').type === type);
    check(el('credential-title').textContent.includes(executor), 'verified root');
    el('credential-input').value = value;
    el('credential-form').requestSubmit();
  }
  await wait('sign in', () => probe() && locationStatus().includes('Free'));
  probe().click();
  await wait('access', () => !probe().disabled);
  check(locationStatus().includes('Compute access granted') && locationStatus().includes('0/1'), 'free quota');
  doc.querySelector('a[href="#/analysis"]').click();
  await wait('source', () => !el('page-analysis').hidden && options('target').includes('lab'));
  input('csv', 'group,value\nEast,2\nEast,8\n');
  await save(); await click('build');
  const capsule = field('capsule').value;
  check(capsule && !options('runs').length && field('delegate').hidden, 'no automatic run');
  field('target').value = 'lab';
  field('target').dispatchEvent(new Event('change', {bubbles:true}));
  await click('review');
  check(['Free', 'worker', '0/1', '0/3', capsule, executor, 'All raw inputs'].every(
    item => field('scope').textContent.includes(item)) && field('delegate').getClientRects().length, 'review scope');
  let accept = false, prompts = 0;
  doc.defaultView.confirm = msg => {
    check([capsule, 'worker', executor, 'https://'].every(item => msg.includes(item)), 'confirm destination');
    prompts++;
    return accept;
  };
  await click('delegate');
  check(prompts === 1 && !field('run-id').value, 'declined');
  await observe({probe:'declined', capsule});
  accept = true;
  await click('delegate');
  const run = field('run-id').value;
  check(prompts === 2 && run && !field('collect').hidden && field('delegate').hidden, 'receipt');
  await observe({probe:'submitted', run});
  await logout();
  await login('Alice');
  await wait('reload', () => options('capsules').includes(capsule) && options('target').includes('lab'));
  check(!field('run-id').value && !options('runs').length, 'no run collected automatically');
  input('capsule', options('capsules')[0]);
  field('target').value = 'lab';
  field('target').dispatchEvent(new Event('change', {bubbles:true}));
  await click('review');
  check(field('run-id').value === run && !field('collect').hidden && field('delegate').hidden &&
        field('scope').textContent.includes('1/1'), 'pending run available at quota');
  for (let attempt = 0; attempt < 15 && !field('collect').hidden; attempt++) {
    await click('collect');
    if (!field('collect').hidden) await new Promise(resolve => setTimeout(resolve, 150));
  }
  check(field('remote-status').textContent.includes('Collected') && options('runs').join() === run, 'manual collection');
  await observe({probe:'collected'});
  await click('review');
  check(field('scope').textContent.includes('No compute grant') && field('delegate').hidden, 'revocation');
  await click('lookup');
  const view = await result();
  check(identity === el('workspace-identity').textContent && doc.location.origin === location.origin, 'local workspace');
  await observe({run:view.run, capsule:view.capsule, rows:view.rows, actor:el('whoami').textContent});
"""


@pytest.mark.parametrize("live_studio", [_delegate], indirect=True, ids=["free-https"])
def test_studio_review_delegate_collect_and_revoke(live_studio, receiver, tmp_path, record_property):
    observations, resume, _, _ = live_studio
    peer = receiver
    incoming = peer.accounts.data_root / "incoming"
    review = observations.get(timeout=45)
    assert review.get("probe") == "declined", review
    capsule = review["capsule"]
    assert peer.calls.count("auth.login") == 1 and peer.calls.count("compute.access") == 2
    assert "submit" not in peer.calls and not incoming.exists()
    resume.set()
    receipt = observations.get(timeout=35)
    assert receipt.get("probe") == "submitted", receipt
    run = receipt["run"]
    assert peer.calls.count("submit") == 1 and "status" not in peer.calls and "fetch" not in peer.calls
    assert not list((tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json"))
    resume.set()
    assert (stage := observations.get(timeout=35)) == {"probe": "collected"}, stage
    usage = compute_usage(peer.accounts, peer.root_id, "worker")["usage"]
    assert usage["accepted_runs"] == 1 and usage["recorded_steps"] == 3
    assert peer.calls.count("submit") == peer.calls.count("fetch") == 1
    source, = (tmp_path / "data/analysis").glob(f"*/capsules/{capsule}/runs/{run}.json")
    destination, = incoming.glob(f"*/capsules/{capsule}/runs/{run}.json")
    assert source.read_bytes() == destination.read_bytes()
    peer.accounts.set_compute_grant("worker", peer.root_id, granted=False, actor="supervisor")
    resume.set()
    assert (done := observations.get(timeout=30)) == {
        "actor": "alice", "capsule": capsule, "run": run, "rows": [["East", "2", "10", "5"]]}, done
    assert peer.calls[-1] == "compute.access" and peer.calls.count("fetch") == 1
    record_property("studio_delegation", json.dumps({
        **done, "source": root_fingerprint(tmp_path), "destination": peer.root_id, "receiver": "worker",
        "requests": peer.calls, "usage": usage, "declined_before_submit": True, "revoked_before_lookup": True,
        "recovered_at_quota": True,
        "record_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    }))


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

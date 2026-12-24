"""Use two actual Studio roots and a temporary loopback TLS certificate."""

import json
import socket
from types import SimpleNamespace

import pytest

from operon.accounts import Accounts
from operon.root_maintenance import tls_rotate
from operon.root_remote import RemoteAdapter
from operon.root_state import root_fingerprint
from src.web.v0 import create_app
from test_studio_analysis_live import _serve_studio, live_studio, studio_chrome


@pytest.fixture
def compute_service(tmp_path, monkeypatch):
    root = tmp_path / "compute service"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("supervisor", "owner", password="Supervisor-Test-12345")
    accounts.create("worker", "agent", password="Worker-Test-12345")
    tls_rotate(root / "data")
    tls = root / "data/tls"
    monkeypatch.setenv("SSL_CERT_FILE", str(tls / "ca.pem"))
    root_id = RemoteAdapter(root, accounts.data_root).local_root_id()
    peer = SimpleNamespace(root=root, root_id=root_id, accounts=accounts, calls=[], requests=0)
    app = create_app(root)

    @app.middleware("http")
    async def observe(request, call_next):
        # Count even rejected requests. Keep credential and session values out of the trace.
        peer.requests += 1
        assert request.url.scheme == "https" and request.method == "POST"
        assert request.url.path == "/api/compute/access" and not request.url.query
        assert not {"cookie", "authorization", "referer"}.intersection(request.headers)
        data = await request.json()
        method = data["method"]
        assert set(data) == {"method", "params", "root_id"}
        assert data["root_id"] == ("" if method == "root.info" else peer.root_id)
        assert set(data["params"]) == {
            "root.info": set(),
            "auth.login": {"account", "password"},
            "compute.access": {"remote_session"},
            "auth.logout": {"remote_session", "expected_root_id", "expected_account", "expected_expires_at"},
        }[method]
        payload = json.dumps(data)
        if "local-only" in payload or "cap_" in payload:
            pytest.fail("Local analysis data appeared at the peer", pytrace=False)
        peer.calls.append(method)
        return await call_next(request)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        peer.address = f"https://127.0.0.1:{sock.getsockname()[1]}/"
        with _serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"), ssl_keyfile=str(tls / "server.key")):
            yield peer


def _connect(request):
    peer = request.getfixturevalue("compute_service")
    return f"const service = {json.dumps(peer.address)}, executor = {json.dumps(peer.root_id)};\n" + CONNECT


CONNECT = r"""
  const el = id => doc.getElementById(id);
  const locations = () => doc.querySelector('a[href="#/remotes"]').click();
  const signIn = () => doc.querySelector('[data-remote-login=lab]:not([data-remote-account])');
  const probe = () => doc.querySelector('[data-remote-check=lab]');
  const signOut = () => doc.querySelector('[data-remote-logout=lab][data-remote-account=worker]');
  const status = () => doc.querySelector('[data-remote-status=lab]')?.innerText || '';
  const local = () => el('workspace-identity').textContent.split(' · ').slice(1).join(' · ');
  const observedGrants = [];
  const targets = new Set();
  const recordGrant = expected => {
    const actual = status().includes('Compute access granted') ? true : status().includes('No compute grant') ? false : null;
    check(actual === expected, 'unexpected access state');
    observedGrants.push(actual);
  };
  const credentials = async () => {
    for (const [type, value] of [['text','worker'], ['password','Worker-Test-12345']]) {
      await wait('verified ' + type + ' prompt', () => el('credential-dialog').open && el('credential-input').type === type);
      check(el('credential-title').textContent.includes(executor) &&
            el('credential-title').textContent.includes(new URL(service).host), 'destination identity');
      el('credential-input').value = value;
      el('credential-form').requestSubmit();
    }
    await wait('sign in', () => probe() && signOut());
    check(!el('credential-input').value && !el('credential-dialog').open, 'clear credentials');
  };
  const boundary = () => {
    check(doc.location.origin === location.origin && !el('page-remotes').hidden &&
          !doc.querySelector('#remote-rows a, [data-remote-workspace], #workspace-panel'), 'unexpected navigation');
    const available = Array.from(el('run-target').options).map(o => o.value).filter(Boolean);
    check(available.join() === 'local' && !el('run-target').value, 'remote execution unavailable');
    check(!field('transfer').open && !field('target').value && field('review').disabled, 'no implicit review');
    check(options('target').join() === (probe() ? 'lab' : ''), 'review only with current HTTPS sign-in');
    available.forEach(target => targets.add(target));
    check(!el('remote-rows').innerText.includes('local-only'), 'input in connection view');
  };
  const recheck = async granted => {
    probe().click();
    await wait('check access', () => !probe().disabled);
    recordGrant(granted);
    check(status().includes('No plan sent'), 'access check without submission');
    boundary();
  };
  const disconnect = async () => {
    let question;
    doc.defaultView.confirm = msg => { question = msg; return false; };
    const language = value => {
      el('lang').value = value;
      el('lang').dispatchEvent(new Event('change', {bubbles:true}));
    };
    language('zh');
    signOut().click();
    check(['worker', 'lab', '下一步前停止', '已完成的结果'].every(s => question?.includes(s)),
          'show effect of revoking a running HTTPS session before confirmation');
    language('en');
    check(signOut() && probe(), 'declining keeps the current account');
    doc.defaultView.confirm = msg => {
      question = msg;
      return msg.includes('worker') && msg.includes('lab');
    };
    signOut().click();
    check(question.includes('before the next step') && question.includes('Completed results'), 'sign-out warning');
    await wait('sign out', () => !probe() && !signOut() && signIn() && el('remote-status').innerText.includes('Signed out'));
    boundary();
  };
  await logout();
  await login('Owner');
  el('lang').value = 'en';
  el('lang').dispatchEvent(new Event('change', {bubbles:true}));
  const identity = local();
  input('csv', 'group,value\nlocal-only,42\n');
  await save();
  await click('build');
  const capsule = field('capsule').value;
  check(capsule && !options('runs').length, 'local capsule');
  locations();
  await wait('owner management', () => !el('page-remotes').hidden && !el('remote-management').hidden);
  check(!el('remote-channel') && !el('remote-ssh') && !signIn(), 'address first');
  el('remote-name').value = 'lab';
  el('remote-url').value = service;
  el('remote-add').click();
  await wait('destination verified', () => el('credential-dialog').open && signIn());
  check(!probe() && !signOut() && !doc.querySelector('[data-remote-connect=lab]'), 'no implicit sign-in');
  boundary();
  await observe({probe:'verified', capsule, identity});
  await credentials();
  recordGrant(false);
  boundary();
  await observe({probe:'grant'});
  await recheck(true);
  await disconnect();
  check(local() === identity && el('whoami').textContent === 'owner', 'local sign-in unchanged');
  doc.querySelector('a[href="#/analysis"]').click();
  await wait('source capsule', () => !el('page-analysis').hidden && options('capsules').includes(capsule));
  check(field('csv').value.includes('local-only') && !options('runs').length, 'local draft and history');
  await logout();
  await login('Alice');
  locations();
  await wait('shared address', () => !el('page-remotes').hidden && signIn());
  check(!probe() && !signOut() && el('remote-management').hidden && !doc.querySelector('[data-remote-remove=lab]'),
    'ordinary account cannot inherit owner sign-in or manage address');
  signIn().click();
  await credentials();
  recordGrant(true);
  boundary();
  await observe({probe:'revoke'});
  await recheck(false);
  await disconnect();
  await observe({signedOut:!probe() && !signOut(), actor:el('whoami').textContent, grants:observedGrants, targets:[...targets]});
"""


@pytest.mark.parametrize("live_studio", [_connect], indirect=True, ids=["two-roots"])
def test_studio_https_verifies_identity_and_rechecks_grants_without_submission(
        live_studio, compute_service, tmp_path, record_property):
    peer = compute_service
    observations, resume, _, _ = live_studio

    def revoked():
        return sorted(bool(item["revoked_at"]) for item in peer.accounts._load_remote_sessions()["sessions"].values())

    verified = observations.get(timeout=45)
    assert verified.get("probe") == "verified", verified
    assert verified["identity"] == root_fingerprint(tmp_path) + " · owner"
    assert verified["capsule"].startswith("cap_") and not revoked()
    assert peer.calls == ["root.info"]
    resume.set()
    for grant in (True, False):
        stage = observations.get(timeout=35)
        assert stage == {"probe": "grant" if grant else "revoke"}, stage
        assert revoked() == ([False] if grant else [False, True])
        peer.accounts.set_compute_grant("worker", peer.root_id, granted=grant, actor="supervisor")
        resume.set()
    done = observations.get(timeout=30)
    assert done == {"signedOut": True, "actor": "alice", "grants": [False, True, True, False], "targets": ["local"]}, done
    assert revoked() == [True, True]
    sequence = ["root.info", "auth.login", "root.info", "compute.access", "root.info", "auth.logout"]
    assert peer.calls == ["root.info", *sequence, *sequence]
    assert peer.requests == len(peer.calls)
    for name in ("analysis", "incoming"):
        assert not (peer.root / "data" / name).exists()
    assert not (tmp_path / "data/incoming").exists()
    assert not list((tmp_path / "secrets/remote-sessions").glob("*.json"))
    record_property("https_compute", json.dumps({
        "source": root_fingerprint(tmp_path), "destination": peer.root_id, "local_capsule": verified["capsule"],
        "grants": done["grants"], "run_targets": done["targets"], "requests": peer.calls, "revoked": revoked(),
        "signout_warnings": ["zh", "en"], "declined_before_signout": True,
        "destination_analysis": (peer.root / "data/analysis").exists(),
        "destination_incoming": (peer.root / "data/incoming").exists(),
    }))

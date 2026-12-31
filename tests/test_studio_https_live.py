"""Use two actual Studio roots and a temporary loopback TLS certificate."""

import json
import socket
from types import SimpleNamespace

import pytest

from operonsi.accounts import Accounts
from operonsi.root_maintenance import tls_rotate
from operonsi.root_remote import RemoteAdapter, RemoteError
from operonsi.root_state import root_fingerprint
from src.web.v0 import create_app
from test_studio_analysis_live import _serve_studio, live_studio, studio_chrome
from test_studio_canvas_capsule_live import BUILD, CHART, CSV, SETUP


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
    path = peer.root.parent / "owner-test.csv"
    path.write_text(CSV.replace("北店", "local-only", 1), encoding="utf-8")
    setup = SETUP.replace("await bindFixture('csv', csv);", f"await bindPath({json.dumps(str(path))}, 'csv');")
    return (f"const service = {json.dumps(peer.address)}, executor = {json.dumps(peer.root_id)};\n"
            "await logout(); await login('Owner', 'canvas');\n" + setup + CHART + BUILD + CONNECT)


CONNECT = r"""
  const el = id => doc.getElementById(id);
  const remove = () => doc.querySelector('[data-remote-remove=lab]');
  const signIn = () => doc.querySelector('[data-remote-login=lab]:not([data-remote-account])');
  const probe = () => doc.querySelector('[data-remote-check=lab]');
  const signOut = () => doc.querySelector('[data-remote-logout=lab][data-remote-account=worker]');
  const status = () => doc.querySelector('[data-remote-status=lab]')?.innerText || '';
  const local = () => el('workspace-identity').textContent.split(' · ').slice(1).join(' · ');
  const observed = [];
  const targets = new Set();
  const recordAccess = () => {
    check(/Ready to submit|可提交委托/.test(status()), 'active account ready to submit');
    observed.push(true);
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
    check(!dialog.open && !calls('review').length && !calls('delegate').length &&
      !calls('submit').length && !receipt.dataset.run, 'no implicit review or execution');
    available.forEach(target => targets.add(target));
    check(!el('remote-rows').innerText.includes('local-only'), 'input in connection view');
  };
  const recheck = async () => {
    probe().click();
    await wait('check access', () => !probe().disabled);
    recordAccess();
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
  async function register(account) {
    await workspacePage('remotes');
    await wait('personal locations', () => visible(el('remote-add')) && local().endsWith(' · ' + account));
    check(!el('remote-channel') && !el('remote-ssh') && !signIn() && !probe() && !signOut() && !remove() &&
      !el('remote-rows').innerText.includes(new URL(service).host), 'no other account address or sign-in');
    edit(el('remote-name'), 'lab');
    edit(el('remote-url'), service);
    el('remote-add').click();
    await wait('destination verified', () => el('credential-dialog').open && signIn() && remove());
    check(!probe() && !signOut() && !doc.querySelector('[data-remote-connect=lab]'), 'no implicit sign-in');
    boundary();
    await observe({probe:'verified', actor:account, capsule:account === 'owner' ? capsule : null, identity:local()});
    await credentials();
  }
  async function reviewTargets(expected) {
    await workspacePage('canvas');
    await wait('same draft', () => visible(c('submit')) && c('revision').textContent.trim() === saved);
    press('submit');
    await wait('frozen preview', preview);
    check(dialog.textContent.includes(capsule) && c('target').value === 'local' &&
      Array.from(c('target').options, o => o.value).join() === expected && !calls('review').length,
      'remote review option only while signed in, no implicit selection');
    press('close-review');
  }
  check(capsule && !receipt.dataset.run && c('target').length === 1 && c('target').value === 'local',
    'unsubmitted local capsule before connection');
  press('close-review');
  await workspacePage('preferences');
  edit(el('lang'), 'en');
  await register('owner');
  const identity = local();
  recordAccess();
  boundary();
  await recheck();
  await reviewTargets('local,lab');
  await workspacePage('remotes');
  await wait('current remote account', () => visible(signOut()) && visible(probe()));
  await disconnect();
  check(local() === identity && el('whoami').textContent === 'owner', 'local sign-in unchanged');
  await reviewTargets('local');
  q('.workflow-node[data-node="n1"]').click();
  check(fileField('csv')?.value.endsWith('owner-test.csv') && !c('job-list').querySelector('[data-run]'),
    'local draft and history unchanged');
  await logout();
  await login('Alice', 'canvas');
  await register('alice');
  recordAccess();
  boundary();
  await recheck();
  await disconnect();
  doc.defaultView.confirm = msg => msg.includes('lab');
  remove().click();
  await wait('personal address removed', () => !remove() && !signIn());
  await observe({signedOut:!probe() && !signOut(), actor:el('whoami').textContent, checks:observed, targets:[...targets]});
"""


@pytest.mark.parametrize("live_studio", [_connect], indirect=True, ids=["two-roots"])
def test_studio_https_verifies_identity_and_rechecks_access_without_submission(
        live_studio, compute_service, tmp_path, record_property):
    peer = compute_service
    observations, resume, accounts, _ = live_studio

    def revoked():
        return sorted(bool(item["revoked_at"]) for item in peer.accounts._load_remote_sessions()["sessions"].values())

    verified = observations.get(timeout=45)
    assert verified.get("probe") == "verified", verified
    assert verified["actor"] == "owner" and verified["identity"] == root_fingerprint(tmp_path) + " · owner"
    assert verified["capsule"].startswith("cap_") and not revoked()
    assert peer.calls == ["root.info"]
    capsule, = (tmp_path / "data/analysis").glob(f"*/capsules/{verified['capsule']}")
    frozen = (capsule / "plan.json").read_bytes()
    assert b"local-only" in frozen and not list((capsule / "runs").glob("*.json"))
    accounts.create("curator", "admin")
    admin = RemoteAdapter(tmp_path, tmp_path / "data", actor="curator")
    assert not admin.list()
    with pytest.raises(RemoteError) as admin_denied:
        admin.remove("lab")
    assert admin_denied.value.code == "remote_unknown"
    owner = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner")
    alice = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    assert not alice.list()
    with pytest.raises(RemoteError) as denied:
        alice.remove("lab")
    assert denied.value.code == "remote_unknown"
    saved = owner.get("lab")
    assert saved["root_id"] == peer.root_id and not saved["accounts"]
    sequence = ["root.info", "auth.login", "root.info", "compute.access", "root.info", "auth.logout"]
    resume.set()
    for index in range(2):
        if index:
            second = observations.get(timeout=35)
            assert second == dict(verified, actor="alice", capsule=None,
                                  identity=root_fingerprint(tmp_path) + " · alice"), second
            assert revoked() == [True] and peer.calls == ["root.info", *sequence, "root.info"]
            own = alice.get("lab")
            assert own["profile_id"] != saved["profile_id"] and not own["accounts"]
            assert own["root_id"] == peer.root_id and own["verified_address"] == peer.address
            with pytest.raises(RemoteError) as duplicate:
                alice.add("lab", "https", target="https://localhost/")
            assert duplicate.value.code == "remote_exists" and alice.get("lab") == own
            resume.set()
    done = observations.get(timeout=30)
    assert done == {"signedOut": True, "actor": "alice", "checks": [True]*4, "targets": ["local"]}, done
    assert revoked() == [True, True]
    assert peer.calls == ["root.info", *sequence] * 2
    assert not alice.list() and not admin.list() and owner.get("lab") == saved
    assert (capsule / "plan.json").read_bytes() == frozen and not list((capsule / "runs").glob("*.json"))
    assert peer.requests == len(peer.calls)
    for name in ("analysis", "incoming"):
        assert not (peer.root / "data" / name).exists()
    assert not (tmp_path / "data/incoming").exists()
    assert not list((tmp_path / "secrets/remote-sessions").glob("*.json"))
    record_property("https_compute", json.dumps({
        "source": root_fingerprint(tmp_path), "destination": peer.root_id, "local_capsule": verified["capsule"],
        "checks": done["checks"], "run_targets": done["targets"], "requests": peer.calls, "revoked": revoked(),
        "signout_warnings": ["zh", "en"], "declined_before_signout": True,
        "verified_local_accounts": ["owner", "alice"], "isolated_alias": "lab",
        "foreign_remove": {"agent": denied.value.code, "admin": admin_denied.value.code},
        "duplicate_add": duplicate.value.code, "source_plan_unchanged": True,
        "owner_profile_preserved": True, "alice_profile_removed": True,
        "destination_analysis": (peer.root / "data/analysis").exists(),
        "destination_incoming": (peer.root / "data/incoming").exists(),
    }))

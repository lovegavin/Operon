"""Local-only OpenSSH interoperability for the Studio identity and sign-in controls.

The ephemeral SSH server accepts one fixed Operon entry point and, by default,
only four identity methods. No system users, shell or file service are exposed.
"""

import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
import threading
from types import SimpleNamespace

import httpx
import paramiko
import pytest

from operon.accounts import Accounts
from operon.root_state import root_fingerprint
from test_analysis_http_mcp import gateway
from test_studio_analysis_live import live_studio, studio_chrome


ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux OpenSSH client fixture")
ALLOWED = {"root.info": set(), "auth.login": {"account", "password"}, "compute.access": {"remote_session"},
           "auth.logout": {"remote_session", "expected_root_id", "expected_account", "expected_expires_at"}}


class IdentityService(paramiko.ServerInterface):
    def __init__(self, public_key):
        self.key = public_key
        self.requested = threading.Event()

    def get_allowed_auths(self, username):
        return "publickey"

    def check_auth_publickey(self, username, key):
        if username == "tester" and key == self.key:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        if kind == "session" and chanid == 0:
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        if command != b"bash -lc 'exec operon __remote-exec'":
            return False
        self.requested.set()
        return True


def _handle(client, peer):
    service = IdentityService(peer.key)
    with paramiko.Transport(client) as transport:
        host = peer.host
        transport.add_server_key(host)
        try:
            transport.start_server(server=service)
        except EOFError:
            if host != peer.pinned_host:
                return  # OpenSSH may close the stream during host key verification.
            raise
        channel = transport.accept(5)
        if channel is None:
            return  # A client can decline an unknown host key before opening a channel.
        with channel:
            assert service.requested.wait(5)
            channel.settimeout(8)
            message = channel.makefile("rb").read(16384)
            request = json.loads(message)
            method = request["method"]
            if method in ALLOWED:
                assert set(request["params"]) == ALLOWED[method]
            else:
                assert peer.workspace is not None
                peer.workspace(method, request["params"])
            peer.calls.append(method)
            # Never evaluate the requested command. This is a fixed, local, preselected process.
            result = subprocess.run([sys.executable, "-B", "-m", "operon.entry", "--root", peer.root,
                                     "__remote-exec"], cwd=ROOT, input=message,
                                    capture_output=True, timeout=10, check=True)
            if method not in ALLOWED:
                peer.workspace(method, request["params"], result.stdout)
            channel.sendall(result.stdout)
            channel.shutdown_write()
            channel.send_exit_status(result.returncode)


@pytest.fixture(autouse=True)
def ssh_peer(tmp_path, monkeypatch):
    ssh = shutil.which("ssh", path="/usr/bin:/bin")
    if not ssh:
        pytest.skip("OpenSSH required")
    for name in ("OPERON_DATA", "OPERON_ROOT", "OPERON_DATA_ROOT", "OPERON_SECRETS", "SSH_AUTH_SOCK"):
        monkeypatch.delenv(name, raising=False)
    client_key = paramiko.ECDSAKey.generate()
    peer = SimpleNamespace(root=tmp_path / "peer workspace", host=paramiko.ECDSAKey.generate(),
                           key=paramiko.ECDSAKey(data=client_key.asbytes()), calls=[], workspace=None)
    peer.pinned_host = peer.host
    peer.accounts = Accounts(peer.root / "data", peer.root / "secrets")
    peer.accounts.create("operator", "owner", password="Operator-Test-12345")
    peer.accounts.create("reviewer", "agent", password="Reviewer-Test-12345")
    peer.accounts.create("worker", "agent", password="Worker-Test-12345")
    tools = tmp_path / "client"
    tools.mkdir()
    key = tools / "临时 身份"
    client_key.write_private_key_file(str(key))
    key.chmod(0o600)
    hosts = tools / "hosts"
    hosts.write_text("operon-test " + peer.host.get_name() + " " + peer.host.get_base64() + "\n", encoding="ascii")
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        listener.listen()
        listener.settimeout(.2)
        config = tools / "config"
        config.write_text(
            f"Host {HOST}\nHostName {HOST}\nPort {listener.getsockname()[1]}\n"
            f'HostKeyAlias operon-test\nUserKnownHostsFile "{hosts}"\nGlobalKnownHostsFile none\n'
            f'IdentitiesOnly yes\nIdentityFile "{key}"\nIdentityAgent none\n'
            "PreferredAuthentications publickey\nUpdateHostKeys no\n", encoding="utf-8")
        # OpenSSH looks up the user's home via passwd. Supply a private config with -F instead.
        binary = tools / "ssh"
        binary.write_text('#!/bin/sh\nexec ' + shlex.join([ssh, "-F", str(config)]) + ' "$@"\n')
        binary.chmod(0o700)
        monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
        assert Path(shutil.which("ssh")) == binary
        stop = threading.Event()
        errors = []

        def serve():
            while not stop.is_set():
                try:
                    client, address = listener.accept()
                except TimeoutError:
                    continue
                try:
                    with client:
                        assert address[0] == HOST
                        _handle(client, peer)
                except Exception as exc:
                    errors.append(type(exc).__name__)

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        try:
            yield peer
        finally:
            stop.set()
            worker.join(12)
            assert not worker.is_alive() and not errors, errors
            assert not (peer.root / "data/incoming").exists()
            if peer.workspace is None:
                assert not (peer.root / "data/analysis").exists()


def _public(data):
    raw = json.dumps(data, ensure_ascii=False)
    if any(value in raw for value in ("session_token", "actor_sessions", "临时 身份",
                                      "Worker-Test", "Reviewer-Test", "Operator-Test", "PRIVATE KEY")):
        pytest.fail("Public SSH response includes private fields", pytrace=False)
    return data


def _check(data, peer, *, granted=False):
    assert _public(data) == {
        "name": "lab", "root_id": root_fingerprint(peer.root), "account": "worker", "signed_in": True,
        "compute_granted": granted, "analysis_submission": False, "quota": None, "cost": None,
        "plan_sent": False, "next_action": None,
    }


def _legacy_capsule(tmp_path, actor):
    from operon.capsules.build import build_capsule
    from legacy_graph_fixture import seed_graph
    from test_root_remote import _target_resolver, _targets_graph

    seed_graph(tmp_path / "data", _targets_graph(), created_by=actor)
    return build_capsule(tmp_path / "data", "demo", created_by=actor, resolver=_target_resolver)["capsule_id"]


@pytest.mark.parametrize("gateway", [("remote.check,remote.show", False)], indirect=True)
def test_ssh_cli_and_http_signin_isolation_and_reconnect(ssh_peer, gateway, tmp_path):
    _, client, cli, _ = gateway
    peer = ssh_peer
    profile = _public(cli("remote", "add", "--channel", "ssh", "--name", "lab",
                          "--ssh-user", "tester", "--ssh-host", HOST))
    assert profile["root_id"] == root_fingerprint(peer.root)
    assert profile["state"] == "sign_in_required" and profile["identity_verified"]
    assert cli("remote", "connect", "lab")["root_id"] == profile["root_id"]
    assert peer.calls == ["root.info"] * 2

    def api(action, **args):
        response = client.post("/api/execute", json={"command": "remote." + action, "args": args})
        return _public(response.raise_for_status().json())

    initial = api("show", name="lab")["result"]
    assert not {"identity", "remote_root", "exec", "password"}.intersection(initial)
    assert initial == cli("remote", "show", "lab")
    assert initial["accounts"] == {} and initial["next_action"] == "remote.login"
    assert peer.calls == ["root.info"] * 2
    _public(cli("remote", "login", "lab", "--username", "worker", "--password-stdin",
                stdin="Worker-Test-12345\n"))
    assert peer.calls[-2:] == ["root.info", "auth.login"]
    _check(api("check", name="lab")["result"], peer)
    _check(cli("remote", "check", "lab"), peer)
    assert peer.calls[-4:] == ["root.info", "compute.access"] * 2
    capsule = _legacy_capsule(tmp_path, "owner")
    for granted in (False, True):
        if granted:
            peer.accounts.set_compute_grant("worker", profile["root_id"], granted=True, actor="operator")
            _check(api("check", name="lab")["result"], peer, granted=True)
        prior = list(peer.calls)
        local, remote = _public(cli("root", "targets"))["targets"]
        assert local["selectable"] and remote["logged_in"] and remote["identity_verified"]
        assert remote["state"] == "saved" and remote["next_action"] == "remote.check"
        assert not remote["selectable"] and not remote["ok"]
        denied = client.post("/api/execute", json={"command": "remote.run", "args": {
            "name": "lab", "capsule": capsule, "expected_root_id": remote["root_id"], "expected_account": "worker",
        }})
        assert denied.status_code == 404 and denied.json()["error"]["code"] == "unknown_command"
        assert peer.calls == prior
    peer.accounts.set_compute_grant("worker", profile["root_id"], granted=False, actor="operator")
    _public(cli("remote", "login", "lab", "--username", "reviewer", "--password-stdin",
                stdin="Reviewer-Test-12345\n"))
    prior = list(peer.calls)
    selected = api("show", name="lab")["result"]
    assert selected["account"] == "reviewer" and set(selected["accounts"]) == {"reviewer", "worker"}
    assert api("use", name="lab", account="worker")["result"]["account"] == "worker"
    assert _public(cli("remote", "list"))["profiles"][0]["account"] == "worker"
    assert prior == peer.calls
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    separate = _public(cli("remote", "show", "lab"))
    assert separate["root_id"] == profile["root_id"] and not separate["account"] and not separate["accounts"]
    assert api("show", name="lab")["result"]["account"] == "worker"

    before = list(peer.calls)
    peer.host = paramiko.ECDSAKey.generate()
    assert api("check", name="lab")["error"]["code"] == "remote_unreachable"
    assert peer.calls == before
    peer.host = peer.pinned_host
    original = peer.root
    peer.root = tmp_path / "other workspace"
    Accounts(peer.root / "data", peer.root / "secrets").create("other", "owner", password="Other-Test-12345")
    assert api("check", name="lab")["error"]["code"] == "root_identity_mismatch"
    assert peer.calls == before + ["root.info"]
    peer.root = original
    _check(api("check", name="lab")["result"], peer)
    peer.accounts.disable("worker")
    assert api("check", name="lab")["error"]["code"] in {"remote_session_invalid", "remote_session_revoked"}
    assert api("remove", name="lab")["result"]["removed"] == "lab"
    assert not cli("remote", "list")["profiles"]
    assert not (tmp_path / "data/analysis").exists()


STUDIO_LOGIN = r"""
  const el = id => doc.getElementById(id);
  const signIn = () => doc.querySelector('[data-remote-login=lab]:not([data-remote-account])');
  const probe = () => doc.querySelector('[data-remote-check=lab]');
  const locations = () => doc.querySelector('a[href="#/remotes"]').click();
  await logout();
  await login('Owner');
  locations();
  await wait('location management', () => !el('page-remotes').hidden && !el('remote-management').hidden);
  el('remote-name').value = 'lab';
  check(!el('remote-service').hidden && el('remote-ssh').hidden, 'address first');
  el('remote-channel').click();
  check(el('remote-service').hidden && !el('remote-ssh').hidden, 'advanced SSH settings');
  el('remote-ssh-host').value = '127.0.0.1';
  el('remote-ssh-user').value = 'tester';
  el('remote-add').click();
  await wait('verified identity', () => signIn());
  check(!probe() && el('remote-rows').textContent.includes('tester@127.0.0.1'), 'not auto signed in');
  check(!el('remote-channel').checked && el('remote-ssh').hidden && !el('remote-service').hidden, 'next location');
  doc.querySelector('a[href="#/analysis"]').click();
  await wait('analysis page', () => !el('page-analysis').hidden);
  await logout();
  await login('Alice');
  const workspace = () => el('workspace-identity').textContent.split(' · ').slice(1).join(' · ');
  const original = workspace();
  el('lang').value = 'en';
  el('lang').dispatchEvent(new Event('change', {bubbles:true}));
  locations();
  await wait('shared location', () => !el('page-remotes').hidden && signIn());
  check(el('remote-management').hidden && !doc.querySelector('[data-remote-remove=lab]'), 'agent controls');
  signIn().click();
  for (const [type, value] of [['text','worker'],['password','Worker-Test-12345']]) {
    await wait(type, () => el('credential-dialog').open && el('credential-input').type === type);
    el('credential-input').value = value;
    el('credential-form').requestSubmit();
  }
  await wait('signed in to test peer', () => probe());
  check(!el('credential-input').value, 'clear credential dialog');
  check(!el('workspace-panel') && !doc.querySelector('[data-remote-workspace], #remote-rows a'), 'no workspace controls');
"""


STUDIO_CHECK = STUDIO_LOGIN + r"""
  probe().click();
  await wait('check sign in', () => !probe().disabled);
  const status = el('remote-rows').textContent;
  check(['Signed in as worker', 'No compute grant', 'No plan sent', 'submission unavailable']
    .every(label => status.includes(label)), 'access check');
  check(workspace() === original && original.endsWith(' · alice'), 'no workspace switch');
  doc.querySelector('a[href="#/analysis"]').click();
  await wait('local analysis', () => !el('page-analysis').hidden && options('target').includes('lab'));
  input('csv', 'group,value\nlocal-only,42\n');
  await save();
  await click('build');
  check(!field('target').value && field('review').disabled, 'no default destination');
  field('target').value = 'lab';
  field('target').dispatchEvent(new Event('change', {bubbles:true}));
  await click('review');
  const summary = field('scope').textContent;
  check(!field('scope').hidden && !summary.includes('local-only') &&
    ['Signed in as worker', 'No compute grant', 'No plan sent', 'submission unavailable']
      .every(label => summary.includes(label)), 'review without transferring inputs');
  check(!field('run-id').value && !options('runs').length, 'no local run during review');
  check(el('run-target').querySelector('option[value=local]'), 'local run remains selectable');
  await observe({actor:el('whoami').textContent, identity:original, status,
                 displayedForRun:!!el('run-target').querySelector('option[value=lab]')});
"""


@pytest.mark.parametrize("live_studio", [STUDIO_CHECK], indirect=True, ids=["ssh"])
def test_studio_ssh_identity_and_agent_signin(ssh_peer, live_studio, tmp_path, record_property):
    observations, _, _, url = live_studio
    result = _public(observations.get(timeout=45))
    assert result.get("actor") == "alice", result
    assert root_fingerprint(tmp_path) in result["identity"]
    assert root_fingerprint(ssh_peer.root) in result["status"]
    record_property("ssh_displayed_in_run_selector", result["displayedForRun"])
    assert result["displayedForRun"] is False
    assert ssh_peer.calls == ["root.info", "root.info", "auth.login"] + ["root.info", "compute.access"] * 2
    with httpx.Client(base_url=url, trust_env=False) as web:
        session = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
        web.headers["Authorization"] = "Bearer " + session.raise_for_status().json()["token"]
        answer = web.post("/api/execute", json={"command": "remote.check", "args": {"name": "lab"}})
        _check(answer.raise_for_status().json()["result"], ssh_peer)


WINDOWS_CHECK = """
import json
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, sys.argv[1])
import test_codex_mcp_live as client
client.CODEX = sys.argv[2]
with tempfile.TemporaryDirectory() as tmp:
    with client._codex(json.load(sys.stdin), Path(tmp), family="remote") as (tools, call):
        capsule = sys.argv[3]
        assert set(tools) == {"remote__show", "remote__check"}
        profile, access = [client._payload(call(verb, name="lab")) for verb in ("show", "check")]
        if capsule:
            denied = call("run", name="lab", capsule=capsule, expected_root_id=profile["root_id"],
                          expected_account=profile["account"])
            assert denied["isError"]
            assert json.loads(denied["content"][0]["text"])["error"]["code"] == "tool_unknown"
        print(json.dumps([profile, access]))
"""


@pytest.mark.skipif(not os.getenv("OPERON_TEST_WINDOWS_PYTHON") or not os.getenv("OPERON_TEST_WINDOWS_CODEX"),
                    reason="Set OPERON_TEST_WINDOWS_PYTHON and OPERON_TEST_WINDOWS_CODEX from WSL")
@pytest.mark.parametrize(("gateway", "with_run"), [
    (("remote.check,remote.show", False), False),
    (("remote.check,remote.show", False), True),
], indirect=["gateway"], ids=["read-only", "grant-without-transfer"])
def test_windows_codex_verifies_local_ssh_signin_from_wsl(ssh_peer, gateway, tmp_path, with_run):
    config, admin, cli, key_id = gateway
    _public(cli("remote", "add", "--channel", "ssh", "--name", "lab", "--ssh-user", "tester", "--ssh-host", HOST))
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    _public(cli("remote", "login", "lab", "--username", "worker", "--password-stdin", stdin="Worker-Test-12345\n"))
    saved = _public(cli("remote", "show", "lab"))
    assert saved["account"] == "worker" and saved["root_id"] == root_fingerprint(ssh_peer.root)
    assert saved["logged_in"] and not saved["selectable"] and saved["next_action"] == "remote.check"
    assert ssh_peer.calls == ["root.info", "root.info", "auth.login"]
    capsule = ""
    if with_run:
        ssh_peer.accounts.set_compute_grant("worker", saved["root_id"], granted=True, actor="operator")
        capsule = _legacy_capsule(tmp_path, "alice")
    tests = subprocess.check_output(["wslpath", "-w", str(ROOT / "tests")], text=True).strip()
    process = subprocess.run([os.environ["OPERON_TEST_WINDOWS_PYTHON"], "-B", "-c", WINDOWS_CHECK, tests,
                              os.environ["OPERON_TEST_WINDOWS_CODEX"], capsule], input=json.dumps(config),
                             capture_output=True,
                             timeout=90, encoding="utf-8", errors="replace")
    if process.returncode:
        pytest.fail("Windows Codex could not verify the SSH sign-in: " + process.stderr[-400:], pytrace=False)
    restored, checked = _public(json.loads(process.stdout))
    assert restored == saved
    _check(checked, ssh_peer, granted=with_run)
    assert ssh_peer.calls[-2:] == ["root.info", "compute.access"] and len(ssh_peer.calls) == 5
    cli("logout")
    cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
    cli("mcp-token", "revoke", key_id)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401


STUDIO_SIGNOUT = STUDIO_LOGIN + r"""
  const accountButton = action => doc.querySelector('[data-remote-' + action + '=lab][data-remote-account=worker]');
  const messages = [];
  let approve = false;
  doc.defaultView.confirm = message => { messages.push(message); return approve; };
  const current = () => el('remote-status').textContent;
  check(accountButton('logout') && accountButton('forget'), 'separate sign-out and local forget');
  accountButton('logout').click();
  check(messages.length === 1 && messages[0].includes('worker') && messages[0].includes('lab')
        && accountButton('logout') && probe(), 'cancel remote sign-out');
  approve = true;
  accountButton('logout').click();
  await wait('signed out at peer', () => !probe() && !accountButton('forget') && current().includes('Signed out'));
  check(!accountButton('logout') && !accountButton('use') && signIn(), 'no saved accounts');
  check(workspace() === original && el('whoami').textContent === 'alice', 'still signed in here');
  await observe({lease:'revoked'});
  signIn().click();
  for (const [type, value] of [['text','worker'],['password','Worker-Test-12345']]) {
    await wait(type, () => el('credential-dialog').open && el('credential-input').type === type);
    el('credential-input').value = value;
    el('credential-form').requestSubmit();
  }
  await wait('second sign-in', () => accountButton('forget') && probe());
  el('lang').value = 'zh';
  el('lang').dispatchEvent(new Event('change', {bubbles:true}));
  check(accountButton('logout').textContent.includes('退出远端'), 'Chinese sign-out');
  await observe({lease:'offline'});
  accountButton('logout').click();
  await wait('unconfirmed', () => current().includes('未能确认') && !accountButton('logout').disabled);
  check(!!probe() && accountButton('logout'), 'retry option kept');
  accountButton('forget').click();
  await wait('forgotten locally', () => !probe() && current().includes('仍可能有效'));
  check(messages.length === 4 && messages[3].includes('仍可能有效'), 'local warning');
  check(!accountButton('forget') && !accountButton('logout') && signIn(), 'local sign-in forgotten');
  el('lang').value = 'en';
  el('lang').dispatchEvent(new Event('change', {bubbles:true}));
  check(current().includes('may still be active'), 'translated offline status');
  el('refresh-remotes').click();
  await wait('refresh', () => signIn() && !accountButton('logout'));
  await observe({signedOutAtPeer:true, removedHere:true, actor:el('whoami').textContent});
"""


@pytest.mark.parametrize("live_studio", [STUDIO_SIGNOUT], indirect=True, ids=["ssh-logout"])
def test_studio_ssh_agent_removes_a_single_signin_and_can_forget_it_offline(
        ssh_peer, live_studio, tmp_path, record_property):
    observations, resume, _, _ = live_studio
    directory = tmp_path / "secrets/remote-sessions"

    def revoked():
        return sorted(bool(item["revoked_at"]) for item in ssh_peer.accounts._load_remote_sessions()["sessions"].values())

    first = _public(observations.get(timeout=50))
    assert first == {"lease": "revoked"}
    assert revoked() == [True] and not list(directory.glob("*.json"))
    assert ssh_peer.calls == ["root.info", "root.info", "auth.login", "root.info", "auth.logout"]
    resume.set()
    assert _public(observations.get(timeout=40)) == {"lease": "offline"}
    assert revoked() == [False, True] and len(list(directory.glob("*.json"))) == 1
    assert ssh_peer.calls[-2:] == ["root.info", "auth.login"]
    before = list(ssh_peer.calls)
    ssh_peer.host = paramiko.ECDSAKey.generate()
    resume.set()
    result = _public(observations.get(timeout=40))
    assert result == {"signedOutAtPeer": True, "removedHere": True, "actor": "alice"}
    assert ssh_peer.calls == before
    assert revoked() == [False, True] and not list(directory.glob("*.json"))
    record_property("studio_signout", json.dumps(result))

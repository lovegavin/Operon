"""A compute connection never changes the active Studio workspace."""

import sys

import pytest

from operon.root_remote import RemoteAdapter
from operon.root_state import root_fingerprint
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_ssh_live import HOST, ssh_peer


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux OpenSSH client fixture")


SAVED = r"""
  const el = id => doc.getElementById(id);
  const window_ = doc.defaultView;
  const original = window_.fetch.bind(window_);
  const requests = [];
  window_.fetch = async (url, options) => {
    const body = JSON.parse(options?.body || '{}');
    if (body.command) requests.push(body.command);
    return original(url, options);
  };
  const active = () => doc.querySelector('#remote-rows .remote-account.active .remote-account-name')?.innerText;
  const probe = () => doc.querySelector('[data-remote-check=lab]');
  const status = () => doc.querySelector('[data-remote-status]').innerText;
  const identity = () => el('workspace-identity').textContent.split(' · ').slice(1).join(' · ');
  const local = identity();
  const checkOnly = () => {
    check(!el('workspace-panel') && !doc.querySelector('[data-remote-workspace], #remote-rows a'), 'workspace entry');
    check(!doc.querySelector('#run-target option[value=lab]') && identity() === local, 'changed execution target or workspace');
    check(!requests.some(c => c.startsWith('workspace.') || c === 'analysis.submit' || c === 'remote.run'), 'unexpected work');
  };
  input('csv', 'category,amount\nlocal-only,99\n');
  el('lang').value = 'en';
  el('lang').dispatchEvent(new Event('change', {bubbles:true}));
  await observe({probe:'setup'});
  doc.querySelector('a[href="#/remotes"]').click();
  await wait('saved compute account', () => !el('page-remotes').hidden && active() === 'worker' && probe());
  checkOnly();
  check(!requests.some(c => c.startsWith('remote.')), 'implicit remote check');
"""


SWITCH = SAVED + r"""
  let release, arrived = false;
  const hold = new Promise(done => release = done);
  const transport = window_.fetch;
  window_.fetch = async (url, options) => {
    const reply = await transport(url, options);
    if (JSON.parse(options?.body || '{}').command === 'remote.check' && !arrived) {
      arrived = true;
      await hold;
    }
    return reply;
  };
  probe().click();
  await wait('first check arrived', () => arrived);
  const use = account => doc.querySelector('[data-remote-use=lab][data-remote-account=' + account + ']').click();
  use('reviewer');
  await wait('another account', () => active() === 'reviewer' && probe());
  probe().click();
  await wait('reviewer access', () => !probe().disabled && status().includes('Signed in as reviewer'));
  check(status().includes('No compute grant'), 'different grant');
  release();
  await new Promise(done => setTimeout(done, 150));
  check(status().includes('Signed in as reviewer') && !status().includes('Compute access granted'), 'late reply applied');
  checkOnly();
  use('worker');
  await wait('worker selected', () => active() === 'worker' && probe());
  probe().click();
  await wait('compute grant', () => !probe().disabled && status().includes('Compute access granted'));
  checkOnly();
  await observe({probe:'disable'});
  probe().click();
  await wait('disabled sign-in', () => !probe().disabled && status().includes('Sign-in no longer valid'));
  checkOnly();
  doc.querySelector('a[href="#/analysis"]').click();
  await wait('local draft', () => !el('page-analysis').hidden);
  check(field('csv').value.includes('local-only'), 'local input lost');
  await observe({checks:requests.filter(c => c === 'remote.check').length, actor:el('whoami').textContent});
"""


def _prepare(peer, studio, tmp_path):
    observations, resume, _, _ = studio
    ready = observations.get(timeout=25)
    assert ready == {"probe": "setup"}, ready
    owner = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner")
    owner.add("lab", "ssh", ssh_host=HOST, ssh_user="tester")
    alice = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    alice.login("lab", "Reviewer-Test-12345", username="reviewer")
    alice.login("lab", "Worker-Test-12345", username="worker")
    peer.accounts.set_compute_grant("worker", root_fingerprint(peer.root), granted=True, actor="operator")
    resume.set()
    return alice


@pytest.mark.parametrize("live_studio", [SWITCH], indirect=True, ids=["saved-accounts"])
def test_studio_account_switch_discards_late_access_reply_and_checks_revocation(ssh_peer, live_studio, tmp_path):
    _prepare(ssh_peer, live_studio, tmp_path)
    observations, resume, _, _ = live_studio
    ready = observations.get(timeout=45)
    assert ready == {"probe": "disable"}, ready
    assert ssh_peer.calls.count("compute.access") == 3
    ssh_peer.accounts.disable("worker")
    resume.set()
    result = observations.get(timeout=25)
    assert result == {"checks": 4, "actor": "alice"}, result
    assert set(ssh_peer.calls) == {"root.info", "auth.login", "compute.access"}
    assert not (tmp_path / "data/incoming").exists()
    assert not (tmp_path / "data/analysis").exists()


EXTERNAL = SAVED + r"""
  await observe({probe:'switch'});
  probe().click();
  await wait('external switch', () => !probe().disabled && status().includes('account changed'));
  check(!status().includes('Signed in as'), 'accepted a different account');
  el('refresh-remotes').click();
  await wait('new active account', () => active() === 'reviewer' && probe());
  checkOnly();
  doc.querySelector('a[href="#/commands"]').click();
  await wait('command catalog', () => !el('page-commands').hidden && el('command-list').querySelector('[data-id="remote.list"]'));
  for (const lang of ['zh', 'en']) {
    el('lang').value = lang;
    el('lang').dispatchEvent(new Event('change', {bubbles:true}));
    check(!doc.querySelector('#command-list [data-id^="workspace."]'), 'remote file command');
    el('command-filter').value = 'workspace.';
    el('command-filter').dispatchEvent(new Event('input', {bubbles:true}));
    check(!doc.querySelector('#command-list [data-id^="workspace."]'), 'remote file command via search');
    el('command-filter').value = '';
    el('command-filter').dispatchEvent(new Event('input', {bubbles:true}));
  }
  checkOnly();
  await observe({catalog:true, checks:requests.filter(c => c === 'remote.check').length});
"""


@pytest.mark.parametrize("live_studio", [EXTERNAL], indirect=True, ids=["switch-outside-studio"])
def test_studio_detects_external_switch_and_hides_remote_file_commands(ssh_peer, live_studio, tmp_path):
    alice = _prepare(ssh_peer, live_studio, tmp_path)
    observations, resume, _, _ = live_studio
    ready = observations.get(timeout=30)
    assert ready == {"probe": "switch"}, ready
    alice.use_account("lab", "reviewer")
    resume.set()
    finished = observations.get(timeout=30)
    assert finished == {"catalog": True, "checks": 1}, finished
    assert ssh_peer.calls.count("compute.access") == 1
    assert set(ssh_peer.calls) == {"root.info", "auth.login", "compute.access"}
    assert not (tmp_path / "data/analysis").exists()

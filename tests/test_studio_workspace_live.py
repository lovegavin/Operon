"""Studio through OpenSSH, with a separate queue worker and two account workspaces."""

import hashlib
import json
import sys
import time

import pytest

from operon import analysis, analysis_files
from operon.root_remote import RemoteAdapter
from operon.root_state import root_fingerprint
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_ssh_live import HOST, ROOT, ssh_peer
from test_workspace_ssh_live import CSV, PATH, PRIVATE, VERBS, enable_workspace, serve_root


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux OpenSSH client fixture")


SETUP = r"""
  const el = id => doc.getElementById(id);
  const ws = name => el('workspace-' + name);
  const language = lang => {
    el('lang').value = lang;
    el('lang').dispatchEvent(new Event('change', {bubbles: true}));
  };
  const ready = () => !ws('controls').disabled && !ws('panel').hidden;
  const set = (name, value) => {
    const control = ws(name);
    check(!control.matches(':disabled'), name + ' disabled');
    control.value = value;
    check(control.value === value, 'choice missing ' + name);
    const eventName = control.tagName === 'SELECT' ? 'change' : 'input';
    control.dispatchEvent(new Event(eventName, {bubbles:true}));
  };
  const step = async name => {
    check(!ws(name).matches(':disabled'), name + ' disabled ' + ws('status').textContent);
    ws(name).click();
    await wait(name, () => ready() || ws('panel').hidden);
  };
  const button = (account = 'worker', alias = 'lab') =>
    doc.querySelector('[data-remote-workspace="' + alias + '"][data-remote-account="' + account + '"]');
  const open = async (account = 'worker', alias = 'lab') => {
    await wait('verified SSH account', () => button(account, alias));
    button(account, alias).click();
    await wait('open workspace', ready);
    check(ws('destination').textContent.includes(account) && ws('destination').textContent.includes(alias),
          'wrong destination');
    check(!ws('status').classList.contains('error'), ws('status').textContent);
  };
  const empty = () => ws('panel').hidden && ws('result').hidden && !ws('chart').hasAttribute('src') &&
    !ws('download-groups').hasAttribute('href') && !ws('report').textContent && !ws('run-id').value &&
    !ws('capsule').options.length && !ws('group').value && !ws('metadata').textContent;
  const window_ = doc.defaultView;
  const original = window_.fetch.bind(window_);
  const requests = [];
  let lost = false, delay = false, arrived = false, release;
  const hold = new Promise(resolve => release = resolve);
  window_.fetch = async (url, options) => {
    const body = JSON.parse(options?.body || '{}');
    const reply = await original(url, options);
    if (!body.command?.startsWith('workspace.')) return reply;
    const payload = await reply.clone().text();
    for (const text of [payload, options.body]) {
      if (text.includes('synthetic-note-kept-at-destination') || text.includes('local-only') ||
          text.includes('session_token') || text.includes('credential_ref') || text.includes('rses1_')) {
        await observe({error:'Input or sign-in escaped into Studio workspace traffic'});
        throw new Error('Unexpected workspace data');
      }
    }
    requests.push(body);
    if (lost && body.command === 'workspace.submit') {
      lost = false;
      throw new Error('Test interruption after a committed submission');
    }
    if (delay && body.command === 'workspace.export') {
      arrived = true;
      await hold;
    }
    return reply;
  };
  const signed = async account => {
    const action = () => doc.querySelector('[data-remote-login=lab]:not([data-remote-account])');
    await wait('sign in action', action);
    action().click();
    for (const [type, value] of [['text', account.toLowerCase()], ['password', account + '-Test-12345']]) {
      await wait(type, () => el('credential-dialog').open && el('credential-input').type === type);
      el('credential-input').value = value;
      el('credential-form').requestSubmit();
    }
    await wait('selected account', () => button(account.toLowerCase()));
    check(!el('credential-input').value, 'credential retained');
  };
  const locations = () => doc.querySelector('a[href="#/remotes"]').click();
  input('csv', 'category,amount\nlocal-only,99\n');
  await observe({probe:'setup'});
  locations();
  await wait('SSH sign-in', () => !el('page-remotes').hidden && doc.querySelector('[data-remote-login=lab]'));
  check(!button() && ws('panel').hidden && !requests.length, 'opened before selecting an account');
  await signed('Worker');
  check(!requests.length, 'accessed workspace on sign-in');
  await open();
  const originalDestination = ws('destination').textContent;
  const verifyBound = () => check(requests.every(({args}) =>
    args.target === 'lab' && originalDestination.endsWith(args.expected_root_id) &&
    args.expected_account === 'worker'), 'lost account or root binding');
  const choose = async () => {
    set('file', '11 月');
    await step('inspect');
    check(ws('path').textContent === 'inputs/11 月', 'nested folder');
    set('file', '11 月/明细.CSV');
    await step('inspect');
    check(ws('metadata').textContent.includes('SHA-256'), 'missing digest ' + ws('status').textContent);
    set('group', '地区');
    set('value', '地区');
    check(ws('save').disabled, 'identical columns');
    set('value', '净额');
    check(!ws('save').disabled && ws('build').disabled, 'did not require save');
  };
"""


SUCCESS = SETUP + r"""
  await choose();
  check(ws('save').textContent.includes('保存'), 'Chinese');
  language('en');
  check(ws('save').textContent === 'Save revision' && ws('value').value === '净额', 'English');
  check(ws('metadata').textContent.includes('明细.CSV'), 'lost selected file');
  await step('save');
  const revision = ws('revision').textContent;
  check(!ws('build').disabled && revision.length === 64, 'save ' + ws('status').textContent);
  await step('build');
  const capsule = ws('capsule').value;
  check(capsule.startsWith('cap_') && !ws('run-id').value && ws('export').disabled, 'build');
  await step('submit');
  const cancelled = ws('run-id').value;
  check(cancelled && !ws('cancel').disabled, 'waiting for the worker');
  await step('cancel');
  check(ws('job').textContent.includes('Cancelled') && ws('export').disabled, 'cancel');
  lost = true;
  await step('submit');
  const request = ws('request-id').textContent;
  check(request && !ws('recovery').hidden && ws('submit').disabled, 'uncertain acknowledgement');
  check(ws('pending-capsule').textContent === capsule && !ws('run-id').value, 'previous run remained selected');
  const frame = document.querySelector('iframe');
  for (const [width, columns] of [[1160, 2], [390, 1]]) {
    frame.width = width;
    const [left, right] = [...ws('controls').children].map(card => card.getBoundingClientRect());
    check(columns === 2 ? left.right < right.left : left.bottom < right.top, 'column placement at ' + width);
    check(ws('panel').scrollWidth <= ws('panel').clientWidth + 1,
      'panel overflow at ' + width + ' ' + ws('panel').scrollWidth + ' ' + ws('panel').clientWidth);
  }
  language('zh');
  await step('list');
  check(ws('request-id').textContent === request, 'request ID changed');
  await step('retry');
  const run = ws('run-id').value;
  check(run && run !== cancelled && ws('recovery').hidden && ws('job').textContent.includes('排队'), 'retry');
  verifyBound();
  await observe({revision, capsule, run, cancelled, request, originalDestination, requests});
  ws('close').click();
  check(empty(), 'close cleanup');
  await open();
  check(!ws('capsule').value && !ws('run-id').value, 'silently reused old selection');
  set('run-id', run);
  await step('check');
  check(ws('job').textContent.includes('成功') && ws('capsule').value === capsule && !ws('export').disabled, 'look up');
  check(ws('result').hidden && !requests.some(r => r.command === 'workspace.export'), 'implicit transfer');
  await step('export');
  check(!ws('result').hidden, 'export ' + ws('status').textContent);
  const rows = Array.from(ws('rows').rows, row => Array.from(row.cells, cell => cell.textContent));
  await ws('chart').decode();
  for (const type of ['groups', 'chart', 'report']) ws('download-' + type).click();
  const report = ws('report').textContent;
  verifyBound();
  const exports = requests.filter(r => r.command === 'workspace.export').length;
  await observe({downloading:true, rows, report, exports});
  delay = true;
  ws('export').click();
  await wait('real export reply', () => arrived);
  await logout();
  release();
  await new Promise(done => setTimeout(done, 150));
  check(empty(), 'late result after sign-out');
  await observe({closed:true});
"""


def _start(peer, studio, tmp_path):
    observations, resume, _, _ = studio
    ready = observations.get(timeout=25)
    assert ready == {"probe": "setup"}, ready
    workspace = enable_workspace(peer)
    source = analysis_files.directory(workspace) / PATH
    source.parent.mkdir(parents=True)
    source.write_bytes(CSV)
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner")
    adapter.add("lab", "ssh", ssh_host=HOST, ssh_user="tester")
    resume.set()
    return workspace, source


@pytest.mark.parametrize("live_studio", [SUCCESS], indirect=True, ids=["server-workspace"])
def test_studio_ssh_csv_to_download_and_recovery(ssh_peer, live_studio, tmp_path):
    workspace, source = _start(ssh_peer, live_studio, tmp_path)
    observations, resume, _, _ = live_studio
    reply = observations.get(timeout=65)
    assert "revision" in reply, reply
    assert reply["originalDestination"].endswith(root_fingerprint(ssh_peer.root))
    revision, capsule, run = reply["revision"], reply["capsule"], reply["run"]
    commands = reply["requests"]
    payloads = {item["command"]: item["args"] for item in commands}
    assert json.loads(payloads["workspace.save"]["graph"]) == analysis._group_graph("地区", "净额")
    assert payloads["workspace.save"]["create_only"]
    assert payloads["workspace.build"]["files"] == {"csv": {
        "path": PATH, "bytes": len(CSV), "sha256": hashlib.sha256(CSV).hexdigest()}}
    submissions = [entry["args"] for entry in commands if entry["command"] == "workspace.submit"]
    assert len(submissions) == 3 and submissions[1] == submissions[2]
    assert submissions[0]["request_id"] != submissions[1]["request_id"] == reply["request"]
    assert "workspace.export" not in ssh_peer.calls and PRIVATE not in str(reply)
    assert workspace._verified(capsule)[1]["csv"].encode() == CSV
    source.unlink()
    plan = (workspace.capsules / capsule / "plan.json").read_bytes()
    with serve_root(ssh_peer.root, ROOT):
        deadline = time.monotonic() + 20
        while not (workspace.capsules / capsule / "runs" / (run + ".json")).exists():
            assert time.monotonic() < deadline
            time.sleep(.1)
        bundle = workspace.export(capsule, run)
        assert bundle["revision"] == revision
        resume.set()
        downloaded = observations.get(timeout=45)
        assert downloaded == {
            "downloading": True, "rows": [["北", "2", "4", "2"], ["南,区", "1", "9", "9"]],
            "report": bundle["files"]["report.txt"]["content"], "exports": 1,
        }
        for name, file in bundle["files"].items():
            target = tmp_path / "Downloads" / name
            deadline = time.monotonic() + 10
            while not target.is_file():
                assert time.monotonic() < deadline
                time.sleep(.1)
            assert target.read_bytes() == file["content"].encode()
        resume.set()
        assert observations.get(timeout=30) == {"closed": True}
    assert (workspace.capsules / capsule / "plan.json").read_bytes() == plan
    assert not (tmp_path / "data/analysis").exists()
    assert not (tmp_path / "data/incoming").exists()
    assert {"workspace." + v for v in VERBS} == {v for v in ssh_peer.calls if v.startswith("workspace.")}


BOUNDARY = SETUP + r"""
  language('en');
  set('file', '11 月');
  await step('inspect');
  await step('up');
  check(ws('path').textContent === 'inputs/' && !ws('file').value && ws('inspect').disabled, 'parent folder');
  await choose();
  await step('save');
  const first = ws('revision').textContent;
  await observe({probe:'change-file', first});
  await step('build');
  check(ws('status').textContent.includes('File changed') && ws('build').disabled && !ws('metadata').textContent &&
        !ws('capsule').value && ws('submit').disabled, 'input recheck ' + ws('status').textContent);
  await step('inspect');
  set('value', '合计');
  await step('save');
  check(ws('status').textContent.includes('Graph changed') && ws('save').disabled && ws('build').disabled,
        'graph conflict ' + ws('status').textContent);
  check(ws('value').value === '合计', 'draft lost');
  await step('list');
  check(ws('revision').textContent !== first, 'stale revision');
  set('value', '净额');
  await step('save');
  await step('build');
  await step('submit');
  const run = ws('run-id').value;
  check(run && ws('job').textContent.includes('Queued'), 'missing job');
  verifyBound();
  await signed('Reviewer');
  check(empty() && !button('worker'), 'account switch cleanup');
  await open('reviewer');
  check(!ws('run').options[1] && !ws('capsule').options[1] && !ws('file').options[1], 'another account visible');
  set('run-id', run);
  await step('check');
  check(ws('status').textContent.includes('No matching record') && ws('export').disabled && ws('cancel').disabled,
    'lookup under reviewer ' + ws('status').textContent);
  check(requests.at(-1).args.expected_account === 'reviewer', 'stale account');
  const switchBack = doc.querySelector('[data-remote-use=lab][data-remote-account=worker]');
  check(switchBack, 'missing worker');
  switchBack.click();
  await open();
  set('run', run);
  check(ws('job').textContent.includes('Queued'), 'worker history');
  await observe({probe:'disable', run});
  await step('check');
  check(empty() && el('remote-status').textContent.includes('Cannot verify'), 'retained data after revocation');
  await observe({boundary:true, run});
"""


@pytest.mark.parametrize("live_studio", [BOUNDARY], indirect=True, ids=["changing-inputs-and-accounts"])
def test_studio_ssh_refuses_changed_input_conflict_new_account_and_revocation(ssh_peer, live_studio, tmp_path):
    workspace, source = _start(ssh_peer, live_studio, tmp_path)
    observations, resume, _, _ = live_studio
    edit = observations.get(timeout=45)
    assert edit.get("probe") == "change-file", edit
    source.write_bytes(CSV.replace(b",9,", b",1,"))
    workspace.save(json.dumps(analysis._group_graph("地区", "另一个列名")), base_revision=edit["first"])
    resume.set()
    queued = observations.get(timeout=55)
    assert queued.get("probe") == "disable", queued
    assert len(workspace.list()["capsules"]) == 1
    assert ssh_peer.calls.count("workspace.submit") == 1
    assert ssh_peer.calls.count("workspace.build") == 2
    ssh_peer.accounts.disable("worker")
    resume.set()
    actual = observations.get(timeout=25)
    assert actual == {"boundary": True, "run": queued["run"]}, actual
    assert "workspace.cancel" not in ssh_peer.calls and "workspace.export" not in ssh_peer.calls
    assert not (tmp_path / "data/analysis").exists()


STALE = SETUP + r"""
  language('en');
  await observe({probe:'alias'});
  el('refresh-remotes').click();
  await wait('second SSH location', () => button('worker', 'branch'));
  await choose();
  const first = ws('metadata').textContent;
  const nativeFetch = window_.fetch;
  let unblock;
  const gate = new Promise(done => unblock = done);
  let received = false;
  window_.fetch = async (url, options) => {
    const response = await nativeFetch(url, options);
    const data = JSON.parse(options?.body || '{}');
    if (data.command === 'workspace.inspect' && data.args.target === 'lab') {
      received = true;
      await gate;
    }
    return response;
  };
  ws('inspect').click();
  await wait('response before switch', () => received);
  await open('worker', 'branch');
  check(!ws('metadata').textContent && !ws('group').value && ws('save').disabled, 'new location cleanup');
  check(requests.at(-1).args.target === 'branch', 'wrong location');
  unblock();
  await new Promise(resolve => setTimeout(resolve, 150));
  check(ws('metadata').textContent !== first && !ws('metadata').textContent &&
        ws('destination').textContent.startsWith('branch'), 'late response retained');
  await observe({probe:'external-switch'});
  await step('list');
  check(empty() && el('remote-status').textContent.includes('Cannot verify'), 'silent account change');
  await observe({boundary:true});
"""


@pytest.mark.parametrize("live_studio", [STALE], indirect=True, ids=["switch-with-reply-in-flight"])
def test_studio_ssh_discards_old_location_response_and_detects_external_switch(ssh_peer, live_studio, tmp_path):
    _start(ssh_peer, live_studio, tmp_path)
    observations, resume, _, _ = live_studio
    first = observations.get(timeout=35)
    assert first == {"probe": "alias"}, first
    owner = RemoteAdapter(tmp_path, tmp_path / "data", actor="owner")
    owner.add("branch", "ssh", ssh_host=HOST, ssh_user="tester")
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    adapter.login("branch", "Worker-Test-12345", username="worker")
    resume.set()
    changed = observations.get(timeout=40)
    assert changed == {"probe": "external-switch"}, changed
    adapter.login("branch", "Reviewer-Test-12345", username="reviewer")
    calls = list(ssh_peer.calls)
    resume.set()
    final = observations.get(timeout=25)
    assert final == {"boundary": True}, final
    assert calls == ssh_peer.calls
    assert "workspace.submit" not in calls
    assert not (tmp_path / "data/analysis").exists()


SAVED = SETUP + r"""
  language('en');
  await observe({probe:'records'});
  await step('list');
  const records = [...ws('run').options].filter(item => item.value);
  check(records.length === 1 && records[0].textContent.includes('Saved record'), 'direct run missing');
  set('run', records[0].value);
  check(ws('check').disabled && ws('cancel').disabled && !ws('export').disabled, 'queue buttons for a saved result');
  check(ws('result').hidden && !requests.some(r => r.command === 'workspace.export'), 'retrieved without consent');
  await step('export');
  check(!ws('result').hidden && ws('download-chart').hasAttribute('href'), 'could not export saved record');
  const transport = window_.fetch;
  let damage = true;
  window_.fetch = async (url, options) => {
    const reply = await transport(url, options);
    if (damage && JSON.parse(options?.body || '{}').command === 'workspace.export') {
      const payload = await reply.json();
      payload.result.files['report.txt'].content += 'unexpected alteration';
      return new Response(JSON.stringify(payload));
    }
    return reply;
  };
  await step('export');
  check(ws('result').hidden && !ws('report').textContent && !ws('chart').hasAttribute('src') &&
    !ws('download-groups').hasAttribute('href') && ws('status').classList.contains('error'), 'stale download');
  damage = false;
  await step('export');
  check(!ws('result').hidden && ws('rows').rows.length === 2, 'export recovery');
  await choose();
  set('value', '备注');
  await step('save');
  await step('build');
  await step('submit');
  const run = ws('run-id').value;
  check(run && ws('result').hidden && ws('export').disabled, 'new submission reused old outputs');
  await observe({probe:'execute', run, capsule:ws('capsule').value});
  await step('check');
  check(ws('job').textContent.includes('Failed') && ws('cancel').disabled && ws('export').disabled, 'failed queue job');
  check(!ws('panel').textContent.includes('synthetic-note-kept-at-destination'), 'private input appeared');
  verifyBound();
  await observe({finished:true});
"""


@pytest.mark.parametrize("live_studio", [SAVED], indirect=True, ids=["saved-and-failed"])
def test_studio_ssh_direct_history_corrupt_download_and_failed_run(ssh_peer, live_studio, tmp_path):
    workspace, _ = _start(ssh_peer, live_studio, tmp_path)
    observations, resume, _, _ = live_studio
    ready = observations.get(timeout=35)
    assert ready == {"probe": "records"}, ready
    assert "workspace.export" not in ssh_peer.calls
    workspace.group(CSV.decode(), "地区", "净额")
    resume.set()
    job = observations.get(timeout=50)
    assert job.get("probe") == "execute", job
    assert ssh_peer.calls.count("workspace.export") == 3
    with serve_root(ssh_peer.root, ROOT):
        deadline = time.monotonic() + 20
        while not (workspace.capsules / job["capsule"] / "runs" / (job["run"] + ".json")).exists():
            assert time.monotonic() < deadline
            time.sleep(.1)
        resume.set()
        result = observations.get(timeout=30)
        assert result == {"finished": True}, result
    assert ssh_peer.calls.count("workspace.export") == 3
    assert not list((tmp_path / "Downloads").iterdir())
    assert not (tmp_path / "data/analysis").exists()

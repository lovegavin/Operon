"""Two Studio accounts exchange only a plan and reference per docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from operon.analysis import Workspace
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import BUILD, CHART, SETUP, _digest


# Keep fractional values exactly representable across Python and browser JSON encoders.
CSV = '门店,金额\n北店,7.25\n北店,5\n'
FILES = r"""
  win.frameElement.width = 1280;
  win.frameElement.height = 900;
  const view = name => dialog.open && dialog.dataset.view === name;
  const links = () => [...c('downloads').querySelectorAll('a[download]')];
  const choices = () => [...c('available-plans').querySelectorAll('[data-frozen]')];
  const locked = el => el.matches(':disabled') || !!el.closest('[inert]');
  const canPick = () => {
    const field = c('transfer-file');
    return field?.type === 'file' && !locked(field) && (visible(field) || [...field.labels].some(visible));
  };
  function selectFile(content, filename) {
    const field = c('transfer-file'), data = new win.DataTransfer();
    check(canPick(), 'enabled file input with visible picker');
    data.items.add(new win.File([content], filename, {type:'application/json'}));
    field.files = data.files;
    field.dispatchEvent(new win.Event('change', {bubbles:true}));
    check(!c('review-note').textContent && visible(c('read-file')), 'new file is ready; old notice cleared');
  }
"""
EXCHANGE = SETUP + r"""
  edit(inspector('[data-final="groups"]'), '');
  q('.workflow-node[data-node="input.csv1"]').click();
  edit(inspector('[data-input-text]'), """ + json.dumps(CSV) + r""");
""" + CHART + BUILD + FILES + r"""
  const list = () => Array.from(c('job-list').querySelectorAll('[data-run]'), row => row.dataset.run);
  const ready = () => receipt.dataset.state === 'succeeded' && receipt.dataset.capsule === capsule &&
    c('outputs')?.textContent && visible(c('compare-record')) && visible(c('export'));
  const digest = async text => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
    new TextEncoder().encode(text))), byte => byte.toString(16).padStart(2, '0')).join('');
  async function download(id) {
    const link = links().find(a => a.download === id + '.json');
    check(visible(link) && link.href.startsWith('blob:'), 'visible download ' + id);
    const response = await win.fetch(link.href);
    const content = await response.text();
    check(response.headers.get('content-type') === 'application/json' &&
      c('downloads').innerText.includes(await digest(content)), 'verified download digest');
    return content;
  }
  async function revoked(url) {
    try { await win.fetch(url); } catch (error) { return error.name === 'TypeError'; }
    return false;
  }

  press('download-plan');
  await wait('plan-only export', () => links().length === 1);
  const before = await download(capsule), url = links()[0].href;
  check(!calls('submit').length && !list().length, 'preparation does not submit');
  press('confirm-submit');
  await wait('Alice result', ready);
  const first = receipt.dataset.run;
  check(await revoked(url), 'close invalidated preview download');
  press('export');
  await wait('two separate downloads', () => view('export') && links().length === 2);
  const plan = await download(capsule), reference = await download(first), urls = links().map(a => a.href);
  check(before === plan && list().join() === first && !plan.includes(first), 'frozen plan excludes results');
  press('close-review');
  await logout();
  check(!dialog.open && !dialog.textContent && !list().length &&
    (await Promise.all(urls.map(revoked))).every(Boolean), 'Alice links and queue cleared');
  await login('Bob', 'canvas');
  await wait('Bob workspace', () => visible(operator('table.group')) && !c('reload-jobs').disabled);
  check(!list().length && !revision() && !receipt.textContent && !q('.workflow-node'),
    'no inherited graph, jobs or results');

  const draft = 'bob_draft', raw = '草稿字段,数值\n只在浏览器中,31\n';
  edit(c('graph-id'), draft);
  c('palette').querySelector('[data-add-input]').click();
  edit(inspector('[data-input-text]'), raw);
  operator('table.group').click();
  edit(inspector('[data-connection="csv"]'), 'input.csv1');
  edit(inspector('[data-param="group"]'), '草稿字段');
  const node = id => q('.workflow-node[data-node="' + id + '"]');
  function keptDraft() {
    check(!dialog.open && c('graph-id').value === draft && !revision() && visible(c('save')) &&
      c('submit').disabled && c('build').disabled && !node('n2'), 'draft still unsaved');
    node('n1').click();
    check(inspector('[data-param="group"]').value === '草稿字段' &&
      inspector('[data-connection="csv"]').value === 'input.csv1', 'draft binding intact');
    node('input.csv1').click();
    check(inspector('[data-input-text]').value === raw, 'draft input intact');
  }
  function pick(content, filename) {
    selectFile(content, filename);
    press('read-file');
  }
  const choosePlan = data => pick(data, capsule + '.json');
  const chooseReference = data => pick(data, first + '.json');
  const retryFile = () => visible(c('read-file')) && canPick() && c('review-note').innerText;
  async function browseEmpty() {
    press('open-capsule');
    await wait('no account plans', () => view('browse') &&
      /暂无|No runnable/.test(c('available-plans').textContent));
    check(!choices().length && c('read-file').disabled && !c('transfer-file').files.length,
      'no plans or stale file selection');
  }
  await browseEmpty();
  choosePlan(new Uint8Array([255]));
  await wait('UTF-8 rejection', () => retryFile() && c('review-note').innerText.includes('UTF-8'));
  check(!calls('inspect-capsule').length, 'invalid UTF-8 stays local');
  choosePlan(reference);
  await wait('wrong document rejected', retryFile);
  check(calls('inspect-capsule').length === 1 && !c('import-plan') && !choices().length,
    'reference cannot serve as plan');
  choosePlan(plan);
  await wait('review before import', () => view('inspect') && visible(c('import-plan')));
  check([capsule,saved].every(id => dialog.innerText.includes(id)) && !dialog.textContent.includes('北店') &&
    !c('confirm-submit') && !calls('import-capsule').length, 'verified summary only');
  press('close-review');
  keptDraft();
  await browseEmpty();
  choosePlan(plan);
  await wait('second inspection', () => view('inspect') && visible(c('import-plan')));
  await observe({lease:'inspected', first, capsule, saved, plan, reference});
  press('import-plan');
  await wait('imported, awaiting confirmation', preview);
  check(c('target').value === 'local' && dialog.innerText.includes(capsule) && !list().length,
    'import neither runs nor edits a graph');
  press('close-review');
  keptDraft();
  press('open-capsule');
  await wait('imported capsule listed', () => view('browse') && choices().length === 1);
  const [entry] = choices();
  check(visible(entry) && entry.dataset.frozen === capsule && entry.innerText.trim(),
    'reopen exact saved plan');
  entry.click();
  await wait('detached preview', preview);
  check([capsule, saved].every(id => dialog.innerText.includes(id)) && c('target').value === 'local' &&
    calls('submit').length === 1 && !list().length, 'still requires explicit confirmation');
  await observe({lease:'imported'});
  press('confirm-submit');
  await wait('Bob independent execution', ready);
  const second = receipt.dataset.run, output = c('outputs').textContent;
  check(first !== second && list().join() === second, 'only Bob owns this run');
  keptDraft();

  const original = JSON.parse(reference).record;
  async function compare(content, expected) {
    check(view('compare') && !c('comparison') && c('read-file').disabled &&
      !c('transfer-file').files.length, 'fresh comparison dialog');
    chooseReference(content);
    await wait('comparison shown', () => view('comparison') || retryFile());
    check(view('comparison') && [capsule,first,second].every(id => dialog.innerText.includes(id)) &&
      /未经认证|not authenticated/.test(dialog.innerText), 'comparison names both runs; no claim of origin');
    const rows = [...c('comparison').querySelectorAll('details[data-match]')];
    const flags = rows.map(row => row.dataset.match === 'true');
    check(c('comparison').dataset.match === String(expected) && flags.join() === [expected,true,true].join(),
      'individual step and final status');
    const incoming = JSON.parse(content).record;
    for (const [i, row] of rows.entries()) {
      const here = original.steps[i]?.outputs_sha256 || await digest(JSON.stringify(original.result.chart));
      const there = incoming.steps[i]?.outputs_sha256 || await digest(JSON.stringify(incoming.result.chart));
      const summary = row.querySelector('summary');
      if (i < 2) check(summary.innerText.includes(original.steps[i].operator.operator_id) &&
        summary.innerText.includes('tables@1.0.2'), 'step label');
      else check(['chart','n2.svg'].every(name => summary.innerText.includes(name)), 'graph output and source');
      summary.click();
      const pre = row.querySelector('pre');
      check(visible(pre) && pre.innerText.includes(here) && pre.innerText.includes(there), 'both digests');
    }
    return {flags, note:c('review-note').innerText, output:rows.at(-1).querySelector('summary').innerText};
  }
  press('compare-record');
  chooseReference(plan);
  await wait('wrong reference rejected', retryFile);
  check(!c('comparison') && view('compare'), 'plan cannot serve as a reference');
  press('close-review');
  press('compare-record');
  const matched = await compare(reference, true);

  // A different intermediate value, with consistent digests and unchanged final chart.
  const external = JSON.parse(reference), step = external.record.steps[0];
  step.outputs.groups[0].group = '南店';
  step.outputs_sha256 = await digest(JSON.stringify(step.outputs));
  external.sha256 = await digest(JSON.stringify(external.record));
  press('compare-again');
  const changed = await compare(JSON.stringify(external), false);
  press('compare-again');
  const restored = await compare(reference, true);
  check(restored.note === matched.note && restored.note !== changed.note, 'clear stale comparison');
  press('close-review');
  keptDraft();
  check(c('outputs').textContent === output && receipt.dataset.run === second && list().join() === second &&
    !JSON.stringify(trace).includes('只在浏览器中') && !JSON.stringify(trace).includes(draft),
    'comparison leaves result alone and draft stays private');
  check(calls('import-capsule').length === 1 && calls('import-capsule')[0].args.plan === plan &&
    calls('import-capsule')[0].args.capsule === capsule && calls('save').length === 1 &&
    calls('build').length === 1 && calls('submit').length === 2 && !calls('delegate').length &&
    !calls('run').length && calls('compare').length === 4 &&
    calls('compare').every(call => call.args.capsule === capsule && call.args.run === second),
    'inspect, import, compare never submit');
  await logout();
  await login('Alice', 'canvas');
  await wait('only Alice job restored', () => list().join() === first);
  check(!dialog.open && !dialog.textContent && !page.innerHTML.includes(second) && !q('.workflow-node'),
    'Bob result and draft cleared');
  await observe({second, output, matched, changed, restored, commands:trace.map(row => row.command)});
"""


BROWSE = SETUP + CHART + BUILD + FILES + r"""
  press('download-plan');
  await wait('download original capsule', () => links().length === 1);
  const plan = await (await win.fetch(links()[0].href)).text();
  press('close-review');
  await observe({lease:'prepared', saved, capsule});

  // Delay consumption of real responses, preserving their status, body and ordering at the server.
  const post = win.fetch.bind(win), deferred = new Map();
  function hold(verb) {
    const gate = {};
    deferred.set('analysis.' + verb, gate);
    return gate;
  }
  win.fetch = async (url, init) => {
    const command = url === '/api/execute' && JSON.parse(init.body).command;
    const gate = deferred.get(command);
    if (!gate) return post(url, init);
    deferred.delete(command);
    const response = await post(url, init);
    for (const method of ['json', 'text']) {
      const read = response[method].bind(response);
      response[method] = async () => {
        const body = await read();
        await new Promise(resolve => gate.release = resolve);
        return body;
      };
    }
    return response;
  };
  const loaded = () => view('browse') && choices().length === 2;
  const other = () => choices().find(row => row.dataset.frozen !== capsule);
  const select = () => selectFile(plan, capsule + '.json');
  const locks = [];
  function assertBusy(phase) {
    check(loaded() && visible(c('close-review')), 'busy dialog remains dismissible: ' + phase);
    const state = {phase, file:locked(c('transfer-file')), read:locked(c('read-file')),
      rows:choices().map(locked)};
    check(state.file && state.read && state.rows.every(Boolean), JSON.stringify(state));
    locks.push(state);
  }
  async function reopen() {
    press('close-review');
    press('open-capsule');
    await wait('fresh browse list', loaded);
    check(canPick() && choices().every(visible) && !c('transfer-file').files.length &&
      c('read-file').disabled && !c('review-note').textContent, 'all usable choices reset');
  }
  async function stale(gate) {
    const picker = c('transfer-file');
    gate.release();
    await new Promise(resolve => win.requestAnimationFrame(() => win.requestAnimationFrame(resolve)));
    check(picker.isConnected && picker === c('transfer-file'), 'old dialog reply ignored');
  }

  const listing = hold('list'), firstFile = hold('inspect-capsule');
  press('open-capsule');
  await wait('waiting for list', () => listing.release && canPick());
  select();
  press('read-file');
  await wait('waiting for file', () => firstFile.release);
  listing.release();
  await wait('late plans', loaded);
  assertBusy('plans arrived during file inspection');
  const warning = c('available-plans').innerText;
  check(/历史记录不完整，有 1 项无法核验|History is incomplete\. 1 entry could not be verified/.test(warning),
    'one invalid plan reported alongside runnable plans');

  await reopen();
  selectFile('{}', 'invalid.json');
  press('read-file');
  await wait('invalid file unlocks all choices', () => loaded() && choices().every(visible) &&
    canPick() && visible(c('read-file')) && c('review-note').innerText);
  check(c('transfer-file').files[0].name === 'invalid.json' && !c('import-plan'), 'failed choice is retryable');
  select();
  const previewGate = hold('preview'), second = other().dataset.frozen;
  other().click();
  await wait('slow workspace preview', () => previewGate.release);
  assertBusy('selected existing plan with file ready');
  await stale(firstFile);
  assertBusy('old inspection returned');
  previewGate.release();
  await wait('selected workspace plan', preview);
  check(dialog.innerText.includes(second) && !dialog.innerText.includes(capsule), 'only selected plan preview');

  await reopen();
  const oldPlan = hold('preview');
  other().click();
  await wait('pending preview', () => oldPlan.release);
  await reopen();
  const newFile = hold('inspect-capsule');
  select();
  press('read-file');
  await wait('file inspection with listed plans', () => newFile.release);
  assertBusy('file selected while plans visible');
  await stale(oldPlan);
  assertBusy('old workspace preview returned');
  newFile.release();
  await wait('inspected original file', () => view('inspect') && visible(c('import-plan')));
  check(dialog.innerText.includes(capsule) && !dialog.innerText.includes(second), 'only current file inspected');
  press('close-review');
  check(!calls('submit').length && !calls('import-capsule').length && !calls('run').length &&
    calls('preview').length === 3 && calls('inspect-capsule').length === 3, 'preview only');
  await observe({second, warning, locks, commands:trace.map(row => row.command)});
"""


@pytest.mark.parametrize("live_studio", [BROWSE], indirect=True, ids=["slow-browse"])
def test_canvas_browse_serializes_file_and_saved_plans(live_studio, tmp_path, record_property):
    observed, resume, accounts, _ = live_studio
    prepared = observed.get(timeout=45)
    assert prepared.get("lease") == "prepared", prepared
    actor, = accounts.list(only="alice")
    workspace = Workspace(tmp_path / "data", actor)
    second = workspace.build(prepared["saved"], json.dumps({"csv1": CSV}))["capsule_id"]
    assert second != prepared["capsule"]
    (workspace.capsules / ("cap_" + "0" * 64)).mkdir()
    before = workspace.list()
    assert before["unavailable_count"] == 1 and len(before["capsules"]) == 2
    resume.set()
    done = observed.get(timeout=45)
    assert done.get("second") == second, done
    assert workspace.list() == before and not list((workspace.base / "queue").glob("*.json"))
    record_property("canvas_browse", json.dumps(done, ensure_ascii=False))


@pytest.mark.parametrize("live_studio", [EXCHANGE], indirect=True, ids=["alice-to-bob"])
def test_canvas_offline_exchange_preserves_draft_and_compares_steps(live_studio, tmp_path, record_property):
    observed, resume, accounts, _ = live_studio

    def workspace(username):
        actor, = accounts.list(only=username)
        return Workspace(tmp_path / "data", actor)

    alice, bob = workspace("alice"), workspace("bob")
    inspected = observed.get(timeout=45)
    assert inspected.get("lease") == "inspected", inspected
    capsule, first = inspected["capsule"], inspected["first"]
    original, imported = alice.capsules / capsule, bob.capsules / capsule
    plan, reference = inspected["plan"].encode(), inspected["reference"].encode()
    assert plan == (original / "plan.json").read_bytes()
    assert reference == (original / "runs" / (first + ".json")).read_bytes()
    files = json.loads(plan)["files"]
    assert [text for name, text in files.items() if name.startswith("inputs/")] == [CSV]
    assert json.loads(files["graph.json"])["outputs"] == {"chart": "n2.svg"}
    assert not imported.exists() and bob.list() == {"graphs": [], "capsules": []}
    resume.set()
    stage = observed.get(timeout=35)
    assert stage == {"lease": "imported"}, stage
    assert (imported / "plan.json").read_bytes() == plan
    saved = dict(capsule_id=capsule, revision=inspected["saved"], runs=[])
    assert bob.list() == dict(graphs=[], capsules=[saved])
    assert not list((bob.base / "queue").glob("*.json"))
    resume.set()
    done = observed.get(timeout=35)
    assert "second" in done, done
    second = done["second"]
    assert first != second and done["matched"]["flags"] == done["restored"]["flags"] == [True, True, True]
    assert done["changed"]["flags"] == [False, True, True]
    assert bob.list() == dict(graphs=[], capsules=[dict(saved, runs=[second])])
    assert alice.list()["capsules"] == [dict(saved, runs=[first])]
    assert (original / "runs" / (first + ".json")).read_bytes() == reference
    assert (original / "plan.json").read_bytes() == (imported / "plan.json").read_bytes() == plan
    record = bob.result(capsule, second)
    assert record == dict(json.loads(reference)["record"], run_id=second)
    assert record["result"] == json.loads(done["output"]) and record["result_sha256"] == _digest(record["result"])
    record_property("canvas_exchange", json.dumps(dict(
        capsule=capsule, revision=saved["revision"], source_run=first, new_run=second, commands=done["commands"],
        plan_sha256=sha256(plan).hexdigest(), reference_sha256=sha256(reference).hexdigest(),
        result_sha256=record["result_sha256"], matched=done["matched"], changed=done["changed"],
        restored=done["restored"], draft_preserved=True, import_submitted=False, separate_accounts=True)))

"""Open existing direct runs without importing references, per docs/protocol/{capsule,capsule-run}.md."""

from hashlib import sha256
import json

import pytest

from operonsi.accounts import Accounts
from operonsi.analysis import Workspace, _group_graph
from operonsi.analysis_queue import LocalQueue
from operonsi.capsules import exchange
from test_analysis_checkpoints import _parent
from test_analysis_queue import failure, snapshot
from runtime_assets import install
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import SETUP
from test_studio_canvas_exchange_live import FILES


def _existing_runs(request):
    root = request.getfixturevalue("tmp_path")
    accounts = Accounts(root / "data", root / "secrets")

    def workspace(name):
        actor, = accounts.list(only=name)
        return Workspace(root / "data", actor)

    install(accounts.data_root)
    alice, bob = workspace("alice"), workspace("bob")
    revision = alice.save(json.dumps(_group_graph("team", "cost")))["revision"]
    inputs = {"csv": "team,cost\nEast,3\nEast,5\nWest,7\n"}
    capsule = alice.build(revision, json.dumps(inputs))["capsule_id"]
    result = alice.run(capsule)
    patch = request.getfixturevalue("monkeypatch")
    failed = _parent(alice, capsule, patch)
    plan = exchange.decode(alice.export_capsule(capsule)["files"][exchange.NAME]["content"])
    bob.import_capsule(plan, capsule)
    source = _parent(bob, capsule, patch)
    reference = bob.run(capsule, resume_from=source)
    assert reference["reused_steps"] == 1 and reference["steps"] == result["steps"]
    record = bob.export_capsule(capsule, reference["run_id"])["files"]["record.json"]["content"]
    cases = dict(capsule=capsule, succeeded=result["run_id"], failed=failed, record=record)
    return SETUP + FILES + "\n  const cases = " + json.dumps(cases).replace("<", r"\u003c") + ";\n" + HISTORY


HISTORY = r"""
  const {capsule,succeeded,failed,record} = cases, reference = JSON.parse(record).record;
  const local = [succeeded,failed].sort(), external = [reference.run_id,reference.resume_from].sort();
  const rows = () => Array.from(c('available-plans').querySelectorAll('button[data-capsule-run]'));
  async function browse(expected) {
    press('open-capsule');
    await wait('existing capsule', () => view('browse') && choices().length === 1);
    check(choices()[0].dataset.frozen === capsule && visible(choices()[0]), 'keep capsule preview');
    for (const group of c('available-plans').querySelectorAll('details')) group.open = true;
    check(rows().map(b => b.dataset.capsuleRun).sort().join() === expected.join() &&
      rows().every(b => visible(b) && b.innerText.trim()), 'only direct runs for this account');
  }
  async function openRun(run, state, expected = local) {
    await browse(expected);
    rows().find(b => b.dataset.capsuleRun === run).click();
    await wait('local ' + state, () => !dialog.open && receipt.dataset.run === run &&
      receipt.dataset.capsule === capsule && receipt.dataset.state === state && visible(c('rerun')));
    check(!receipt.querySelector(':scope > details') && !c('job-list').childElementCount &&
      !c('refresh') && !c('cancel-job'), 'no invented receipt, queue entry or polling controls');
    check(receipt.innerText.includes(run) && receipt.innerText.includes(capsule), 'full run identity');
  }
  function keptDraft() {
    check(!dialog.open && c('graph-id').value === 'store_sales' && !c('revision').textContent.trim() &&
      visible(c('save')) && c('build').disabled && c('submit').disabled, 'draft remains unsaved');
    q('.workflow-node[data-node="input.source1"]').click();
    check(fileField().value === draftPath && fileField().title.startsWith('SHA-256 '), 'draft input retained');
    q('.workflow-node[data-node="n1"]').click();
    check(inspector('[data-param="group"]').value === '门店' && inspector('[data-param="value"]').value === '金额' &&
      !inspector('[data-connection="csv"]') && fileField('csv').value === draftPath, 'draft parameters and edge retained');
  }
  const draftPath = fileField('csv').value;
  await observe({lease:'ready', capsule, succeeded, failed, foreign:reference.run_id, parent:reference.resume_from});
  await openRun(succeeded, 'succeeded');
  keptDraft();
  check(!c('resume') && visible(c('compare-record')) && visible(c('export')), 'success actions');
  const cards = Array.from(c('output-cards').querySelectorAll('[data-output]'), b => b.dataset.output);
  const steps = Array.from(c('steps').querySelectorAll('[data-step]'), b => b.dataset.step);
  const output = JSON.parse(c('outputs').textContent);
  await workspacePage('profile');
  const reads = calls('jobs').length;
  await workspacePage('canvas');
  await wait('queue refreshed', () => calls('jobs').length > reads && !c('reload-jobs').disabled &&
    visible(operator('table.group')));
  check(visible(c('compare-record')) && receipt.dataset.run === succeeded && !c('job-list').childElementCount &&
    !receipt.querySelector(':scope > details'), 'direct result preserved after queue refresh');
  keptDraft();
  press('compare-record');
  await wait('pick external record', () => view('compare') && visible(c('transfer-file')));
  await selectImport(c('transfer-file'), await exchangeFixture(record, '.json'));
  press('read-file');
  await wait('verified comparison', () => view('comparison') && c('comparison').dataset.match === 'true');
  const flags = Array.from(c('comparison').querySelectorAll('[data-match]'), row => row.dataset.match);
  check(flags.length === 5 && flags.every(value => value === 'true') &&
    [capsule,succeeded,reference.run_id].every(id => dialog.innerText.includes(id)) &&
    /复用 0 步|0 steps reused/.test(dialog.innerText) && /复用 1 步|1 steps reused/.test(dialog.innerText) &&
    /未经认证|not authenticated/.test(dialog.innerText), 'both identities, reuse counts and all outputs');
  press('close-review');
  press('rerun');
  await wait('review original plan only', () => view('preview') && visible(c('confirm-submit')));
  check(dialog.innerText.includes(capsule) && !c('resume-plan') && dialog.textContent.includes('team') &&
    dialog.textContent.includes('cost'), 'review the frozen parameters, independent of draft');
  press('close-review');
  await openRun(failed, 'failed');
  check(visible(c('resume')) && !c('compare-record') && !c('export') && !c('outputs') && !c('output-cards') &&
    receipt.querySelector('.error-text') && c('progress').value === 1 && c('progress').max === 3,
    'local checkpoint only, no stale success');
  press('resume');
  await wait('review local checkpoint', () => view('preview') && visible(c('confirm-submit')));
  check(c('resume-plan').textContent.includes(failed) && !dialog.textContent.includes(reference.resume_from),
    'only the local failed run is resumable');
  press('close-review');
  await openRun(succeeded, 'succeeded');
  check(!c('resume') && !receipt.querySelector('.error-text') && visible(c('compare-record')),
    'success restored without the failed run checkpoint');
  keptDraft();
  await logout();
  check(!receipt.dataset.run && !receipt.textContent.trim() && !c('available-plans'), 'details cleared on logout');
  await login('Bob', 'canvas');
  await wait('second workspace', () => visible(operator('table.group')) && !c('reload-jobs').disabled);
  await openRun(reference.run_id, 'succeeded', external);
  check(c('run-source').textContent.includes(reference.resume_from) &&
    c('steps').querySelectorAll('[data-reused="true"]').length === 1 &&
    !local.some(id => receipt.textContent.includes(id)), 'local source and prior step are bound to second account');
  check(calls('jobs').every(row => row.args.expanded && !row.args.local_only && !row.receipts?.length),
    'consult the full job list before inferring a direct run');
  check(!['status','submit','run','delegate','import-capsule'].some(verb => calls(verb).length),
    'opening a direct record does not poll or run');
  check(calls('compare').length === 1 && calls('compare')[0].args.run === succeeded &&
    calls('compare')[0].args.capsule === capsule, 'compare against selected local run');
  await observe({cards,steps,output,flags,commands:trace.map(row => row.command)});
"""


@pytest.mark.parametrize("live_studio", [_existing_runs], indirect=True, ids=["direct-and-reference"])
@pytest.mark.parametrize("damaged", [False, True], ids=["empty", "unrelated-bad-ticket"])
def test_canvas_opens_existing_direct_runs_without_resubmission(live_studio, tmp_path, damaged, record_property):
    observed, resume, accounts, _ = live_studio
    ids = observed.get(timeout=45)
    assert ids.get("lease") == "ready", ids
    actor, = accounts.list(only="alice")
    alice = Workspace(tmp_path / "data", actor)
    capsule = ids["capsule"]
    before = snapshot(alice.capsules)
    requests = alice.base / "requests"
    queue = LocalQueue(accounts, actor)
    assert queue.jobs(expanded=True) == {"jobs": []}
    expected = {"jobs": []}
    if damaged:
        bad = requests / sha256(b"unrelated").hexdigest() / "queue.json"
        bad.parent.mkdir(parents=True)
        bad.write_bytes(b"{}")
        expected["unavailable_count"] = 1
    assert queue.jobs(expanded=True) == expected
    tickets = snapshot(requests)
    resume.set()
    done = observed.get(timeout=45)
    assert "output" in done, done
    record = alice.result(capsule, ids["succeeded"])
    assert record["result"] == done.pop("output")
    assert sorted(done["cards"]) == sorted(record["result"])
    assert done["steps"] == [step["id"] for step in record["steps"]]
    for run in (ids["foreign"], ids["parent"]):
        failure("not_found", alice.result, capsule, run)
        failure("resume_unavailable", alice.run, capsule, None, run)
    assert snapshot(alice.capsules) == before
    assert queue.jobs(expanded=True) == expected and snapshot(requests) == tickets
    plan = (alice.capsules / capsule / "plan.json").read_bytes()
    record_property("canvas_local_runs", json.dumps(dict(
        **ids, **done, acceptance=False, draft_preserved=True, queue=expected, queue_unchanged=True,
        cross_account_isolation=True, retained_after_queue_refresh=True,
        result_sha256=record["result_sha256"], plan_sha256=sha256(plan).hexdigest())))

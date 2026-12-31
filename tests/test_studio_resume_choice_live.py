"""Choose a specific local checkpoint in Studio under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from operonsi.accounts import Accounts
from operonsi.analysis import Workspace
from operonsi.analysis_queue import LocalQueue
from operonsi.capsules import interpreter
from test_analysis_checkpoints import _fail_at
from test_analysis_queue import failure, snapshot
from test_studio_analysis_live import _studio_cli, live_studio, studio_chrome
from test_studio_canvas_capsule_live import SETUP
from test_studio_canvas_exchange_live import FILES


def _checkpoint_choices(request, *, missing=False):
    root = request.getfixturevalue("tmp_path")
    cli = _studio_cli(root, "alice")
    try:
        full = cli("analysis", "group", "--csv-stdin", "--group", "team", "--value", "cost",
                   stdin="team,cost\nEast,3\nEast,5\nWest,7\n")
    finally:
        cli("logout")
    actor, = Accounts(root / "data", root / "secrets").list(only="alice")
    ws = Workspace(root / "data", actor)
    capsule = full["capsule_id"]
    sources = []
    for count in (1, 2):
        with request.getfixturevalue("monkeypatch").context() as patch:
            calls = _fail_at(patch, count + 1)
            failed = failure("step_failed", ws.run, capsule, f"prior-{count}").details["run_id"]
        record = ws.result(capsule, failed, include_failed=True)["record"]
        assert calls == [step["operator"]["operator_id"] for step in full["steps"][:count + 1]]
        assert record["checkpoint"] == dict(completed=count, total=3, remote=False)
        for actual, expected in zip(record["steps"][:count], full["steps"][:count], strict=True):
            assert expected == dict(actual, outputs={k: v for k, v in actual["outputs"].items() if k != "form"})
        assert "form" in record["steps"][0]["outputs"] and "form" not in full["steps"][0]["outputs"]
        sources.append(failed)
    ids = dict(capsule=capsule, success=full["run_id"], shorter=sources[0], longer=sources[1])
    scenario = SETUP + FILES + "\n  const ids = " + json.dumps(ids) + ";\n" + CHOOSE
    return scenario + (REJECT if missing else CONFIRM)


CHOOSE = r"""
  const {capsule, success, shorter, longer} = ids;
  const expected = new Map([[success,0], [shorter,1], [longer,2]]);
  const summaries = [];
  async function previewSource(run) {
    const previous = receipt.dataset.run;
    const checks = () => calls('list').filter(row => row.args?.capsule === capsule).length;
    const priorChecks = checks(), priorResults = calls('result').length;
    press('open-capsule');
    await wait('existing capsule', () => view('browse') && choices().length === 1);
    check(choices()[0].dataset.frozen === capsule, 'original frozen plan');
    const history = c('available-plans').querySelector('details');
    const rows = () => [...history.querySelectorAll('button[data-capsule-run]')];
    check(!history.open && checks() === priorChecks, 'inspect the checkpoint list only on expansion');
    history.querySelector('summary').click();
    await wait('verified run summaries', () => rows().length === expected.size &&
      rows().every(row => visible(row) && row.dataset.checkpoint !== undefined));
    check(view('browse') && !c('resume-plan') && !c('confirm-submit') && receipt.dataset.run === previous &&
      !history.querySelector('[aria-pressed="true"],[aria-selected="true"],:checked') &&
      checks() === priorChecks + 1 && calls('result').length === priorResults, 'no automatic run selection');
    const seen = {};
    for (const row of rows()) {
      const id = row.dataset.capsuleRun, count = expected.get(id);
      check(expected.has(id) && !seen[id] && row.dataset.checkpoint === String(count),
        'expected ' + count + ' reusable steps for ' + row.innerText);
      check(row.innerText.includes(id) && (!count || row.innerText.includes(count + ' / 3')),
        'completed and total steps visible for ' + id);
      seen[id] = row.innerText;
    }
    summaries.push(seen);
    rows().find(row => row.dataset.capsuleRun === run).click();
    await wait('selected failure', () => !dialog.open && receipt.dataset.run === run &&
      receipt.dataset.capsule === capsule && receipt.dataset.state === 'failed' && visible(c('resume')));
    check(c('progress').value === expected.get(run) && c('progress').max === 3 &&
      !c('outputs') && !c('job-list').childElementCount, 'only the selected partial run');
    press('resume');
    await wait('checkpoint preview', () => view('preview') && visible(c('confirm-submit')));
    const preview = c('resume-plan').innerText;
    const next = run === shorter ? 'chart · chart.bar' : 'summary · report.summary';
    const count = expected.get(run);
    check(preview.includes(next) && (preview.includes(count + ' / 3') || preview.includes(count + ' of 3')),
      'correct prefix, next node and operator');
    check(preview.includes(run) && !preview.includes(run === shorter ? longer : shorter) &&
      !preview.includes(success) && c('target').disabled && c('target').value === 'local' &&
      !['submit','run','delegate'].some(verb => calls(verb).length), 'explicit local confirmation only');
    return preview;
  }
  await observe({lease:'before', ...ids});
  const cancelled = await previewSource(longer);
  press('close-review');
  await wait('cancelled without a job', () => !dialog.open && visible(c('open-capsule')));
  const chosen = await previewSource(shorter);
  await observe({lease:'reviewed', cancelled, chosen, summaries});
"""


CONFIRM = r"""
  press('confirm-submit');
  await wait('new successful run', () => !dialog.open && receipt.dataset.state === 'succeeded' &&
    !expected.has(receipt.dataset.run) && visible(c('rerun')) && c('outputs'));
  const source = c('run-source').innerText;
  check(receipt.dataset.capsule === capsule && source.includes(shorter) && !source.includes(longer) &&
    c('progress').value === 3 && c('progress').max === 3 && !c('resume'), 'selected source retained');
  const steps = Array.from(c('steps').querySelectorAll('[data-step]'),
    row => [row.dataset.step, row.dataset.reused]);
  check(!calls('run').length && !calls('delegate').length && calls('submit').length === 1,
    'one confirmed submission');
  await observe({run:receipt.dataset.run, source, steps, submission:calls('submit')[0].args,
    output:JSON.parse(c('outputs').textContent)});
"""


@pytest.mark.parametrize("live_studio", [_checkpoint_choices], indirect=True, ids=["switch-checkpoint"])
def test_canvas_resumes_only_the_confirmed_history_row(live_studio, monkeypatch, record_property):
    events, proceed, accounts, _ = live_studio
    ids = events.get(timeout=45)
    assert ids.pop("lease", None) == "before", ids
    actor, = accounts.list(only="alice")
    queue = LocalQueue(accounts, actor)
    ws, capsule = queue.workspace, ids["capsule"]
    directory = ws.capsules / capsule
    before = snapshot(directory)
    assert {p.stem for p in (directory / "runs").glob("*.json")} == {
        ids["shorter"], ids["longer"], ids["success"]}
    assert queue.jobs() == {"jobs": []}
    proceed.set()
    reviews = events.get(timeout=45)
    assert reviews.pop("lease", None) == "reviewed", reviews
    assert snapshot(directory) == before and queue.jobs() == {"jobs": []}

    executed = []
    run = interpreter._run

    def observe(env, operator, *args, **kwargs):
        executed.append(operator[0]["operator_id"])
        return run(env, operator, *args, **kwargs)

    monkeypatch.setattr(interpreter, "_run", observe)
    proceed.set()
    done = events.get(timeout=45)
    assert "run" in done, done
    assert done["submission"]["capsule"] == capsule and done["submission"]["resume_from"] == ids["shorter"]
    new = done["run"]
    assert queue.jobs() == {"jobs": [dict(capsule_id=capsule, run_id=new, state="succeeded")]}
    original = ws.result(capsule, ids["success"])
    record = ws.result(capsule, new)
    assert record["resume_from"] == ids["shorter"] and record["reused_steps"] == 1
    assert executed == ["chart.bar", "report.summary"]
    assert done["steps"] == [[step["id"], str(i == 0).lower()] for i, step in enumerate(original["steps"])]
    assert record["steps"] == original["steps"]
    assert done.pop("output") == record["result"] == original["result"]
    after = snapshot(directory)
    new_file = (directory / "runs" / (new + ".json")).relative_to(directory)
    assert after.keys() - before.keys() == {new_file}
    assert {path: after[path] for path in before} == before
    hashes = {path.as_posix(): sha256(content).hexdigest() for path, (_, content) in before.items()}
    record_property("canvas_resume_choice", json.dumps(dict(
        **ids, **reviews, **done, acceptance=False, executed=executed, reused_steps=record["reused_steps"],
        result_sha256=record["result_sha256"], unchanged_sha256=hashes)))


def _missing_source(request):
    return _checkpoint_choices(request, missing=True)


REJECT = r"""
  const original = win.fetch;
  const errors = [];
  win.fetch = async (url, init) => {
    const response = await original.call(win, url, init);
    if (url === '/api/execute' && JSON.parse(init.body).command === 'analysis.submit')
      errors.push((await response.clone().json()).error?.code);
    return response;
  };
  press('confirm-submit');
  await wait('checkpoint rejected before admission', () => !dialog.open &&
    receipt.dataset.state === 'rejected' && visible(c('close-job')));
  const message = receipt.innerText, count = c('job-count').textContent;
  check(receipt.dataset.run === '' && receipt.dataset.capsule === capsule &&
    /未受理|Not accepted/.test(message) && /断点已失效|Checkpoint unavailable/.test(message) &&
    /未复用|Nothing reused/.test(message) && message.includes(shorter) && !message.includes(longer),
    'explain the rejected source without inventing a run');
  check(!c('job-list').childElementCount && count.match(/\d+/g)?.join() === '0,0' &&
    !['outputs','resume','refresh','rerun','retry-remote','cancel-job'].some(id => c(id)),
    'no pending entry, outputs or retry after rejection');
  press('close-job');
  check(!receipt.dataset.state && !receipt.textContent.trim() && doc.activeElement === c('open-capsule'),
    'return to the history control');
  press('open-capsule');
  await wait('same capsule', () => view('browse') && choices().length === 1 &&
    choices()[0].dataset.frozen === capsule);
  const history = c('available-plans').querySelector('details');
  history.querySelector('summary').click();
  const other = () => history.querySelector('[data-capsule-run="' + longer + '"]');
  await wait('other checkpoint still available', () => visible(other()) && other().dataset.checkpoint === '2');
  check(history.querySelectorAll('[data-capsule-run]').length === 2 && !history.innerText.includes(shorter) &&
    other().innerText.includes('2 / 3') && !c('confirm-submit'), 'no substitute selected');
  other().click();
  await wait('inspect the alternative explicitly', () => !dialog.open && receipt.dataset.run === longer &&
    visible(c('resume')) && c('progress').value === 2);
  check(calls('submit').length === 1 && !['delegate','run','status'].some(verb => calls(verb).length),
    'no automatic retry, fallback or polling');
  await observe({message,count,errors,submission:calls('submit')[0].args,alternative:receipt.dataset.run});
"""


@pytest.mark.parametrize("live_studio", [_missing_source], indirect=True, ids=["source-disappears"])
def test_canvas_does_not_switch_checkpoints_on_rejection(live_studio, monkeypatch, tmp_path, record_property):
    events, proceed, accounts, _ = live_studio
    ids = events.get(timeout=45)
    assert ids.pop("lease", None) == "before", ids
    actor, = accounts.list(only="alice")
    queue = LocalQueue(accounts, actor)
    ws, capsule = queue.workspace, ids["capsule"]
    directory = ws.capsules / capsule
    before = snapshot(directory)
    proceed.set()
    reviews = events.get(timeout=45)
    assert reviews.pop("lease", None) == "reviewed", reviews
    assert snapshot(directory) == before and queue.jobs() == {"jobs": []}

    # The browser has reviewed the shorter checkpoint. Make only that record
    # temporarily unavailable before it submits the confirmed request.
    source = directory / "runs" / (ids["shorter"] + ".json")
    held = tmp_path / "held-source.json"
    calls = _fail_at(monkeypatch, 100)
    source.rename(held)
    try:
        other = ws.result(capsule, ids["longer"], include_failed=True)["record"]
        assert other["checkpoint"] == dict(completed=2, total=3, remote=False)
        proceed.set()
        done = events.get(timeout=45)
        assert done.get("errors") == ["resume_unavailable"], done
        assert done["submission"]["capsule"] == capsule and done["submission"]["resume_from"] == ids["shorter"]
        assert done["alternative"] == ids["longer"]
        assert not source.exists() and not calls and queue.jobs(expanded=True) == {"jobs": []}
        assert not list((ws.base / "queue").glob("*.json"))
    finally:
        held.rename(source)
    assert snapshot(directory) == before
    record_property("canvas_resume_rejected", json.dumps(dict(
        **ids, **reviews, **done, acceptance=False, executed=calls, admitted_runs=0,
        unchanged_sha256={path.as_posix(): sha256(content).hexdigest() for path, (_, content) in before.items()})))

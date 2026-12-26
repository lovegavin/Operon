"""Choose a specific local checkpoint in Studio under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from operon.accounts import Accounts
from operon.analysis import Workspace
from operon.analysis_queue import LocalQueue
from operon.capsules import interpreter
from test_analysis_checkpoints import _fail_at
from test_analysis_queue import failure, snapshot
from test_studio_analysis_live import _studio_cli, live_studio, studio_chrome
from test_studio_canvas_capsule_live import SETUP
from test_studio_canvas_exchange_live import FILES


def _checkpoint_choices(request):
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
        assert record["steps"][:count] == full["steps"][:count]
        sources.append(failed)
    ids = dict(capsule=capsule, success=full["run_id"], shorter=sources[0], longer=sources[1])
    return SETUP + FILES + "\n  const ids = " + json.dumps(ids) + ";\n" + CHOOSE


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

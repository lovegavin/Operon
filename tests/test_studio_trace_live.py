"""Review two saved runs in Studio per docs/protocol/capsule-run.md."""

import pytest

from test_analysis_metric_review import CSV, _graph, _json
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_revisions_live import other_client


TRACE = r"""/* canvas */
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const c = id => q('#canvas-' + id);
  const dialog = c('review-dialog');
  const calls = [], send = win.fetch;
  win.fetch = async (url, init) => {
    if (url === '/api/execute') calls.push(JSON.parse(init.body));
    return send.call(win, url, init);
  };
  await wait('palette', () => q('#canvas-palette [data-operator]'));
  await observe({lease:'ready'});
  c('open-capsule').click();
  const runs = () => [...dialog.querySelectorAll('[data-capsule-run]')];
  await wait('two runs', () => runs().length === 2);
  const [current, base] = runs();
  const selected = current.dataset.capsuleRun, other = base.dataset.capsuleRun;
  current.closest('details').querySelector('summary').click();
  current.click();
  await wait('verified history', () => !dialog.open && c('trace-run'));
  c('trace-run').click();
  const picker = () => c('trace-base');
  await wait('available baseline', () => picker() && !picker().disabled);
  check(c('trace-submit').disabled && picker().options.length === 2, 'no default choice');
  check(picker().options[1].text.includes(other), 'other run ID');
  picker().selectedIndex = 1;
  picker().dispatchEvent(new win.Event('change', {bubbles:true}));
  c('trace-submit').click();
  await wait('trace', () => dialog.dataset.view === 'trace-result' && c('trace-first'));
  check(c('trace-first').textContent === 'grouped', 'first difference at reader');
  check(dialog.textContent.includes(other) && dialog.textContent.includes(selected), 'both identities');
  const changed = id => q('[data-trace-step="' + id + '"]');
  check(changed('grouped').open && !changed('chart').open, 'matching chart remains collapsed');
  check(changed('grouped').textContent.includes('form') && changed('grouped').textContent.includes('groups'), 'two ports');
  check(/最终结果一致|Final results match/.test(c('review-note').textContent), 'same final file');
  c('trace-again').click();
  await wait('choose again', () => picker() && !picker().disabled);
  check(!picker().value && c('trace-submit').disabled, 'explicit re-selection');
  picker().selectedIndex = 1;
  picker().dispatchEvent(new win.Event('change', {bubbles:true}));
  c('trace-key').value = 'missing';
  c('trace-submit').click();
  await wait('unaligned', () => dialog.dataset.view === 'trace-result' && c('trace-first'));
  check(/无法对齐|Cannot align/.test(changed('grouped').textContent), 'no implicit fallback for unknown sample key');
  c('close-review').click();
  check(!dialog.open && c('trace-run'), 'keeps current receipt');
  await observe({calls,selected,other});
"""


@pytest.mark.parametrize("live_studio", [TRACE], indirect=True, ids=["different-capsules"])
def test_compare_history_without_execution(other_client, record_property):
    observations, resume, api, _ = other_client
    ids = {}
    for value in ("实收", "预算"):
        rev = api("save", graph=_json(_graph(value)))["revision"]
        cap = api("build", revision=rev, inputs=_json({"csv": CSV}))["capsule_id"]
        current = api("run", capsule=cap, retain_forms=True)
        ids[current["run_id"]] = cap
    initial = api("list")
    resume.set()
    results = observations.get(timeout=40)
    assert "selected" in results, results
    assert set(ids) == {results["selected"], results["other"]}
    calls = results["calls"]
    assert not any(c["command"] in ("analysis.run", "analysis.build", "analysis.submit", "analysis.save",
                                     "analysis.delegate", "analysis.import-capsule") for c in calls)
    request, keyed = [c["args"] for c in calls if c["command"] == "analysis.trace"]
    assert keyed == dict(request, sample_key="missing")
    assert request == {"capsule": ids[results["selected"]], "run": results["selected"],
                       "base_capsule": ids[results["other"]], "base_run": results["other"]}
    assert api("list") == initial
    record_property("trace_request", _json(request))

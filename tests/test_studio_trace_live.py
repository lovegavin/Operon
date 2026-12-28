"""Review two saved runs in Studio per docs/protocol/capsule-run.md."""

import json

import pytest

from test_analysis_metric_review import CSV, _graph, _json
from test_official_form_formats import _node
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import runtime
from test_studio_canvas_revisions_live import other_client
from test_studio_operator_catalog_live import official_library, tables


SETUP = r"""/* canvas */
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const c = id => q('#canvas-' + id);
  const dialog = c('review-dialog');
  const calls = [], send = win.fetch;
  win.fetch = async (url, init) => {
    if (url === '/api/execute') calls.push(JSON.parse(init.body));
    return send.call(win, url, init);
  };
  await wait('palette', () => q('#canvas-palette [data-operator]'));
"""

OPEN_TRACE = r"""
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
"""

TRACE = SETUP + OPEN_TRACE + r"""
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
def test_compare_history_without_execution(runtime, other_client, record_property):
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


def _localized_trace(locale):
    return SETUP + """
  await workspacePage('profile');
  q('#lang').value = '%s';
  q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
  await workspacePage('canvas');
""" % locale + OPEN_TRACE + r"""
  const summaries = {};
  for (const row of dialog.querySelectorAll('[data-trace-step]')) {
    check(row.open, 'changed reader is expanded');
    summaries[row.dataset.traceStep] = row.textContent;
  }
  const detail = dialog.querySelectorAll('.canvas-trace-result pre');
  await observe({calls, selected, other, summaries, details:detail[detail.length-1].textContent});
"""


@pytest.mark.parametrize("locale,live_studio", [(lang, _localized_trace(lang)) for lang in ("zh", "en")],
                         indirect=["live_studio"], ids=["Chinese", "English"])
def test_review_large_differences_without_rounding(locale, runtime, official_library, other_client, record_property):
    observations, resume, api, _ = other_client
    nodes = [dict(_node("read_table", "input.csv", format="csv_header", columns=key), id=key)
             for key in ("amount", "credit", "debit")]
    graph = dict(graph_id="trace_values", inputs={"csv": {"type": "text", "file": "values.csv"}},
                 nodes=nodes, outputs={})
    revision = api("save", graph=_json(graph))["revision"]
    # Each direction includes both a unit baseline and a column of zero baselines.
    sources = {}
    for rows in ("1,0,4\n9007199254740994,0,4\n", "9007199254740994,4,0\n1,4,0\n"):
        csv = "amount,credit,debit\n" + rows
        cap = api("build", revision=revision, inputs=_json({"csv": csv}))["capsule_id"]
        run = api("run", capsule=cap, retain_forms=True)
        sources[run["run_id"]] = csv
    before = api("list")
    resume.set()
    seen = observations.get(timeout=45)
    assert "details" in seen, seen
    request, = [c["args"] for c in seen["calls"] if c["command"] == "analysis.trace"]
    assert set(sources) == {seen["selected"], seen["other"]}
    assert (request["run"], request["base_run"]) == (seen["selected"], seen["other"])
    report = api("trace", **request)
    summaries = seen["summaries"]
    record_property("studio_integer_trace", _json(dict(locale=locale, sources=sources, request=request,
                                                       summaries=summaries, details=seen["details"], report=report)))
    assert report["steps"] == json.loads(seen["details"])
    expected = 2**53 + 1
    absolute = "最大绝对差" if locale == "zh" else "Max absolute difference"
    relative = "最大相对差（非零基准）" if locale == "zh" else "Max relative difference (nonzero baseline)"
    missing = "无可比较的非零基准值" if locale == "zh" else "No comparable nonzero baseline values"
    assert f"{absolute} {expected}" in summaries["amount"]
    assert f"{relative} {expected}" in summaries["amount"]
    for key in ("max_abs", "max_relative_nonzero_base"):
        assert f'"{key}": {expected}' in seen["details"]
    zero, nonzero = ("credit", "debit") if "\n1,0,4\n" in sources[seen["other"]] else ("debit", "credit")
    assert missing in summaries[zero] and relative not in summaries[zero]
    assert f"{relative} 1" in summaries[nonzero] and missing not in summaries[nonzero]
    assert api("list") == before

"""Saved revision inspection in Studio under docs/protocol/graph.md."""

from copy import deepcopy
import json

import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_revisions_live import DRIVER, _column, _verify_trace, other_client
from test_studio_canvas_validation_live import numeric_library


COMPARE = DRIVER + r"""
  await open(first, 'grouped', '预算');
  node('input.csv').click();
  const raw = () => q('#canvas-inspector [data-input-text]');
  raw().value = draftCSV;
  raw().dispatchEvent(new win.Event('input', {bubbles:true}));
  await observe({lease:'draft', first});
  await revisions();
  await wait('both revisions', () => rows().length === 2);
  const second = rows().find(row => row.dataset.canvasGraphLoad !== first).dataset.canvasGraphLoad;
  const panel = canvas('revision-review');
  const baseline = () => q('[data-canvas-graph-base="' + first + '"]');
  const select = () => q('[data-canvas-graph-compare="' + second + '"]');
  const changes = () => Array.from(panel.querySelectorAll('tbody tr'));
  check(panel.hidden && baseline(), 'no automatic comparison');
  baseline().click();
  check(!panel.hidden && select(), 'explicit baseline');
  search(second);
  check(rows().length === 1 && select(), 'keep baseline while filtering');
  delay = 'analysis.show';
  select().click();
  await wait('held comparison', () => Boolean(release));
  panel.querySelector('[data-review-clear]').click();
  release();
  await new Promise(resolve => setTimeout(resolve, 100));
  check(panel.hidden && !changes().length, 'discard obsolete reply');
  search('');
  baseline().click();
  select().click();
  await wait('detailed comparison', () => changes().length === 5);
  const fields = changes().map(row => [row.dataset.reviewKind, ...Array.from(row.cells).slice(1).map(c=>c.textContent)]);
  check(panel.textContent.includes('<em>Review</em>') && !panel.querySelector('em'), 'literal name');
  check(panel.querySelectorAll('code[title]').length === 2, 'both revisions identified');
  check(panel.querySelector('.revision-review-scroll').scrollWidth <= panel.clientWidth + 1, 'long values wrap');
  language('en');
  check(panel.textContent.includes('5 changes') && panel.textContent.includes('Before'), 'English review');
  const previous = calls('list').length;
  canvas('saved-refresh').click();
  await wait('refresh saved list', () => calls('list')[previous]?.code === 'ok' && changes().length === 5);
  language('zh');
  check(panel.textContent.includes('共 5 处改动') && panel.textContent.includes('基准值'), 'Chinese review');
  check(changes()[1].cells[2].textContent === fields[1][2], 'refresh retains long numbers');
  canvas('saved-pool').hidePopover();
  check(panel.hidden && !panel.textContent && raw().value === draftCSV && version() === first,
        'close without replacing canvas');
  check(!sentRaw, 'draft text stays on the canvas');
  await revisions();
  baseline().click();
  release = null;
  delay = 'analysis.show';
  select().click();
  await wait('late reply before logout', () => Boolean(release));
  await logout();
  q('#login-account').value = 'bob';
  q('#login-password').value = 'Bob-Test-12345';
  q('#login-form').requestSubmit();
  await wait('second account', () => q('#whoami').textContent === 'bob' && palette());
  release();
  await new Promise(resolve => setTimeout(resolve, 100));
  await revisions();
  check(!rows().length && panel.hidden && !panel.textContent && !baseline(), 'late reply cannot cross accounts');
  await observe({first,second,trace,paths,fields});
"""


@pytest.mark.parametrize("live_studio", [COMPARE], indirect=True, ids=["review-typed-changes"])
def test_saved_revision_review_preserves_canvas_and_numbers(numeric_library, other_client, record_property):
    observations, resume, api, _ = other_client
    graph = _column(api("discover")["example"]["graph"], "预算")
    reader = graph["nodes"][0]
    graph["nodes"] = [reader, dict(
        id="count", inputs={"form": reader["id"] + ".form"},
        operator=dict(library_id="prices", library_version="2.0.0", operator_id="prices.count"),
        params=dict(limit=9007199254740993, threshold=5.0, zero=-0.0, __proto__=10**319))]
    graph["outputs"] = {"count": "count.rows"}
    first = api("save", graph=json.dumps(graph))["revision"]
    resume.set()
    assert observations.get(timeout=35) == {"lease": "draft", "first": first}
    new = deepcopy(graph)
    new["name"] = "<em>Review</em>"
    new["nodes"][1]["params"] = dict(limit=9007199254740994, threshold=5, zero=0.0, __proto__=10**319 + 1)
    second = api("save", graph=json.dumps(new), base_revision=first)["revision"]
    resume.set()
    seen = observations.get(timeout=45)
    assert seen.get("second") == second, seen
    trace = _verify_trace(seen, record_property)
    assert [(t["revision"], t.get("base")) for t in trace if t["command"] == "analysis.show"] == [
        (first, None), (second, first), (second, first), (second, first)]
    assert seen["fields"][1:] == [
        ["parameter", str(10**319), str(10**319 + 1)],
        ["parameter", "9007199254740993", "9007199254740994"],
        ["parameter", "5.0", "5"], ["parameter", "-0.0", "0.0"]]
    assert not api("list")["capsules"]

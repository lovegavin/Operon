"""Real layout and access checks for the docs/protocol/asset-plan.md picker."""

import json
from pathlib import Path

import pytest

from sales_library import _install
from test_studio_analysis_live import live_studio, studio_chrome


STYLE = Path(__file__).resolve().parents[1] / "src/web/v0/studio/style.css"


def test_asset_operator_hidden_rule_overrides_picker_display():
    css = STYLE.read_text(encoding="utf-8")
    hidden_rule = ".assets-page .operator-picker.asset-operator-list[hidden] { display: none !important; }"
    assert hidden_rule in css
    picker = css.index(".operator-picker.asset-operator-list { display: flex !important;")
    hidden = css.index(hidden_rule)
    assert hidden > picker


def _setup(request):
    _install(request.getfixturevalue("tmp_path"), "https://example.invalid", union=True)
    return PICKER


PICKER = r"""
  const win = doc.defaultView, id = name => doc.getElementById(name);
  const toggle = id("asset-operators-toggle"), list = id("asset-operators");
  const filter = id("asset-operator-filter"), picker = id("asset-plan-library");
  const boxes = () => [...list.querySelectorAll("input[data-asset-operator]")];
  await workspacePage("assets");
  check(id("asset-authoring").hidden && !boxes().length && !toggle.getClientRects().length,
    "ordinary accounts do not choose plan operators");
  await logout();
  await login("Owner", true);
  await workspacePage("assets");
  await wait("installed sample", () => !id("asset-authoring").inert &&
    [...picker.options].some(option => option.value === "sample-sales@1.0.0"));
  picker.value = "sample-sales@1.0.0";
  picker.dispatchEvent(new win.Event("change", {bubbles:true}));
  check(boxes().map(box => box.value).sort().join() === "count,empty,total", "exact test release");
  const box = boxes().find(item => item.value === "total");
  box.click();
  filter.value = "total";
  filter.dispatchEvent(new win.Event("input", {bubbles:true}));
  const states = [];
  function assertPicker(expanded, label) {
    check(!toggle.disabled && toggle.getClientRects().length && toggle.textContent === label &&
      toggle.getAttribute("aria-expanded") === String(expanded), "accessible action " + label);
    check(list.hidden === !expanded && Boolean(list.getClientRects().length) === expanded &&
      (win.getComputedStyle(list).display === "none") === !expanded, "layout " + label);
    check(box.checked && boxes().filter(item => item.checked).length === 1 &&
      !id("asset-resolve-library").disabled && filter.value === "total", "selection and filter");
    check(boxes().filter(item => item.getClientRects().length).length === Number(expanded),
      "only the matching operator may be visible");
    toggle.focus();
    box.focus();
    check(doc.activeElement === (expanded ? box : toggle), "collapsed entries cannot be focused");
    states.push([label, expanded]);
  }
  assertPicker(true, "折叠清单");
  toggle.click();
  assertPicker(false, "展开清单");
  id("lang").value = "en";
  id("lang").dispatchEvent(new win.Event("change", {bubbles:true}));
  assertPicker(false, "Expand list");
  toggle.click();
  assertPicker(true, "Collapse list");
  toggle.click();
  assertPicker(false, "Expand list");
  await observe({states});
"""


@pytest.mark.parametrize("live_studio", [_setup], indirect=True, ids=["layout"])
def test_asset_operator_toggle_updates_hidden_and_accessible_state(live_studio, record_property):
    seen = live_studio[0].get(timeout=45)
    assert seen == {"states": [
        ["折叠清单", True], ["展开清单", False], ["Expand list", False],
        ["Collapse list", True], ["Expand list", False],
    ]}, seen
    record_property("asset_picker", json.dumps(seen, ensure_ascii=False))

"""Regression assertions for collapsing the asset operator picker.

The picker has an author display:flex !important rule, so a same-specificity
hidden rule is ineffective. The hidden state must have a more specific rule.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STYLE = ROOT / "src/web/v0/studio/style.css"
APP = ROOT / "src/web/v0/studio/app.js"


def test_asset_operator_hidden_rule_overrides_picker_display():
    css = STYLE.read_text(encoding="utf-8")
    hidden_rule = ".assets-page .operator-picker.asset-operator-list[hidden] { display: none !important; }"
    assert hidden_rule in css
    picker = css.index(".operator-picker.asset-operator-list { display: flex !important;")
    hidden = css.index(hidden_rule)
    assert hidden > picker


def test_asset_operator_toggle_updates_hidden_and_accessible_state():
    app = APP.read_text(encoding="utf-8")
    assert 'const toggle = $("#asset-operators-toggle");' in app
    assert 'state.assetOperatorsCollapsed ? "展开清单" : "折叠清单"' in app
    assert 'setAttribute("aria-expanded"' in app
    assert "host.hidden = Boolean(state.assetOperatorsCollapsed);" in app

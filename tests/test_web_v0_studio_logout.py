"""Regression guard for account-scoped Studio state on logout.

The v2 asset workspace is rendered outside the list that resetSessionView
originally cleared.  Its editor and the graph/capsule/receipt caches must be
part of the same logout reset so the next account cannot see the prior
account's editor (the V2-25 dry-run leak).
"""

from pathlib import Path


def _reset_session_body() -> str:
    studio = Path(__file__).resolve().parent.parent / "src" / "web" / "v0" / "studio"
    js = (studio / "app.js").read_text(encoding="utf-8")
    start = js.index("function resetSessionView() {")
    end = js.index("\nfunction showLogin", start)
    return js[start:end]


def test_logout_closes_asset_editor_and_clears_v2_account_caches() -> None:
    body = _reset_session_body()
    for token in (
        "closeAssetPlanEditor();",
        "state.editingAssetPlan = null;",
        "state.assetFileEntries = [];",
        "state.assetLibraries = [];",
        "state.assetOperators = [];",
        "canvasGraphPool.rows = [];",
        "canvasGraphPool.loaded = false;",
        "canvasState.nodes = [];",
        "canvasState.graphs = [];",
        'state.capsules = [];',
        'state.invalidCapsules = [];',
        'state.capsuleGraphError = "";',
        "resetHistoryView();",
        "resetFetchView();",
        '"#asset-saved-rows"',
        '"#asset-editor-title"',
        '"#asset-dep-editor-selector"',
        '"#canvas-saved-search"',
        '"#asset-upload-file"',
    ):
        assert token in body, f"resetSessionView must clear account-scoped UI state: {token}"


def test_logout_resets_receipt_filters_and_visible_history() -> None:
    studio = Path(__file__).resolve().parent.parent / "src" / "web" / "v0" / "studio"
    js = (studio / "app.js").read_text(encoding="utf-8")
    helper = js.split("function resetHistoryView() {", 1)[1].split("\n}", 1)[0]
    for token in ('b80ReceiptView.family = "all";', 'b80ReceiptView.page = 1;', 'b80ReceiptItems = [];',
                  'b80Tasks = [];', '"#receipt-rows"', '"#receipt-detail"', '"#task-detail"'):
        assert token in helper, token


def test_operator_pagination_size_is_defined_for_rendering() -> None:
    studio = Path(__file__).resolve().parent.parent / "src" / "web" / "v0" / "studio"
    js = (studio / "app.js").read_text(encoding="utf-8")
    start = js.index("function renderOperatorList() {")
    end = js.index("\nfunction ", start + 1)
    body = js[start:end]
    assert "OPERATOR_PAGE_SIZE" in body
    assert "const OPERATOR_PAGE_SIZE = 40;" in js


def test_enter_app_does_not_block_first_paint_on_remote_root_targets() -> None:
    studio = Path(__file__).resolve().parent.parent / "src" / "web" / "v0" / "studio"
    js = (studio / "app.js").read_text(encoding="utf-8")
    start = js.index("async function enterApp() {")
    end = js.index("\n}\n", start)
    body = js[start:end]
    assert "await Promise.all([refreshStatus(), refreshCatalog(), refreshReceipts()]);" in body
    assert "loadRootTargets()" not in body
    assert "route();" in body

"""Focused Studio contracts for fast task progress and sealed-receipt opening."""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "src" / "web" / "v0" / "studio" / "app.js").read_text(encoding="utf-8")


def _function(name: str) -> str:
    # Legacy helpers with some of the same names remain earlier in this file;
    # the build80 Studio implementation is the last top-level definition.
    matches = list(re.finditer(
        r"(?ms)^(?:async )?function " + re.escape(name) + r"\(.*?(?=^(?:async )?function |\Z)",
        APP,
    ))
    assert matches, name
    return matches[-1].group(0)


def test_refresh_receipts_reads_tasks_before_slow_receipt_join_and_reconciles_after():
    body = _function("refreshReceipts")
    loading = body.index("view.loading = true;")
    receipt_fetch = body.index("await api(`/api/receipts?limit=500${suffix}`)")
    early = re.search(r"await refreshTasks\(\)\.catch\(\(\) => \{\}\);", body)
    assert early, "refreshReceipts must complete the fast task-list read before requesting receipts"
    assert loading < early.start() < receipt_fetch
    # The original post-join refresh stays: the quick task view is reconciled
    # with the same server state after the slower receipt join completes.
    reconciled = body.index("await refreshTasks();", receipt_fetch)
    assert receipt_fetch < reconciled < body.index("if (b80ReceiptId) await b80RefreshOpenReceipt();", receipt_fetch)
    assert body.index("} finally {", receipt_fetch) < body.index("if (seq === view.seq) view.loading = false;", receipt_fetch)


def test_task_refresh_keeps_the_existing_full_page_and_does_not_drop_older_rows():
    tasks = _function("refreshTasks")
    assert 'await api("/api/tasks?limit=50")' in tasks
    assert "b80Tasks = Array.isArray(document.tasks) ? document.tasks : [];" in tasks
    assert ".slice(" not in tasks
    assert "filter(" not in tasks
    render = _function("b80RenderTaskLists")
    assert "b80Tasks.length\n      ? b80Tasks.map(b80TaskRow).join(\"\")" in render
    # The earlier read must be allowed to fail without aborting the receipt
    # path; refreshTasks owns its error presentation and busy-state reset.
    assert "b80TaskBusy = true;" in tasks
    assert "if (epoch === state.sessionEpoch) b80TaskBusy = false;" in tasks.split("finally {", 1)[1]


def test_task_detail_sealed_and_live_receipt_buttons_have_a_delegated_click_handler():
    render = _function("b80RenderTask")
    assert 'data-open-receipt="${esc(task.receipt_id)}"' in render
    assert 'data-open-live-receipt="${esc("live:" + task.task_id)}"' in render
    handlers = re.findall(r'(?ms)^document\.addEventListener\("click", \(event\) => \{.*?^\}\);', APP)
    handler = next(block for block in handlers if "target.dataset.openReceipt" in block)
    assert 'event.target.closest ? event.target.closest("button, a") : null' in handler
    assert "if (target.dataset.openReceipt) { showReceipt(target.dataset.openReceipt);" in handler
    assert "else if (target.dataset.openLiveReceipt) { showReceipt(target.dataset.openLiveReceipt);" in handler
    show = _function("showReceipt")
    assert "b80ReceiptId = receiptId;" in show
    assert "b80RenderedReceipt = \"\";" in show
    assert 'await b80RefreshOpenReceipt();' in show


def test_show_receipt_scrolls_the_rendered_receipt_detail_not_the_button_container():
    show = _function("showReceipt")
    refresh = show.index("await b80RefreshOpenReceipt();")
    reveal = show.index('detail.scrollIntoView({ behavior: "smooth", block: "start" });')
    assert refresh < reveal
    assert "if (b80ReceiptId !== receiptId) return;" in show
    assert "if (detail && !detail.hidden)" in show
    # Opening a receipt must not hide or replace the still-present task detail.
    assert "#task-detail" not in show
    handlers = re.findall(r'(?ms)^document\.addEventListener\("click", \(event\) => \{.*?^\}\);', APP)
    handler = next(block for block in handlers if "target.dataset.openReceipt" in block)
    assert "scrollIntoView" not in handler
    assert "b80-detail-actions" not in handler


def test_clearing_receipt_detail_resets_identity_cache_and_pending_requests():
    clear = _function("b80ClearReceiptDetail")
    assert s_index(clear, "b80ReceiptId = null;") < s_index(clear, "b80DetailSeq += 1;")
    assert 'b80RenderedReceipt = "";' in clear
    assert "detail.hidden = true; detail.innerHTML = \"\";" in clear


def s_index(text: str, needle: str) -> int:
    return text.index(needle)


def test_receipts_render_keeps_an_explicitly_opened_receipt_during_polling():
    # The periodic receipt-list refresh renders the same list and must not
    # dismiss a receipt opened from a task or a receipt outside this page.
    # Explicit paging/filter/leave actions below invalidate the selection.
    render = _function("b80ReceiptsRender")
    assert "b80ClearReceiptDetail" not in render
    assert "b80ReceiptId" not in render


def test_receipts_polling_does_not_open_details_after_a_superseded_request():
    refresh = _function("refreshReceipts")
    reconcile = refresh.index("await refreshTasks();", refresh.index("b80UpdateUpdatedTime"))
    guard = refresh.index("if (seq !== view.seq) return;", reconcile)
    assert guard < refresh.index("if (b80ReceiptId) await b80RefreshOpenReceipt();")


def test_receipt_paging_invalidates_old_list_and_detail_before_redraw():
    invalidate = _function("b80InvalidateReceiptListForPaging")
    assert "b80ReceiptView.seq += 1;" in invalidate
    assert "b80ReceiptView.loading = false;" in invalidate
    assert "b80ClearReceiptDetail();" in invalidate
    pager = APP[APP.index("function bindReceiptFamilyPager()"):]
    for marker in (
        'b80ReceiptView.page -= 1; b80InvalidateReceiptListForPaging(); b80ReceiptsRender();',
        'b80ReceiptView.page += 1; b80InvalidateReceiptListForPaging(); b80ReceiptsRender();',
    ):
        assert marker in pager
    size = pager[pager.index('const size = $("#receipt-page-size");'):]
    assert size.index("b80InvalidateReceiptListForPaging();") < size.index("b80ReceiptView.pageSize = value;")
    assert size.index("b80ReceiptView.pageSize = value;") < size.index("b80ReceiptsRender();")


def test_leaving_receipts_clears_detail_and_switching_family_clears_old_selection():
    route = _function("route")
    assert 'if (name !== "receipts" && b80ReceiptId) b80ClearReceiptDetail();' in route
    assert route.index("b80ClearReceiptDetail();") < route.index('if (name === "receipts") refreshReceipts();')
    pager = APP[APP.index("function bindReceiptFamilyPager()"):]
    assert 'if (family !== b80ReceiptView.family) b80ClearReceiptDetail();' in pager
    assert pager.index("b80ClearReceiptDetail();") < pager.index("refreshReceipts();")

"""Regression tests for the receipt-to-task detail link in Studio.

The receipts page is a hash-routed SPA.  The task link is an in-page action;
it must not let an anchor default of ``#task`` navigate the router away to
the overview while the task detail is being rendered inside the receipts page.
"""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def studio_app():
    return (ROOT / "src" / "web" / "v0" / "studio" / "app.js").read_text(encoding="utf-8")


def test_task_link_keeps_receipts_route():
    app = studio_app()
    links = re.findall(r'<a[^>]*data-open-task="[^"]+"[^>]*>', app)
    assert len(links) == 1
    link = links[0]
    assert 'href="#/receipts"' in link
    assert 'href="#task"' not in link


def test_task_link_cancels_anchor_navigation_and_opens_in_page_detail():
    app = studio_app()
    branch = re.search(r"else if \(target\.dataset\.openTask\) \{([^}]+)\}", app)
    assert branch is not None
    code = branch.group(1)
    assert "event.preventDefault();" in code
    assert "b80OpenTaskFromElement(target);" in code
    # The previous implementation called showTask directly without cancelling
    # the href default.  Keep the regression assertion explicit and narrow.
    assert "showTask(target.dataset.openTask)" not in code


def test_open_task_helper_accepts_receipt_link_and_row_datasets():
    app = studio_app()
    helper = re.search(
        r"function b80OpenTaskFromElement\(element\) \{(.*?)\n\}", app, re.S
    )
    assert helper is not None
    code = helper.group(1)
    assert "element.dataset.taskId || element.dataset.openTask" in code
    assert 'location.hash = "#/receipts"' in code
    assert "showTask(id)" in code
    assert '#task-detail' in code and "scrollIntoView" in code

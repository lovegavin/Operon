"""Focused contract tests for the V2-16 Studio module page.

The Studio module page is a read-only declarative surface plus the safe actions
that the ui/1 manifests explicitly expose.  These checks guard the parts that
went wrong in the build86 video candidate: the page only echoing titles, not
showing discovered module metadata/status, hiding pending state, and dropping
the result of an executed action.
"""

from __future__ import annotations

from pathlib import Path

STUDIO = Path(__file__).resolve().parents[1] / "src" / "web" / "v0" / "studio"


def _sources() -> tuple[str, str, str]:
    return (
        (STUDIO / "index.html").read_text(encoding="utf-8"),
        (STUDIO / "app.js").read_text(encoding="utf-8"),
        (STUDIO / "style.css").read_text(encoding="utf-8"),
    )


def _between(text: str, start: str, end: str) -> str:
    left = text.index(start)
    return text[left:text.index(end, left)]


def test_module_surface_is_bounded_to_catalog_and_ui_manifest_paths() -> None:
    html, js, _ = _sources()
    assert 'id="page-modules"' in html
    assert 'id="modules-root"' in html
    assert 'id="modules-status"' in html

    loader = _between(js, "async function loadModules()", "// ---------------------------------------------------------------- canvas")
    assert "Promise.allSettled([" in loader
    for command in ('runQuery("module.list")', 'runQuery("module.pages")', 'runQuery("root.status")'):
        assert command in loader
    assert "state.modulePages = pages;" in loader
    assert "state.moduleCatalog =" in loader
    assert "moduleInventory(state.moduleCatalog, allPages)" in loader
    assert "renderModuleInventory(inventory)" in loader
    assert "renderModulePending(outcomes[2])" in loader
    # The new page never invents module lifecycle commands.
    assert "module.install" not in js and "module.upgrade" not in js
    assert "module.approve" not in js and "module.deny" not in js


def test_inventory_shows_name_version_status_and_declarative_tags() -> None:
    _, js, css = _sources()
    inventory = _between(js, "function moduleInventory(", "function renderModulePending(")
    for token in (
        "item.module",
        "item.version",
        "entry.description",
        "item.dataset.version = String(entry.version",
        "item.dataset.status = availability;",
        'name.className = "module-name";',
        'version.className = "module-version";',
        "module-status-${availability}",
        "状态：声明式页面可用",
        "Status: declarative page available",
        "状态：无声明式页面",
        "Status: no declarative page",
        "状态：页面不可用",
        "Status: page unavailable",
        "已发现的模块",
        "Discovered modules",
    ):
        assert token in inventory, token
    assert "badge.textContent = moduleTagLabel(item.module);" in js
    assert '.module-tag' in css
    for cls in (".module-inventory", ".module-status-ready", ".module-status-error", ".module-status-missing"):
        assert cls in css


def test_pending_state_is_honest_when_status_field_is_missing_or_nonzero() -> None:
    _, js, _ = _sources()
    pending = _between(js, "function renderModulePending(", "function renderModuleActionNotice(")
    assert 'Object.prototype.hasOwnProperty.call(rootStatus, "pending_modules")' in pending
    assert "当前根未提供待处理模块状态。" in pending
    assert "This root did not provide pending-module status." in pending
    assert "Array.isArray" not in pending  # only the aggregate count is exposed; do not invent rows
    assert "if (pending === 0)" in pending
    assert "没有待处理的模块操作。" in pending and "No pending module actions." in pending
    assert "待处理模块：${pending} 个" in pending
    assert "mailbox_backlog" in pending
    # A rejected root.status is shown as an error, not as a clean zero state.
    assert 'outcome.status !== "fulfilled"' in pending
    assert 'line.classList.add("error")' in pending


def test_safe_action_result_is_retained_for_success_and_failure() -> None:
    _, js, css = _sources()
    panel = _between(js, "function renderPanel(", "async function renderModule(")
    assert 'if (action.ticket && action.ticket !== "none")' in panel
    assert "ticket = await requestTicket(action.command);" in panel
    assert "const outcome = await executeCommand(action.command, args, ticket);" in panel
    assert "ok: Boolean(outcome && outcome.ok === true)," in panel
    assert "state.moduleActionNotice = {" in panel
    catch = panel[panel.index("} catch (error) {"):]
    assert "ok: false," in catch
    assert "error: { code: error.code || \"error\", message: error.message || String(error) }," in catch
    assert "const outcomeError = outcome && outcome.ok !== true ? outcome.error : null;" in panel
    assert "error: outcomeError" in panel
    assert panel.index("state.moduleActionNotice = {") < panel.index("await loadModules();")
    # loadModules refreshes rows while keeping the in-memory notice visible.
    loader = _between(js, "async function loadModules()", "// ---------------------------------------------------------------- canvas")
    assert "const notice = renderModuleActionNotice();" in loader
    assert "root.appendChild(notice);" in loader

    notice = _between(js, "function renderModuleActionNotice()", "function renderPanel(")
    assert 'box.dataset.ok = notice.ok ? "true" : "false";' in notice
    assert 'box.dataset.command = notice.command;' in notice
    assert 'ok: true' in notice and 'ok: false' in notice
    assert 'L("成功", "success")' in notice and 'L("失败", "failure")' in notice
    assert "notice.outcome.result !== undefined ? notice.outcome.result : notice.outcome" in notice
    assert "const failure = notice.error || (notice.outcome && notice.outcome.ok === false ? notice.outcome.error : null);" in notice
    assert "if (failure) {" in notice
    assert "最近一次模块操作" in notice and "Last module action" in notice
    assert ".module-action-result.is-ok" in css and ".module-action-result.is-error" in css


def test_module_dynamic_labels_rerender_bilingually() -> None:
    _, js, _ = _sources()
    rendering = _between(js, "async function renderModule(", "async function loadModules()")
    assert 'badge.dataset.noI18n = "";' in rendering
    assert 'meta.dataset.noI18n = "";' in rendering
    assert 'title.dataset.noI18n = "";' in rendering
    for key in (
        "暂无记录。",
        "暂无数据。",
        'L("操作", "actions")',
        'L("列表", "list")',
        "当前身份没有可查看的声明式模块页面。",
        "No declarative module pages are visible to this identity.",
        "未发现模块。",
        "No modules discovered.",
    ):
        assert key in js, key
    # The language change handler reloads the module page when it is visible.
    assert 'if (!$("#page-modules").hidden) loadModules().catch(() => {});' in js

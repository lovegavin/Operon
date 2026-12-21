"""Regression contracts for localized Studio actions and execution details.

Frozen build102 exposed raw English backend role/status labels, error codes,
failed-step text, receipt family tabs and result-summary fields.  These checks
pin the user-facing Chinese projections introduced in the working tree so a
future renderer cannot silently fall back to those raw values.
"""

from __future__ import annotations

import re
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[1] / "src" / "web" / "v0" / "studio"
APP = STUDIO / "app.js"


def _js() -> str:
    return APP.read_text(encoding="utf-8")


def test_known_api_failures_have_chinese_messages_and_keep_raw_data_in_technical_details() -> None:
    js = _js()
    assert 'const code = typeof error === "object" ? String(error.code || "") : "";' in js
    for message in (
        '"输入内容不符合要求，请检查后重试。"',
        '"所需算子当前不可用，请检查安装状态后重试。"',
        '"请求内容不完整或格式不正确。"',
        '"当前账户没有执行此操作的权限。"',
        '"暂时无法连接本地服务，请检查应用是否在运行。"',
    ):
        assert message in js
    assert "function b80ErrorBrief(error) {" in js
    assert "return b80FailureText(error);" in js
    assert 'return `${error.code || "error"}: ${error.message || ""}`;' in js
    # Raw backend identifiers stay available under the deliberate disclosure.
    assert 'const code = typeof error === "object" ? String(error.code || "") : "";' in js
    assert '<details class="b80-technical"><summary>${esc(L("技术详情", "Technical details"))}</summary>' in js


def test_failed_step_and_progress_details_are_localized() -> None:
    js = _js()
    assert "function b80StepDetail(text) {" in js
    assert "const missing = raw.match(/^(\\d+)\\s*·\\s*operator (.+) is not installed$/);" in js
    assert "return `第 ${missing[1]} 步 · 所需算子 ${missing[2]} 尚未安装。`;" in js
    assert "步骤详情暂未提供中文说明，请展开技术数据查看。" in js
    assert "function b80ProgressDetail(" in js
    # A failed run must not claim 100% completion alongside its failed status.
    assert "const shownPercent = unsuccessful ? null : percent;" in js
    assert 'L("本次执行未成功", "This execution did not succeed")' in js
    assert '已成功 ${passedCount}/${list.length} 个实际步骤，${failedCount} 个失败' in js


def test_verification_detail_fallback_is_localized() -> None:
    js = _js()
    assert "function b80CheckDetail(text, skipped = false) {" in js
    assert '"未提供本根的资源上限，已跳过此项校验。"' in js
    assert '"未提供环境锁内容，已跳过此项校验。"' in js
    assert '"将在运行时预检（参见模型 §6.4）。"' in js
    assert 'skipped ? "校验条件不足，已跳过此项。" : "此项校验未通过，请展开技术数据查看。"' in js


def test_account_role_and_status_labels_have_no_raw_english_in_chinese_mode() -> None:
    js = _js()
    for expected in ("所有者", "管理员", "普通用户", "正常", "已锁定", "已停用"):
        assert expected in js
    assert "function accountRoleLabel(" in js
    assert "function accountStatusLabel(" in js


def test_receipt_and_result_summary_preserve_identifiers_but_localize_ui_values() -> None:
    js = _js()
    assert "const b80ResultKeyZh = {" in js
    assert "const b80ResultValueZh = {" in js
    assert 'const label = zh ? (b80ResultKeyZh[key] || "结果字段") : key;' in js
    assert 'Object.prototype.hasOwnProperty.call(b80ResultValueZh, raw) ? b80ResultValueZh[raw] : raw' in js
    # Identifiers and arbitrary user data are not generally translated as UI copy.
    assert 'esc(shown)' in js
    assert 'if (/^remote[.-]/.test(String(name))) {' in js
    for label in (
        '"远端：构建胶囊（旧版）"',
        '"远端：部署计划（旧版）"',
        '"远端：卸载算子库（旧版）"',
        '"远端：卸载槽位（旧版）"',
        '"远端：移除胶囊（旧版）"',
        '"远端：旧版安装操作（已停用）"',
    ):
        assert label in js


def test_receipt_family_tabs_are_localized_and_never_insert_raw_family_id() -> None:
    js = _js()
    assert "function b80ReceiptFamilyLabel(" in js
    for expected in ("全部", "认证", "账户", "图", "胶囊", "回执"):
        assert expected in js
    # A mixed Chinese+identifier fallback was the build102 regression.
    assert '`${label}（${family}）`' not in js
    assert '`${base}（${raw}）`' not in js

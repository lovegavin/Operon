"""Static translation inventory and a live round trip through the Studio shell."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import json
import re

import pytest

from test_studio_analysis_live import live_studio, studio_chrome

STUDIO = Path(__file__).resolve().parents[1] / "src" / "web" / "v0" / "studio"
CJK = re.compile(r"[\u3400-\u9fff]")

NAV_ZH = ["总览", "根", "命令", "模块", "算子", "算子库", "资产", "画布", "胶囊", "回执", "计算位置"]
NAV_EN = ["Overview", "Root", "Commands", "Modules", "Operators", "Operator libraries", "Assets", "Canvas", "Capsules", "Receipts", "Compute locations"]
PROFILE_ZH = ["个人资料", "偏好设置", "修改密码", "MCP 令牌", "MCP 服务"]
PROFILE_EN = ["Personal data", "Preferences", "Change password", "MCP tokens", "MCP service"]


# These components assign localized text themselves, including inside
# data-no-i18n sections. Verify every pair in its actual browser context.
COMPONENTS = {
    "libraries": {
        "#library-install-title": ["安装算子库", "Install a library"],
        "#library-browse": ["选择共享算子库包", "Choose shared wheel"],
        "#library-install": ["确认安装", "Confirm installation"],
        "#library-adopt-title": ["从共享胶囊提取算子", "Extract operators from a shared capsule"],
        "#library-adopt-browse": ["选择共享胶囊", "Choose shared capsule"],
        "#library-name-label": ["集合名称", "Collection name"],
        "#library-adopt": ["确认提取", "Confirm extraction"],
    },
    "assets": {
        "#asset-library-label": ["原始算子库与版本", "Original library and version"],
        "#asset-filter-label": ["筛选算子或安装集合", "Find operators or installed collections"],
        "#asset-resolve-library": ["生成资产计划", "Generate plan"],
        "#asset-saved-title": ["共享资产计划", "Shared asset plans"],
        "#asset-saved-refresh": ["刷新", "Refresh"],
        "#asset-plan-run": ["确认部署", "Confirm deployment"],
    },
    "capsules": {
        "#run-personal-capsule": ["从个人工作区打开 .opcapsule", "Open .opcapsule from my workspace"],
    },
    "receipts": {
        "#personal-run-title": ["个人运行回执", "My run receipts"],
        "table[aria-labelledby='personal-run-title'] th": ["运行 / 胶囊", "Run / Capsule"],
    },
    "preferences": {"#menu-workspace": ["工作区", "Workspace"]},
}


class _StaticMarkup(HTMLParser):
    """Collect visible Chinese text and translatable attributes from index.html."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self.texts: set[str] = set()
        self.attrs: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._skip += 1
        values = dict(attrs)
        for name in ("placeholder", "title", "aria-label", "alt"):
            value = values.get(name)
            if value and CJK.search(value):
                self.attrs.add(" ".join(value.split()).strip())

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        text = " ".join(data.split()).strip()
        if text and CJK.search(text):
            self.texts.add(text)


def _sources() -> tuple[str, str]:
    return (
        (STUDIO / "index.html").read_text(encoding="utf-8"),
        (STUDIO / "app.js").read_text(encoding="utf-8"),
    )


def _object_literal(js: str, name: str) -> dict[str, str]:
    match = re.search(r"const\s+" + re.escape(name) + r"\s*=\s*", js)
    assert match, f"{name} declaration missing from app.js"
    value, _ = json.JSONDecoder().raw_decode(js[match.end():])
    assert isinstance(value, dict), f"{name} must remain a JSON-compatible dictionary"
    return value


def _dictionary(js: str, name: str) -> dict[str, str]:
    """Return the literal dictionary plus the later Object.assign overlays."""
    merged = _object_literal(js, name)
    for match in re.finditer(r"Object\.assign\(\s*" + re.escape(name) + r"\s*,\s*", js):
        fragment = js[match.end():]
        try:
            overlay, _ = json.JSONDecoder().raw_decode(fragment)
        except json.JSONDecodeError:
            # These JavaScript object literals can carry a trailing comma,
            # which JSON does not allow. Their shape is otherwise JSON.
            end = fragment.find("\n});")
            assert end >= 0, "unterminated I18N_ZH Object.assign overlay"
            cleaned = re.sub(r",(\s*})", r"\1", fragment[:end].rstrip() + "}")
            overlay = json.loads(cleaned)
        assert isinstance(overlay, dict), "Object.assign overlay must be a dictionary"
        merged.update(overlay)
    return merged


def test_every_static_chinese_label_has_english_translation() -> None:
    html, js = _sources()
    markup = _StaticMarkup()
    markup.feed(html)

    english = _dictionary(js, "I18N_EN")
    components = {zh: en for group in COMPONENTS.values() for zh, en in group.values()}
    assert components.keys() <= markup.texts
    assert "回执类型" in markup.attrs
    # Check the parser against the actual markup, including newly added labels.
    raw = {" ".join(s.split()) for s in re.findall(r">([^<>]*[\u3400-\u9fff][^<>]*)<", html)}
    assert raw == markup.texts
    missing_text = sorted(t for t in markup.texts if not english.get(t) and not components.get(t))
    missing_attrs = sorted(a for a in markup.attrs if not english.get(a))
    assert not missing_text, f"static Chinese text has no English translation: {missing_text}"
    assert not missing_attrs, f"translatable Chinese attribute has no English translation: {missing_attrs}"


def test_nav_and_profile_translations_are_complete() -> None:
    _, js = _sources()
    english = _object_literal(js, "I18N_EN")
    assert [english.get(label) for label in NAV_ZH] == NAV_EN
    # The legacy profile markup is English-first; its Chinese translation
    # comes from I18N_ZH (including the later Object.assign overlays).
    chinese = _dictionary(js, "I18N_ZH")
    assert [chinese.get(label) for label in PROFILE_EN] == PROFILE_ZH
    assert chinese.get("Profile") == "我的"


def test_apply_language_uses_both_directions_and_language_select_does_not_reload() -> None:
    _, js = _sources()
    apply_start = js.index("function applyLanguage()")
    apply_end = js.index("let languageWatcher", apply_start)
    apply_body = js[apply_start:apply_end]
    assert 'language === "zh"' in apply_body
    assert "? (I18N_ZH[key] || source)" in apply_body
    assert ": (I18N_EN[key] || source)" in apply_body
    # The original language has to be remembered so en -> zh restores Chinese,
    # not the English source and not the previously rendered English text.
    assert "node.originalText = node.nodeValue" in apply_body
    assert "node.originalRendered = target" in apply_body

    handler = js[js.index('$("#lang").addEventListener("change"', apply_start):]
    handler = handler[: handler.index("});") + 3]
    assert 'savePreference("language", $("#lang").value)' in handler
    assert "applyLanguage();" in handler
    assert "location.reload(" not in handler


def test_language_defaults_to_chinese_and_english_requires_explicit_choice() -> None:
    _, js = _sources()
    current = js[js.index("function currentLanguage()"): js.index("function L(zh, en)")]
    assert 'return stored === "en" ? "en" : "zh";' in current
    assert 'return currentLanguage() === "zh" ? zh : en;' in js



SHELL = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const components = COMPONENT_PAIRS;
  const visibleText = selector => [...doc.querySelectorAll(selector)]
    .filter(node => node.getClientRects().length).map(node => node.innerText.trim());
  const snapshots = [], pendingRows = [];
  const send = win.fetch.bind(win);
  let pending;
  win.fetch = async (url, options) => {
    const request = url === "/api/execute" && JSON.parse(options.body);
    const gate = pending && request.command === "root.targets" && !q("#page-libraries").hidden && pending;
    if (gate) pending = null;
    const response = await send(url, options);
    if (gate) {
      gate.ok = response.ok && (await response.clone().json()).ok;
      await new Promise(resolve => { gate.release = resolve; });
      const read = response.json.bind(response);
      response.json = async () => {
        try { return await read(); }
        finally { gate.done = true; }
      };
    }
    return response;
  };
  await logout();
  await login("Owner", true);
  for (const lang of ["zh", "en", "zh"]) {
    await workspacePage("preferences");
    const picker = q("#lang");
    check(picker.getClientRects().length, "visible language preference");
    const zh = lang === "zh";
    if (snapshots.length) {
      picker.value = lang;
      picker.dispatchEvent(new win.Event("change", {bubbles:true}));
      await wait("account preference saved", () => q("#preferences-status").textContent ===
        (zh ? "已保存到账户。" : "Saved to your account."));
    }
    check(picker.value === lang && doc.documentElement.lang === (zh ? "zh-CN" : "en") &&
      win.frameElement.contentDocument === doc, "default and no reload");
    check(q("#page-preferences h2").innerText.trim() === (zh ? "个性化" : "Personalization"),
      "active page title follows preference");
    const menu = q("#workspace-navigation");
    if (!menu.open) menu.querySelector("summary").click();
    const nav = visibleText("#nav a");
    menu.querySelector("summary").click();
    q("#profile-menu-toggle").click();
    const personal = visibleText("#profile-menu a, #profile-menu button");
    q("#profile-menu-toggle").click();
    const labels = {};
    for (const [page, group] of Object.entries(components)) {
      // Hold the next real catalog reply to catch stale cached language even on fast hosts.
      const gate = page === "libraries" ? (pending = {}) : null;
      await workspacePage(page);
      if (gate) {
        await wait("library response", () => gate.release);
        const expected = zh ? "暂无工作空间算子库。" : "No workspace libraries installed.";
        const cached = q("#library-rows").innerText.trim();
        gate.release();
        check(gate.ok, "successful library refresh");
        pendingRows.push({lang, cached, expected, stale:!!cached && cached !== expected});
        await wait("library rows", () => gate.done && q("#library-rows").innerText.trim() === expected);
      }
      if (page === "assets") await wait("inventory", () => !q("#asset-authoring").inert);
      if (page === "receipts") await wait("receipt status", () => q("#personal-run-message").textContent ===
        (zh ? "还没有运行回执。" : "No runs yet."));
      for (const [selector, pair] of Object.entries(group)) {
        const label = q(selector).textContent.trim();
        check(label === pair[zh ? 0 : 1], "translation " + selector + " " + label);
        labels[selector] = label;
      }
      if (!zh) {
        const mixed = q("#page-" + page).innerText.split("\n").filter(s => /[\u3400-\u9fff]/.test(s));
        check(!mixed.length, "visible untranslated " + page + " " + mixed.join("|").slice(0,160));
      }
    }
    snapshots.push({lang, nav, personal, labels});
  }
  await observe({snapshots, pendingRows});
""".replace("COMPONENT_PAIRS", json.dumps(COMPONENTS))


@pytest.mark.parametrize("live_studio", [SHELL], indirect=True, ids=["zh-en-zh"])
def test_live_shell_and_component_labels_round_trip(live_studio, record_property):
    result = live_studio[0].get(timeout=60)
    assert "snapshots" in result, result
    zh, en, restored = result["snapshots"]
    assert zh == restored and zh["lang"] == "zh" and en["lang"] == "en"
    assert zh["nav"] == ["计算图", "算子", "算子库", "资产库", "计算胶囊", "运行回执"]
    assert en["nav"] == ["Compute graphs", "Operators", "Operator libraries", "Asset library",
                         "Compute capsules", "Run receipts"]
    assert zh["personal"] == ["服务地址", "工作区", "我的", "个性化", "更新", "管理账户", "退出登录"]
    assert en["personal"] == ["Service URL", "Workspace", "Profile", "Personalization",
                              "Updates", "Manage accounts", "Sign out"]
    assert [row["lang"] for row in result["pendingRows"]] == ["zh", "en", "zh"]
    record_property("library_rows_while_refreshing", json.dumps(result["pendingRows"], ensure_ascii=False))
    record_property("shell_translations", json.dumps(result["snapshots"], ensure_ascii=False))

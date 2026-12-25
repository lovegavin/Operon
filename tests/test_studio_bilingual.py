"""Regression tests for the Studio bilingual shell (build80 round 8).

The shell HTML is Chinese-first.  English is a locale choice, not a second
layout: every static label must have an entry in ``I18N_EN`` and the language
switch must apply the dictionaries in both directions without reloading.
The browser-level round-trip/reload check lives in
``tests/studio_bilingual_runtime.mjs``; this test file covers the static
dictionary and wiring contract without needing a browser.
"""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import json
import re

STUDIO = Path(__file__).resolve().parents[1] / "src" / "web" / "v0" / "studio"
CJK = re.compile(r"[\u3400-\u9fff]")

NAV_ZH = ["总览", "CSV 分组分析", "根", "命令", "模块", "算子", "算子库", "资产", "画布", "胶囊", "回执", "计算位置"]
NAV_EN = ["Overview", "CSV analysis", "Root", "Commands", "Modules", "Operators", "Operator libraries", "Assets", "Canvas", "Capsules", "Receipts", "Compute locations"]
PROFILE_ZH = ["个人资料", "偏好设置", "修改密码", "MCP 令牌", "MCP 服务"]
PROFILE_EN = ["Personal data", "Preferences", "Change password", "MCP tokens", "MCP service"]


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

    english = _object_literal(js, "I18N_EN")
    assert "Object.assign(I18N_EN, assetLabels);" in js
    english.update(_object_literal(js, "assetLabels"))
    placeholders = _object_literal(js, "I18N_PLACEHOLDERS")
    assert len(markup.texts) >= 100  # guard against an empty/broken parser
    missing_text = sorted(t for t in markup.texts if not english.get(t))
    missing_attrs = sorted(a for a in markup.attrs if not english.get(a) and not placeholders.get(a))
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
    assert "localStorage.setItem(LANGUAGE_KEY" in handler
    assert "applyLanguage();" in handler
    assert "location.reload(" not in handler


def test_language_defaults_to_chinese_and_english_requires_explicit_choice() -> None:
    _, js = _sources()
    current = js[js.index("function currentLanguage()"): js.index("function L(zh, en)")]
    assert 'return stored === "en" ? "en" : "zh";' in current
    assert 'return currentLanguage() === "zh" ? zh : en;' in js

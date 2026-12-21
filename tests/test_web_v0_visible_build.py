"""Regression guard for the visible Studio build identity.

The document title alone is too subtle for operators and acceptance videos.  The
topbar version must be filled from the real ``/api/status`` product, not from a
second hard-coded build number in the browser bundle.
"""

from pathlib import Path


def _refresh_status_body() -> str:
    repo = Path(__file__).resolve().parent.parent
    js = (repo / "src" / "web" / "v0" / "studio" / "app.js").read_text(encoding="utf-8")
    start = js.index("async function refreshStatus() {")
    end = js.index("\nfunction b80UpdateUpdatedTime", start)
    return js[start:end]


def test_topbar_brand_renders_build_from_status_product() -> None:
    repo = Path(__file__).resolve().parent.parent
    html = (repo / "src" / "web" / "v0" / "studio" / "index.html").read_text(encoding="utf-8")
    assert '<strong>Operon <span class="muted">0.0.0</span></strong>' in html
    body = _refresh_status_body()
    assert 'document.querySelector(".brand strong .muted")' in body
    brand = body[body.index("const brandVersion"):]
    assert "status.product?.version" in brand
    assert "status.product?.build" in brand
    assert "currentLanguage()" in brand
    assert "brandVersion.textContent" in brand

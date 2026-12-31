"""Studio displays the product version supplied by the running root."""

from pathlib import Path

from operonsi.version import PRODUCT


def _refresh_status_body() -> str:
    repo = Path(__file__).resolve().parent.parent
    js = (repo / "src" / "web" / "v0" / "studio" / "app.js").read_text(encoding="utf-8")
    start = js.index("function paintStatusProduct(status) {")
    end = js.index("\nfunction b80UpdateUpdatedTime", start)
    return js[start:end]


def test_topbar_brand_renders_version_from_status_product() -> None:
    repo = Path(__file__).resolve().parent.parent
    html = (repo / "src" / "web" / "v0" / "studio" / "index.html").read_text(encoding="utf-8")
    assert f'<strong>OperonSI <span class="muted">{PRODUCT}</span></strong>' in html
    body = _refresh_status_body()
    assert 'document.querySelector(".brand strong .muted")' in body
    assert 'await api("/api/status")' in body and "paintStatus(state.statusOutcome)" in body
    assert "paintStatusProduct(status)" in body[body.index("function paintStatus(outcome)"):]
    brand = body[body.index("const brandVersion"):body.index("function paintStatus(outcome)")]
    assert "status.product?.version" in brand
    assert "status.product?.build" not in brand
    assert "badge.title = L(" in brand
    assert "brandVersion.textContent" in brand

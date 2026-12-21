"""Focused Studio canvas geometry contracts for CSS zoom and history view.

The recorder scales the document with CSS zoom. getBoundingClientRect then
reports scaled pixels, while canvas view/node coordinates and canvas.client*
stay in layout pixels. These assertions pin the conversions so fit/zoom/drag
and undo/redo share the same coordinate space.
"""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "src" / "web" / "v0" / "studio" / "app.js").read_text(encoding="utf-8")


def _function(name: str) -> str:
    matches = list(re.finditer(
        r"(?ms)^(?:async )?function " + re.escape(name) + r"\(.*?(?=^(?:async )?function |\Z)",
        APP,
    ))
    assert matches, name
    return matches[-1].group(0)


def test_canvas_geometry_normalises_scaled_rect_to_layout_pixels():
    body = _function("canvasViewportMetrics")
    assert "const rect = canvas.getBoundingClientRect();" in body
    # rect.width/height include CSS zoom; offsetWidth/height do not.
    assert "const scaleX = canvas.offsetWidth ? rect.width / canvas.offsetWidth : 1;" in body
    assert "const scaleY = canvas.offsetHeight ? rect.height / canvas.offsetHeight : 1;" in body
    # Border origins and the fit area must be in unscaled layout pixels too.
    assert "rect.left + (canvas.clientLeft || 0) * scaleX" in body
    assert "rect.top + (canvas.clientTop || 0) * scaleY" in body
    assert "width: canvas.clientWidth || rect.width / (scaleX || 1)" in body
    assert "height: canvas.clientHeight || rect.height / (scaleY || 1)" in body


def test_canvas_fit_and_toolbar_zoom_use_unscaled_canvas_area():
    fit = _function("canvasFitView")
    assert "const metrics = canvasViewportMetrics();" in fit
    assert "getBoundingClientRect" not in fit
    assert "Math.min((metrics.width - padding * 2) / width, (metrics.height - padding * 2) / height, 1)" in fit
    assert "view.x = (metrics.width - width * zoom) / 2 - minX * zoom;" in fit
    assert "view.y = (metrics.height - height * zoom) / 2 - minY * zoom;" in fit

    zoom = _function("canvasZoomAround")
    assert "const metrics = canvasViewportMetrics();" in zoom
    assert "getBoundingClientRect" not in zoom
    # Both the visible-viewport centre and explicit wheel coordinates are
    # converted from client pixels into unscaled canvas coordinates.
    assert "(hasVisibleArea ? (visibleLeft + visibleRight) / 2 - metrics.left : (metrics.width * metrics.scaleX) / 2) / metrics.scaleX" in zoom
    assert "(clientX - metrics.left) / metrics.scaleX" in zoom
    assert "(hasVisibleArea ? (visibleTop + visibleBottom) / 2 - metrics.top : (metrics.height * metrics.scaleY) / 2) / metrics.scaleY" in zoom
    assert "(clientY - metrics.top) / metrics.scaleY" in zoom


def test_canvas_pointer_conversions_and_pan_and_drag_divide_by_css_scale():
    # Drop uses metrics for the local point under the pointer.
    assert "const x = ((event.clientX - metrics.left) / metrics.scaleX - view.x) / view.zoom - 116;" in APP
    assert "const y = ((event.clientY - metrics.top) / metrics.scaleY - view.y) / view.zoom - 64;" in APP
    # Pan remembers the ratio at mousedown and converts pointer deltas, not the
    # raw scaled client deltas.
    assert "sx: event.clientX, sy: event.clientY, x: canvasState.view.x, y: canvasState.view.y,\n      scaleX: metrics ? metrics.scaleX : 1, scaleY: metrics ? metrics.scaleY : 1," in APP
    assert "canvasState.view.x = pan.x + (event.clientX - pan.sx) / (pan.scaleX || 1);" in APP
    assert "canvasState.view.y = pan.y + (event.clientY - pan.sy) / (pan.scaleY || 1);" in APP
    # Node dragging divides both the view zoom and the CSS scale.
    assert "node.x = Math.max(0, drag.ox + (event.clientX - drag.sx) / (canvasState.view.zoom * (drag.scaleX || 1)));" in APP
    assert "node.y = Math.max(0, drag.oy + (event.clientY - drag.sy) / (canvasState.view.zoom * (drag.scaleY || 1)));" in APP


def test_canvas_history_snapshot_round_trips_view_and_restores_it():
    snap = _function("canvasSnapshot")
    assert "view: { x: canvasState.view.x, y: canvasState.view.y, zoom: canvasState.view.zoom }," in snap
    restore = _function("canvasRestore")
    assert "if (parsed.view && Number.isFinite(parsed.view.x) && Number.isFinite(parsed.view.y) && Number.isFinite(parsed.view.zoom)) {" in restore
    assert "canvasState.view = { x: parsed.view.x, y: parsed.view.y, zoom: canvasClampZoom(parsed.view.zoom) };" in restore
    # Existing snapshots without view remain loadable and keep the current view.
    assert restore.index("if (parsed.view") < restore.index("canvasState.view = { x: parsed.view.x") < restore.index("canvasState.selected = null;")


def test_canvas_autolayout_exists_once_and_fits_after_positioning():
    assert len(re.findall(r"(?m)^function canvasAutoLayout\(", APP)) == 1
    layout = _function("canvasAutoLayout")
    assert "自动布局：${layers.size} 层" not in layout  # old shadowed copy is gone
    placed_at = layout.index("row.forEach((node, index) => {")
    fit_call = layout.index("canvasFitView();")
    assert placed_at < fit_call

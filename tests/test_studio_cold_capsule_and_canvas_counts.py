"""Regression contracts for cold capsule loading and cheap graph pools.

The build107 audit found that a direct cold #/capsules visit populated the
capsule table but left the run selector empty until its Refresh button ran.
It also found that listing saved canvas graphs issued graph.show for every
graph, producing one receipt per row.  These source-level contracts pin the
display-only fixes; the live/browser evidence is validated separately.
"""

from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "src" / "web" / "v0" / "studio" / "app.js").read_text(encoding="utf-8")


def _function(name: str) -> str:
    matches = list(re.finditer(
        r"(?ms)^(?:async )?function " + re.escape(name) + r"\(.*?(?=^(?:async )?function |\Z)",
        APP,
    ))
    assert matches, name
    return matches[-1].group(0)


def test_capsules_page_warms_root_targets_before_first_render() -> None:
    body = _function("loadCapsulesPage")
    warm = body.index("await loadRootTargets();")
    load = body.index("await loadCapsules();")
    assert warm < load
    assert body.count("loadRootTargets") == 1


def test_canvas_pool_uses_account_revision_counts_without_opening_each_graph() -> None:
    body = _function("refreshCanvasGraphPool")
    assert 'await runQuery("analysis.list")' in body
    assert body.count("runQuery(") == 1
    assert "graph.show" not in body and "analysis.show" not in body
    assert "validGraphRows(listing.graphs)" in body
    for field in ("node_count", "edge_count", "input_count", "output_count"):
        assert f"Number.isInteger(row.{field})" in _function("validGraphRows")
        assert f"row.{field}" in _function("renderCanvasSavedGraphs")
    assert "state.sessionEpoch" in body and "catch (error)" in body
    assert 'runQuery("analysis.show", {revision})' in _function("loadCanvasSavedGraph")

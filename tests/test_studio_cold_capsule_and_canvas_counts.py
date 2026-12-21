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


def test_canvas_pool_uses_graph_list_counts_and_keeps_fallback() -> None:
    body = _function("refreshCanvasGraphPool")
    assert "Number.isInteger(row.node_count)" in body
    assert "Number.isInteger(row.edge_count)" in body
    assert "if (hasListCounts)" in body
    assert body.index("if (hasListCounts)") < body.index("await runQuery(\"graph.show\"")
    assert "node_count: row.node_count" in body
    assert "edge_count: row.edge_count" in body
    assert "catch (error)" in body  # older peers without counts still fall back to graph.show

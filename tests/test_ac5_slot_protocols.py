"""Reject interpreter selection on every graph save per docs/protocol/graph.md."""

import json

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts


@pytest.mark.parametrize("level", ["graph", "node", "operator"])
@pytest.mark.parametrize("key", ["runtime", "slot", "slot_version", "interpreter", "protocol", "protocol_version"])
def test_runtime_selection_is_rejected_without_saving_a_revision(tmp_path, level, key):
    data = tmp_path / "data"
    account = Accounts(data, tmp_path / "secrets").create("user")["account"]
    workspace = analysis.Workspace(data, account)
    graph = analysis._group_graph("city", "cost")
    node = graph["nodes"][0]
    target = {"graph": graph, "node": node, "operator": node["operator"]}[level]
    target[key] = "1"
    with pytest.raises(analysis.AnalysisError) as caught:
        workspace.save(json.dumps(graph))
    assert caught.value.code == "invalid_graph"
    assert workspace.list() == {"graphs": [], "capsules": []}

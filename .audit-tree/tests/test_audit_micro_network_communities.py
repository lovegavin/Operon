"""Audit-523 regression: weighted community detection on the T71 graph.

The audit reported that the reported partition (sizes [25, 15], Q = 0.4488) was
an unweighted CNM result and that "weights never enter modularity/CNM".  These
tests require the returned partition to maximise the weighted modularity, match
networkx's weighted greedy modularity, and report the weighted Q.
"""
from __future__ import annotations

import numpy as np
import pytest

import networkx as nx

from src.task.step.steps.network_communities import NetworkCommunitiesStep

import audit_micro_common as common

DATA = common.T71
EDGES = DATA / "network_edges.csv"


def _graph_inputs():
    common.require_input(DATA)
    return common.edge_form(common.edge_rows(EDGES))


def _run(form, resolution=1.0):
    params = {
        "output": "communities",
        "edge_dim": "edge",
        "field_dim": "field",
        "node_a_field": "node_a",
        "node_b_field": "node_b",
        "weight_field": "weight",
        "node_dim": "node",
        "statistic_dim": "statistic",
        "resolution": resolution,
    }
    return common.run_step(NetworkCommunitiesStep(), params, [form])


def _networkx_graph():
    graph = nx.Graph()
    for node_a, node_b, value in common.edge_rows(EDGES):
        if not np.isfinite(value) or value <= 0.0:
            continue
        graph.add_edge(node_a, node_b, weight=float(value))
    return graph


def _partition(form):
    names = list(form.labels["node"])
    labels = form.data[:, 0].astype(int)
    groups: dict[int, set[str]] = {}
    for name, label in zip(names, labels):
        groups.setdefault(int(label), set()).add(name)
    return groups, labels


def test_reported_modularity_is_the_weighted_value():
    form, exported = _run(_graph_inputs())
    graph = _networkx_graph()
    groups, labels = _partition(form)
    weighted = nx.algorithms.community.modularity(
        graph, list(groups.values()), weight="weight"
    )
    unweighted_partition = nx.algorithms.community.modularity(
        graph, list(groups.values()), weight=None
    )
    assert form.info["weighted"] is True
    assert form.info["n_weights_used"] == 150
    assert form.info["n_weights_skipped"] == 50
    assert form.info["n_communities"] == len(groups)
    assert float(form.info["modularity"]) == pytest.approx(weighted, abs=1e-9)
    assert float(exported["modularity"]) == pytest.approx(weighted, abs=1e-9)
    assert weighted != pytest.approx(unweighted_partition, abs=1e-6)
    assert set(groups) == set(range(len(groups)))


def test_matches_networkx_weighted_greedy_partition():
    form, _ = _run(_graph_inputs())
    graph = _networkx_graph()
    groups, _ = _partition(form)
    reference = nx.algorithms.community.greedy_modularity_communities(
        graph, weight="weight"
    )
    assert {frozenset(group) for group in reference} == {
        frozenset(group) for group in groups.values()
    }
    scores = [
        nx.algorithms.community.modularity(graph, list(groups.values()), weight="weight"),
        nx.algorithms.community.modularity(graph, reference, weight="weight"),
    ]
    assert scores[0] == pytest.approx(scores[1], rel=1e-9)
    assert float(form.info["modularity"]) > 0.6


def test_resolution_changes_the_partition_and_keeps_weighted_q():
    form, exported = _run(_graph_inputs(), resolution=1.6)
    graph = _networkx_graph()
    groups, _ = _partition(form)
    weighted = nx.algorithms.community.modularity(
        graph, list(groups.values()), weight="weight"
    )
    assert float(form.info["modularity"]) == pytest.approx(weighted, abs=1e-9)
    assert len(groups) >= 4


def test_weightless_run_partitions_all_edges():
    form, exported = _run(_graph_inputs())
    assert form.data.shape == (39, 1)
    assert form.data.max() >= 0
    assert sum(form.info["sizes"]) == 39
    assert exported["n_nodes"] == 39

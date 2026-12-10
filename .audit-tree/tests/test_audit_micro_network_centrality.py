"""Audit-523 regression: weighted centrality on the real T71 co-occurrence graph.

The audit reported "weight_field ignored; 50/200 weights <= 0 coerced to 1.0".
These tests require the edge weights to drive betweenness/closeness (path
metrics) and eigenvector/pagerank (flow metrics), require non-positive weights
to be dropped and counted instead of coerced, and compare every metric with
networkx on the same graph.
"""
from __future__ import annotations

import numpy as np
import pytest

import networkx as nx

from src.task.step.steps.network_centrality import NetworkCentralityStep

import audit_micro_common as common

DATA = common.T71
EDGES = DATA / "network_edges.csv"


def _graph_inputs():
    common.require_input(DATA)
    return common.edge_form(common.edge_rows(EDGES))


def _run(form, weight_field="weight"):
    params = {
        "output": "centrality",
        "edge_dim": "edge",
        "field_dim": "field",
        "node_a_field": "node_a",
        "node_b_field": "node_b",
        "weight_field": weight_field,
        "node_dim": "node",
        "statistic_dim": "statistic",
    }
    return common.run_step(NetworkCentralityStep(), params, [form])


def _networkx_graph(weight=True):
    graph = nx.Graph()
    for node_a, node_b, value in common.edge_rows(EDGES):
        if weight:
            if not np.isfinite(value) or value <= 0.0:
                continue
            graph.add_edge(node_a, node_b, weight=float(value))
        else:
            graph.add_edge(node_a, node_b, weight=1.0)
    return graph


def test_weights_are_used_and_nonpositive_edges_are_counted():
    form, exported = _run(_graph_inputs())
    info = form.info
    assert form.data.shape == (39, 5)
    assert list(form.labels["statistic"]) == [
        "degree",
        "betweenness",
        "closeness",
        "eigenvector",
        "pagerank",
    ]
    assert info["weighted"] is True
    assert info["n_weights_used"] == 150
    assert info["n_weights_skipped"] == 50
    assert info["n_self_loops"] == 0
    assert exported["n_nodes"] == 39


def test_metrics_match_networkx_on_the_real_graph():
    form, _ = _run(_graph_inputs())
    graph = _networkx_graph()
    names = list(form.labels["node"])
    statistics = form.labels["statistic"]
    total = len(graph)
    degree = nx.degree_centrality(graph)
    betweenness = nx.betweenness_centrality(graph, weight="weight", normalized=True)
    closeness = nx.closeness_centrality(
        graph, distance="weight", wf_improved=True
    )
    pagerank = nx.pagerank(graph, weight="weight", alpha=0.85)
    eigenvector = nx.eigenvector_centrality(
        graph, weight="weight", max_iter=500, tol=1e-10
    )
    expected = {
        "degree": degree,
        "betweenness": betweenness,
        "closeness": closeness,
        "pagerank": pagerank,
        "eigenvector": eigenvector,
    }
    for metric, reference in expected.items():
        column = form.data[:, statistics[metric]].astype(np.float64)
        wanted = np.array([reference[name] for name in names])
        if metric == "eigenvector":
            np.testing.assert_allclose(column, wanted, atol=1e-4)
        elif metric == "pagerank":
            np.testing.assert_allclose(column, wanted, atol=1e-4)
        else:
            np.testing.assert_allclose(column, wanted, atol=1e-9)


def test_weightless_run_keeps_every_edge():
    form, exported = _run(_graph_inputs(), weight_field="")
    assert form.info["weighted"] is False
    assert form.info["n_weights_used"] == 200
    assert form.info["n_weights_skipped"] == 0
    assert exported["n_nodes"] == 40
    graph = _networkx_graph(weight=False)
    degree = nx.degree_centrality(graph)
    names = list(form.labels["node"])
    column = form.data[:, form.labels["statistic"]["degree"]].astype(np.float64)
    np.testing.assert_allclose(column, [degree[name] for name in names], atol=1e-9)


def test_zero_weight_edge_is_unreachable_not_a_shortcut():
    """A <=0 weight must not be coerced to 1.0: it removes the edge entirely."""
    edges = [
        ("a", "b", 1.0),
        ("b", "c", 1.0),
        ("a", "c", 0.0),
        ("c", "d", 2.0),
    ]
    form, exported = _run(common.edge_form(edges))
    assert form.info["n_weights_skipped"] == 1
    assert form.info["n_weights_used"] == 3
    assert exported["n_nodes"] == 4
    names = list(form.labels["node"])
    statistics = form.labels["statistic"]
    betweenness = dict(
        zip(names, form.data[:, statistics["betweenness"]].astype(np.float64))
    )
    # a-c is gone, so b now mediates a<->c (and c<->d still hangs off c).
    assert betweenness["b"] > 0.0
    assert betweenness["a"] == pytest.approx(0.0)
    # The 0-weight edge must not appear as a direct path.
    graph = nx.Graph()
    graph.add_edge("a", "b", weight=1.0)
    graph.add_edge("b", "c", weight=1.0)
    graph.add_edge("c", "d", weight=2.0)
    reference = nx.betweenness_centrality(graph, weight="weight", normalized=True)
    for name in names:
        assert betweenness[name] == pytest.approx(reference[name], abs=1e-9)

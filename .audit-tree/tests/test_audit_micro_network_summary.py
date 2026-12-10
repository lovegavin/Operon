"""Audit-523 regression: weighted network summary on the T71 graph.

The audit reported "weights unused; n_edges counts raw rows".  These tests
require the summary rows to be weighted statistics, the graph edge count to be
the real (post-filtering) edge count, and the raw/merged/skipped row counts to
be reported separately.
"""
from __future__ import annotations

import numpy as np
import pytest

import networkx as nx

from src.task.step.steps.network_summary import _ROWS, NetworkSummaryStep

import audit_micro_common as common

DATA = common.T71
EDGES = DATA / "network_edges.csv"


def _graph_inputs():
    common.require_input(DATA)
    return common.edge_form(common.edge_rows(EDGES))


def _run(form):
    params = {
        "output": "summary",
        "edge_dim": "edge",
        "field_dim": "field",
        "node_a_field": "node_a",
        "node_b_field": "node_b",
        "weight_field": "weight",
        "statistic_dim": "statistic",
        "value_dim": "value",
    }
    return common.run_step(NetworkSummaryStep(), params, [form])


def _networkx_graph():
    graph = nx.Graph()
    for node_a, node_b, value in common.edge_rows(EDGES):
        if not np.isfinite(value) or value <= 0.0:
            continue
        graph.add_edge(node_a, node_b, weight=float(value))
    return graph


def _values(form):
    assert form.dims == ["statistic", "value"]
    assert list(form.labels["statistic"]) == _ROWS
    names = list(form.labels["statistic"])
    return {name: float(form.data[index, 0]) for index, name in enumerate(names)}


def test_summary_is_weighted_and_reports_row_accounting():
    form, exported = _run(_graph_inputs())
    graph = _networkx_graph()
    values = _values(form)
    assert len(_ROWS) == 17

    weights = nx.get_edge_attributes(graph, "weight")
    strengths = dict(graph.degree(weight="weight"))
    assert values["n_nodes"] == graph.number_of_nodes() == 39
    assert values["n_edges"] == graph.number_of_edges() == 150
    assert values["n_edges_raw"] == 200
    assert values["n_edges_skipped_nonpositive"] == 50
    assert values["n_edges_self_loops"] == 0
    assert values["n_edges_merged"] == 0
    assert values["n_edges_raw"] == (
        values["n_edges"]
        + values["n_edges_merged"]
        + values["n_edges_self_loops"]
        + values["n_edges_skipped_nonpositive"]
    )
    assert values["strength_mean"] == pytest.approx(
        float(np.mean(list(strengths.values()))), rel=1e-6
    )
    assert values["density"] == pytest.approx(nx.density(graph), rel=1e-6)
    assert values["n_components"] == nx.number_connected_components(graph)
    assert values["largest_component"] == max(
        len(component) for component in nx.connected_components(graph)
    )
    assert values["diameter"] == nx.diameter(graph.subgraph(max(
        nx.connected_components(graph), key=len
    )))
    assert values["average_degree"] == pytest.approx(
        2.0 * graph.number_of_edges() / graph.number_of_nodes(), rel=1e-6
    )
    unweighted_clustering = np.mean(
        list(nx.clustering(graph, weight=None).values())
    )
    weighted_clustering = np.mean(list(nx.clustering(graph, weight="weight").values()))
    assert values["weighted_clustering"] == pytest.approx(weighted_clustering, rel=1e-6)
    assert values["clustering_coefficient"] == pytest.approx(
        unweighted_clustering, rel=1e-6
    )
    assert values["weighted_clustering"] != pytest.approx(
        values["clustering_coefficient"], abs=1e-4
    )
    assert 0.0 < values["weighted_transitivity"] <= 1.0
    assert -1.0 <= values["weighted_assortativity"] <= 1.0
    assert exported["n_edges"] == 150


def test_edge_count_is_not_the_raw_row_count():
    form, _ = _run(_graph_inputs())
    values = _values(form)
    assert values["n_edges"] == 150
    assert values["n_edges"] != 200
    assert values["n_edges_raw"] == 200


def test_weightless_run_counts_all_rows():
    edges = [
        ("a", "b", 1.0),
        ("b", "c", 1.0),
        ("a", "c", 1.0),
        ("a", "b", 1.0),
    ]
    params = {
        "output": "summary",
        "edge_dim": "edge",
        "field_dim": "field",
        "node_a_field": "node_a",
        "node_b_field": "node_b",
        "weight_field": "",
        "statistic_dim": "statistic",
        "value_dim": "value",
    }
    form, _ = common.run_step(NetworkSummaryStep(), params, [common.edge_form(edges)])
    values = _values(form)
    assert values["n_edges_raw"] == 4
    assert values["n_edges"] == 3
    assert values["n_edges_merged"] == 1
    # The duplicate a-b rows merge into one edge of weight 2, so the strengths
    # are a=3, b=3, c=2 and the mean is 8/3.
    assert values["strength_mean"] == pytest.approx(8.0 / 3.0, rel=1e-6)

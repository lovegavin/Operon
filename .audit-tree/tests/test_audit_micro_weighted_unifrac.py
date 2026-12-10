"""Audit-523 regression: weighted UniFrac must be the normalised Lozupone form.

The audit reported ``sum L|p-q|`` without the ``sum L(p+q)`` normalisation:
"max 1.1015, 56/1122 pairs exceed 1, max abs difference to canonical 0.481".
These tests pin ``sum L|p-q| / sum L(p+q)`` against an independent computation
on the real T71 tree, and keep the unnormalised value reachable as a separate,
clearly named result.
"""
from __future__ import annotations

import numpy as np
import pytest

from src.core import StepError
from src.task.step.steps.weighted_unifrac import WeightedUnifracStep

import audit_micro_common as common

DATA = common.T71


def _tree_arrays(path):
    rows = common.read_rows(path)
    parent = {row["node"]: row["parent"] for row in rows}
    length = {row["node"]: float(row["branch_length"]) for row in rows}
    leaves = {row["node"] for row in rows if float(row["is_leaf"]) >= 0.5}
    children: dict[str, list[str]] = {name: [] for name in parent}
    for node, upstream in parent.items():
        if upstream:
            children[upstream].append(node)
    for node in children:
        children[node].sort()
    return parent, length, children, leaves


def _proportions(samples, taxa, data, path):
    """Independent tip-to-node count propagation: walk every tip up to the root."""
    parent, length, _, leaves = _tree_arrays(path)
    taxon_position = {name: index for index, name in enumerate(taxa)}
    by_node = {node: np.zeros(len(samples)) for node in length}
    for leaf in leaves:
        if leaf not in taxon_position:
            continue
        values = data[:, taxon_position[leaf]]
        node = leaf
        while True:
            by_node[node] = by_node[node] + values
            upstream = parent[node]
            if not upstream:
                break
            node = upstream
    totals = data.sum(axis=1)
    return {node: by_node[node] / totals for node in by_node}, length


def _unifrac_reference(proportions, length, samples, cut):
    size = len(samples)
    normalized = np.zeros((size, size))
    raw = np.zeros((size, size))
    for i in range(size):
        for j in range(i + 1, size):
            numerator = 0.0
            denominator = 0.0
            for node in length:
                if node in cut:
                    continue
                p = proportions[node][i]
                q = proportions[node][j]
                numerator += length[node] * abs(p - q)
                denominator += length[node] * (p + q)
            value = numerator / denominator if denominator > 0.0 else 0.0
            normalized[i, j] = normalized[j, i] = value
            raw[i, j] = raw[j, i] = numerator
    return normalized, raw


def test_normalised_matches_lozupone_definition_on_real_tree(tmp_path):
    common.require_input(DATA)
    samples, taxa, data = common.read_matrix(DATA / "otu_table.csv")
    subset = samples[:12]
    table = common.table_form(subset, taxa, data[:12])
    tree = common.tree_form(DATA / "tree_table.csv")

    form, exported = common.run_step(
        WeightedUnifracStep(),
        {"output": "distance", "normalization": "total_branch"},
        [table, tree],
    )
    assert form.dims == ["sample", "sample_b"]
    assert form.data.shape == (12, 12)
    matrix = form.data.astype(np.float64)

    proportions, length = _proportions(subset, taxa, data[:12], DATA / "tree_table.csv")
    expected, raw = _unifrac_reference(proportions, length, subset, set())
    np.testing.assert_allclose(matrix, expected, rtol=1e-5, atol=1e-7)

    np.testing.assert_allclose(np.diag(matrix), 0.0, atol=1e-12)
    np.testing.assert_allclose(matrix, matrix.T, atol=1e-9)
    assert matrix.min() >= 0.0 and matrix.max() <= 1.0
    assert float(exported["max"]) == pytest.approx(matrix.max(), rel=1e-6)
    assert float(exported["max_unnormalized"]) == pytest.approx(raw.max(), rel=1e-5)


def test_full_table_stays_bounded_and_keeps_raw_column(tmp_path):
    common.require_input(DATA)
    samples, taxa, data = common.read_matrix(DATA / "otu_table.csv")
    table = common.table_form(samples, taxa, data)
    tree = common.tree_form(DATA / "tree_table.csv")

    normalised, exported = common.run_step(
        WeightedUnifracStep(), {"output": "distance"}, [table, tree]
    )
    values = normalised.data.astype(np.float64)
    upper = values[np.triu_indices_from(values, k=1)]
    assert upper.max() <= 1.0 + 1e-6
    assert int(np.count_nonzero(upper > 1.0)) == 0
    assert float(exported["max_unnormalized"]) > 1.0
    assert normalised.info["normalization"] == "total_branch"
    assert normalised.info["normalized"] is True

    raw_form, raw_exported = common.run_step(
        WeightedUnifracStep(), {"output": "distance", "normalization": "none"}, [table, tree]
    )
    raw = raw_form.data.astype(np.float64)
    assert float(raw_exported["max"]) > 1.0
    # The audit counted the symmetric matrix: 56 of 1122 ordered pairs (28 pairs).
    assert int(np.count_nonzero(raw > 1.0)) == 56
    assert int(np.count_nonzero(raw[np.triu_indices_from(raw, k=1)] > 1.0)) == 28
    # The unnormalised matrix is not rescaled by the operator.
    assert float(raw_exported["max"]) == pytest.approx(
        float(normalised.info["max_unnormalized"]), rel=1e-5
    )
    assert raw_exported["normalization"] == "none"
    assert raw_form.info["normalized"] is False


def test_newick_case_matches_closed_form(tmp_path):
    counts = [[1, 0, 2, 0], [0, 3, 0, 1]]
    taxa = ["A", "B", "C", "D"]
    newick = "(((A:0.1,B:0.2):0.3,C:0.4):0.5,D:0.6);"
    table = common.table_form(["s1", "s2"], taxa, counts)
    tree = common.newick_tree_form(newick, tmp_path)
    form, exported = common.run_step(
        WeightedUnifracStep(), {"output": "distance"}, [table, tree]
    )
    value = float(form.data[0, 1])
    assert value == pytest.approx(0.85 / 1.8, rel=1e-6)
    assert float(exported["max_unnormalized"]) == pytest.approx(0.85, rel=1e-6)


def test_raw_output_is_optional_and_separately_named(tmp_path):
    counts = [[1, 0, 2, 0], [0, 3, 0, 1]]
    table = common.table_form(["s1", "s2"], ["A", "B", "C", "D"], counts)
    tree = common.newick_tree_form("(((A:0.1,B:0.2):0.3,C:0.4):0.5,D:0.6);", tmp_path)
    ctx = common.Ctx(
        {"output": "distance", "raw_output": "distance_raw", "normalization": "total_branch"}
    )
    WeightedUnifracStep().run(ctx, [table, tree])
    assert float(ctx["distance"].data[0, 1]) == pytest.approx(0.85 / 1.8, rel=1e-6)
    assert float(ctx["distance_raw"].data[0, 1]) == pytest.approx(0.85, rel=1e-6)


def test_invalid_normalization_rejected():
    table = common.table_form(["s1", "s2"], ["A", "B"], [[1, 1], [1, 1]])
    tree = common.table_form(["n1"], ["field"], [[1.0]])
    with pytest.raises(StepError, match="normalization must be"):
        common.run_step(
            WeightedUnifracStep(), {"output": "distance", "normalization": "foo"}, [table, tree]
        )

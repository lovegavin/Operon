"""Regression checks for Dunn's post-hoc test on unequal group sizes.

FIX-004: `dunn_test` built `np.asarray([col[:, i] for col in columns])`, which
requires every group to contribute the same number of samples.  Dunn's test is
defined for unequal groups, so any long-form table with unbalanced groups raised
``setting an array element with a sequence`` before producing a single row.
"""
from __future__ import annotations

import numpy as np
import pytest
from scipy import stats

from src.core import Form
from src.task.step.steps.dunn_test import DunnTestStep


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


def _forms(values, group_sizes):
    """Long-form input: one value column plus a group column keyed by sample."""
    values = np.asarray(values, dtype=float)
    codes = np.concatenate([np.full(size, g) for g, size in enumerate(group_sizes)])
    data = Form(
        data=values.reshape(-1, 1),
        dims=["sample", "feature"],
        labels={
            "sample": {f"s{i}": i for i in range(values.size)},
            "feature": {"value": 0},
        },
        info={"missing_code": np.nan},
    )
    meta = Form(
        data=codes.reshape(-1, 1),
        dims=["sample", "group"],
        labels={
            "sample": {f"s{i}": i for i in range(values.size)},
            "group": {"g": 0},
        },
        info={"missing_code": np.nan},
    )
    return data, meta


def _reference(values, group_sizes, method="holm"):
    groups = []
    start = 0
    for size in group_sizes:
        groups.append(np.asarray(values[start:start + size], dtype=float))
        start += size
    all_values = np.concatenate(groups)
    n = all_values.size
    ranks = stats.rankdata(all_values, method="average")
    counts = np.bincount(ranks.astype(int))
    tie_sum = float(np.sum(counts ** 3 - counts))
    offset = n * (n + 1) / 12.0 - tie_sum / (12.0 * (n - 1))
    starts = np.cumsum([0] + [len(v) for v in groups[:-1]])
    mean_ranks = [float(ranks[s:s + len(v)].mean()) for s, v in zip(starts, groups)]
    rows = []
    for a in range(len(groups)):
        for b in range(a + 1, len(groups)):
            denom = np.sqrt(offset * (1 / len(groups[a]) + 1 / len(groups[b])))
            z = (mean_ranks[a] - mean_ranks[b]) / denom
            rows.append((z, 2.0 * float(stats.norm.sf(abs(z))), mean_ranks[a], mean_ranks[b]))
    pvals = np.asarray([r[1] for r in rows])
    order = np.argsort(pvals)
    adjusted = np.empty_like(pvals)
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, pvals[index] * (len(pvals) - rank)))
        adjusted[index] = running
    return rows, adjusted


def _run(values, group_sizes, method="holm"):
    data, meta = _forms(values, group_sizes)
    step = DunnTestStep()
    ctx = Ctx(
        {
            "output": "dunn",
            "group_label": "g",
            "sample_dim": "sample",
            "feature_dim": "feature",
            "group_dim": "sample",
            "method": method,
        }
    )
    step.run(ctx, [data, meta])
    return ctx["dunn"]


@pytest.mark.parametrize("group_sizes", [[5, 4, 3], [9, 2, 2, 2], [6, 6, 6]])
def test_dunn_test_accepts_unequal_groups(group_sizes):
    rng = np.random.default_rng(20261201)
    values = np.concatenate(
        [
            rng.normal(loc=offset, scale=1.0, size=size)
            for offset, size in zip((0.0, 0.9, 1.7, 2.4), group_sizes)
        ]
    )
    block = _run(values, group_sizes)
    reference, adjusted = _reference(values, group_sizes)
    expected_rows = len(group_sizes) * (len(group_sizes) - 1) // 2
    assert block.data.shape[0] == len(reference) == expected_rows
    # the exported block is float32, so compare at single-precision resolution
    np.testing.assert_allclose(block.data[:, 0], [r[0] for r in reference], rtol=0, atol=1e-6)
    np.testing.assert_allclose(block.data[:, 1], [r[1] for r in reference], rtol=0, atol=1e-7)
    np.testing.assert_allclose(block.data[:, 2], adjusted, rtol=0, atol=1e-7)
    np.testing.assert_allclose(block.data[:, 3], [r[2] for r in reference], rtol=0, atol=1e-6)
    np.testing.assert_allclose(block.data[:, 4], [r[3] for r in reference], rtol=0, atol=1e-6)


def test_dunn_test_reports_unequal_group_sizes():
    values = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 8.0, 9.0, 10.0, 20.0, 21.0], dtype=float)
    sizes = [5, 3, 2]
    block = _run(values, sizes)
    assert block.data.shape[0] == 3
    np.testing.assert_allclose(block.data[:, 5], [5, 5, 3])
    np.testing.assert_allclose(block.data[:, 6], [3, 2, 2])


def test_dunn_test_p_values_are_two_sided():
    values = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 30.0, 31.0], dtype=float)
    block = _run(values, [4, 4, 2])
    z = block.data[:, 0]
    p = block.data[:, 1]
    np.testing.assert_allclose(p, np.minimum(1.0, 2.0 * stats.norm.sf(np.abs(z))), rtol=0, atol=1e-7)

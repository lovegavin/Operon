"""FIX-031: metaphlan_profile_merge ignored its documented ``duplicate`` policy.

The step declared ``duplicate`` (sum/mean/first, default ``sum``) but never read
it: shared taxa were written through ("last wins") and the sample columns of the
first profile were prefixed with ``A:`` while the second profile's were not, so
identical sample names could never be aligned.  The policy only has meaning when
both profiles describe the same sample columns.
"""
from __future__ import annotations

import numpy as np
import pytest

from src.core import Form
from src.core.errors import StepError
from src.task.step.steps.metaphlan_profile_merge import MetaphlanProfileMergeStep


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


def _profile(taxa, samples, values):
    return Form(
        data=np.asarray(values, dtype=float),
        dims=["taxon", "sample"],
        labels={
            "taxon": {name: i for i, name in enumerate(taxa)},
            "sample": {name: i for i, name in enumerate(samples)},
        },
        info={},
    )


def _merge(left, right, mode):
    ctx = Ctx({"output": "out", "duplicate": mode})
    MetaphlanProfileMergeStep().run(ctx, [left, right])
    return ctx["out"]


def _rows(out):
    values = np.asarray(out.data, dtype=float)
    return {name: values[i] for name, i in sorted(out.labels["taxon"].items(), key=lambda kv: kv[1])}


A = _profile(["s__A", "s__B"], ["s1"], [[4.0], [2.0]])
B = _profile(["s__B", "s__C"], ["s1"], [[6.0], [3.0]])

SAME_A = _profile(["s__A", "s__B"], ["s1"], [[1.0], [2.0]])
SAME_B = _profile(["s__A", "s__B"], ["s1"], [[3.0], [4.0]])


def test_union_of_taxa_and_shared_column_is_aligned():
    out = _merge(A, B, "sum")
    assert list(out.labels["taxon"].keys()) == ["s__A", "s__B", "s__C"]
    assert list(out.labels["sample"].keys()) == ["s1"]
    assert out.info["n_columns"] == 1
    assert out.info["n_shared_columns"] == 1
    assert out.info["n_merged_taxa"] == 3


def test_sum_adds_contributions_in_a_shared_sample_column():
    rows = _rows(_merge(SAME_A, SAME_B, "sum"))
    assert rows["s__A"][0] == pytest.approx(4.0)  # 1 + 3
    assert rows["s__B"][0] == pytest.approx(6.0)  # 2 + 4


def test_mean_averages_only_the_contributions_in_that_cell():
    rows = _rows(_merge(SAME_A, SAME_B, "mean"))
    assert rows["s__A"][0] == pytest.approx(2.0)
    assert rows["s__B"][0] == pytest.approx(3.0)


def test_first_keeps_the_left_profile_value():
    rows = _rows(_merge(SAME_A, SAME_B, "first"))
    assert rows["s__A"][0] == pytest.approx(1.0)
    assert rows["s__B"][0] == pytest.approx(2.0)


def test_disjoint_sample_columns_are_concatenated():
    left = _profile(["s__A"], ["s1"], [[1.0]])
    right = _profile(["s__A", "s__B"], ["s2"], [[5.0], [7.0]])
    for mode in ("sum", "mean", "first"):
        out = _merge(left, right, mode)
        assert list(out.labels["sample"].keys()) == ["s1", "s2"]
        rows = _rows(out)
        assert rows["s__A"][0] == pytest.approx(1.0)
        assert rows["s__A"][1] == pytest.approx(5.0)
        assert rows["s__B"][0] == pytest.approx(0.0)
        assert rows["s__B"][1] == pytest.approx(7.0)


def test_unknown_policy_is_rejected():
    with pytest.raises(StepError):
        _merge(A, B, "median")

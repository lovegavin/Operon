"""Numerical boundary regressions for the independent operators in docs/protocol/operator.md."""

import json
import math
from pathlib import Path
import runpy
from statistics import NormalDist
from struct import pack, unpack
import sys

import pytest


OPERATORS = Path(__file__).resolve().parents[1] / "library" / "official"
A = 2**53
B = A + 1


def _run(name, values, *, transpose=False, **params):
    data = [[value] for value in values]
    dims = ["sample", "feature"]
    labels = {"sample": {str(i): i for i in range(len(values))}, "feature": {"x": 0}}
    if transpose:
        dims.reverse()
        data = [list(values)]
    form = {"dims": dims, "data": data, "labels": labels, "info": {"missing_code": None}, "axis_info": {}}
    execute = runpy.run_path(str(OPERATORS / (name + ".py")))["run"]
    result = execute({"form": form}, params)
    return json.loads(json.dumps(result, allow_nan=False))


@pytest.mark.parametrize("name,key", [("describe", "global"), ("log_transform", "before")])
@pytest.mark.parametrize("sign", [1, -1])
def test_adjacent_integers_retain_extrema_and_population_spread(name, key, sign):
    values = [sign * float(A), sign * B]
    stats = _run(name, [*values, None])["summary"][key]
    assert stats["min"] == min(values) and stats["max"] == max(values)
    assert stats["std"] == 0.5


@pytest.mark.parametrize("name,key", [("describe", "global"), ("log_transform", "before")])
def test_mixed_integer_cancellation_and_unrepresentable_whole_statistics(name, key):
    stats = _run(name, [-float(A), B])["summary"][key]
    assert stats["mean"] == 0.5
    mean = _run(name, [float(A), float(A + 2)])["summary"][key]["mean"]
    deviation = _run(name, [-B, B])["summary"][key]["std"]
    assert type(mean) is type(deviation) is int and mean == deviation == B


@pytest.mark.parametrize("values,expected", [
    ([-float(A), B], [-4503599627370496.0, 0.5, 4503599627370497.0]),
    ([float(A), float(A + 4)], [A + 1, A + 2, A + 3]),
    ([B, B, B, B, B], [B, B, B]),
    ([B], [B, B, B]),
    ([sys.float_info.max, sys.float_info.max], [sys.float_info.max] * 3),
])
def test_log_inclusive_quartiles_round_only_the_interpolated_value(values, expected):
    before = _run("log_transform", values)["summary"]["before"]
    assert [before[k] for k in ("q25", "q50", "q75")] == expected


@pytest.mark.parametrize("pseudocount", [B, A + 2, float(A + 2), A + 4, float(A + 4)])
def test_log_domain_is_decided_before_conversion_to_float(pseudocount):
    offset = int(pseudocount)
    values = [-offset - 1, -offset, -offset + 1, -offset + 2, None]
    output = _run("log_transform", values, pseudocount=pseudocount)
    assert output["form"]["data"] == [[None], [None], [0.0], [1.0], [None]]
    assert output["summary"]["n_valid"] == 2 and output["summary"]["n_missing"] == 3
    assert output["summary"]["pseudocount"] == pseudocount
    assert output["summary"]["formula"] == f"log_2(x + {offset})"


def test_log_of_positive_sum_above_binary64_range_and_near_one():
    maximum = sys.float_info.max
    assert _run("log_transform", [maximum], pseudocount=maximum)["form"]["data"] == [[1025.0]]
    small = 2**-80
    near = _run("log_transform", [1.0], pseudocount=small, base="e")
    assert near["form"]["data"] == [[small]]


@pytest.mark.parametrize("transpose", [False, True])
@pytest.mark.parametrize("method,expected", [
    ("average", [3.5, 1, 2, 3.5]), ("dense", [3, 1, 2, 3]), ("min", [3, 1, 2, 3]),
    ("max", [4, 1, 2, 4]), ("ordinal", [3, 1, 2, 4]),
])
def test_ranking_distinguishes_true_ties_from_imputed_fraction(transpose, method, expected):
    output = _run("rank_transform", [B, float(A), None, B], transpose=transpose, method=method)
    assert output["form"]["data"] == ([expected] if transpose else [[x] for x in expected])


def test_rank_normal_scores_for_adjacent_values_with_a_missing_midpoint():
    data = _run("rank_transform", [float(A), B, None], normal_score=True)["form"]["data"]
    expected = [NormalDist().inv_cdf(q) for q in (1/6, 5/6, 0.5)]
    assert data == [[unpack("!f", pack("!f", value))[0]] for value in expected]


@pytest.mark.parametrize("transpose", [False, True])
def test_winsorization_cancellation_in_mean_and_percentile(transpose):
    values = [-float(A), B]
    clipped = _run("winsorize", values, transpose=transpose, lower=50, upper=100)
    filled = _run("winsorize", [*values, None], transpose=transpose, lower=0, upper=100)
    assert clipped["form"]["data"][0][0] == 0.5
    assert filled["form"]["data"][-1][-1] == 0.5


@pytest.mark.parametrize("sign", [1, -1])
def test_winsorization_keeps_the_correct_side_of_a_binary32_midpoint(sign):
    midpoint = A + 2**29
    data = _run("winsorize", [sign * (midpoint + delta) for delta in (-1, 0, 1)], lower=0, upper=100)
    assert data["form"]["data"] == [[sign * A], [sign * A], [sign * (A + 2**30)]]


def test_winsorized_non_finite_output_is_rejected():
    with pytest.raises(ValueError, match="float32"):
        _run("winsorize", [int(sys.float_info.max) - 1, int(sys.float_info.max)], lower=0, upper=100)


@pytest.mark.parametrize("sign", [1, -1])
def test_winsorization_rounds_subnormals_at_the_binary32_boundary(sign):
    output = _run("winsorize", [sign * 2**-149, 0.0, None], lower=0, upper=100)
    midpoint = output["form"]["data"][-1][-1]
    assert midpoint == 0 and math.copysign(1, midpoint) == sign


def test_rank_ordinary_decimal_mean_ties_are_unchanged():
    data = _run("rank_transform", [1.0, 1.1, 1.2, None])["form"]["data"]
    assert data == [[1.0], [2.5], [4.0], [2.5]]


@pytest.mark.parametrize("first,second", [(A, A + 2), (A - 2, A - 1), (2**52, 2**52 + 1)])
def test_mean_rank_is_distinct_between_exactly_representable_floats(first, second):
    values = [float(first), float(second), None]
    assert _run("rank_transform", values)["form"]["data"] == [[1.0], [3.0], [2.0]]


def test_log_near_one_with_a_small_measurement_and_nonunit_pseudocount():
    # Their floating-point sum is exactly 1 even though the exact sum is 1 + 2**-54.
    result = _run("log_transform", [0.5 + 2**-53], pseudocount=0.5 - 2**-54, base="e")
    assert result["form"]["data"] == [[2**-54]]


@pytest.mark.parametrize("name,key", [("describe", "global"), ("log_transform", "before")])
def test_exact_integer_aggregate_with_fractional_observations(name, key):
    values = [float(4 * B - 4), 0.25, 1.75, 2.0]
    assert _run(name, values)["summary"][key]["mean"] == B

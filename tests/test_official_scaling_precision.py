"""Numerical regression cases for standalone operators (docs/protocol/operator.md)."""

from copy import deepcopy
from decimal import Decimal, localcontext
from fractions import Fraction
import json
from pathlib import Path
import runpy
import sys

import pytest


SOURCES = Path(__file__).resolve().parents[1] / "library" / "official"


def _run(name, rows, dims=("sample", "feature"), **params):
    labels = {d: {str(i): i for i in range(size)} for d, size in zip(dims, (len(rows), len(rows[0])))}
    form = dict(dims=list(dims), labels=labels, data=rows, axis_info={}, info={"missing_code": None})
    original = deepcopy(form)
    module = runpy.run_path(str(SOURCES / (name + ".py")))
    output = module["run"]({"form": form}, params)
    assert original == form
    assert output.keys() == module["OUTPUTS"].keys()
    return json.loads(json.dumps(output, allow_nan=False))


@pytest.mark.parametrize("name", ["zscore", "robust_scale"])
@pytest.mark.parametrize("dims,sample,feature", [
    (("row", "measurement"), "row", "measurement"),
    (("sample", "feature"), "feature", "sample"),
    (("measurement", "row"), "row", "measurement"),
])
def test_named_default_axis_and_explicit_override(name, dims, sample, feature):
    rows = [[1, 3, 9], [12, 16, 20]]
    options = dict(sample_dim=sample, feature_dim=feature)
    default, other = (feature, sample) if name == "zscore" else (sample, feature)
    result = _run(name, rows, dims, **options)
    assert result == _run(name, rows, dims, dim=default, **options)
    sizes = dict(zip(dims, (2, 3)))
    assert result["summary"] == dict(n_samples=sizes[sample], n_features=sizes[feature], dim=default)
    override = _run(name, rows, dims, dim=other, **options)
    assert override["summary"] == dict(result["summary"], dim=other)
    assert override["form"]["data"] != result["form"]["data"]
    column = result if dims[0] == default else override
    magnitude = 0.7071067690849304 if name == "zscore" else 1.0
    assert column["form"]["data"] == [[-magnitude] * 3, [magnitude] * 3]


@pytest.mark.parametrize("dim", ["sample", "feature"])
@pytest.mark.parametrize("values,limit,count", [
    ([0, 0, 1, 0.9999999999999999], 1, 1),
    ([0, 0, -(2**53), -(2**53 + 1)], 1, 1),
    ([0, 0, 1, 1], 1, 0),
    ([0, 0, 1, 1], 1 - 2**-53, 4),
    ([0, 0, 1, 1], sys.float_info.max, 0),
    ([0, 0, 1, 1], 2.0**-1074, 4),
    ([1, 1, 1, 1], 2.0**-1074, 0),
])
def test_count_strict_crossings_before_rounding(dim, values, limit, count):
    data = [values + [None]] if dim == "feature" else [[x] for x in (*values, None)]
    result = _run("scale_features", data, dim=dim, max_value=limit)
    centered = [Fraction(x) - sum(map(Fraction, values)) / len(values) for x in values]
    variance = sum(x * x for x in centered) / len(centered)
    assert sum(x * x > Fraction(limit)**2 * variance for x in centered) == count
    assert result["summary"]["n_values_clipped"] == count
    assert result["summary"]["n_missing_in"] == 1
    output = result["form"]["data"]
    scores = output[0] if dim == "feature" else [row[0] for row in output]
    assert scores[-1] is None
    expected = 0.0 if limit == 2.0**-1074 or not variance else 1.0
    assert [abs(x) for x in scores[:-1]] == [expected] * 4


@pytest.mark.parametrize("name,k,n,side", [
    ("scale_features", 189301581, 500844872, 1),
    ("scale_features", 40034351, 105920915, -1),
    ("zscore", 69066297, 154436924, 1),
    ("zscore", 89821679, 200847337, -1),
])
def test_standardization_rounds_directly_on_both_sides(name, k, n, side):
    # Symmetry gives mean zero. Compare exact squared scores at both midpoints.
    variance = Fraction(2 * (n*n + k*k), 3 if name == "zscore" else 4)
    target = Fraction(k*k) / variance
    middle = 0.5 + 2**-24
    midpoint = middle - side * 2**-25
    assert (target - Fraction(midpoint)**2) * side > 0
    assert float(target)**0.5 == midpoint
    result = _run(name, [[-n, -k, None, k, n]], dim="feature")
    null = None if name == "scale_features" else 0.0
    assert result["form"]["data"][0][1:4] == [-middle, null, middle]


@pytest.mark.parametrize("name", ["scale_features", "zscore"])
def test_tiny_scores_keep_subnormal_units(name):
    tiny = 2.0**-149
    rows = [[-1, -tiny, tiny, 1], [-1, -tiny / 4, tiny / 4, 1]]
    data = _run(name, rows, dim="feature")["form"]["data"]
    assert data[0][1:3] == [-tiny, tiny]
    assert data[1][1:3] == [0.0, 0.0]


@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("x,span,expected", [
    (17179870207, 34359738366, 0.5 + 2**-24),
    (2**59 + 3 * 2**35 - 1, 2**60, 0.5 + 2**-24),
    (0.5 + 2**-25, 1, 0.5),
    (0.5 + 3 * 2**-25, 1, 0.5 + 2**-23),
    (2.0**-150, 1, 0.0),
    (3 * 2.0**-150, 1, 2.0**-148),
])
def test_robust_scaling_signed_midpoints(sign, x, span, expected):
    row = [0] * 5 + [x * sign] + [span * sign] * 3
    data = _run("robust_scale", [row], dim="feature")["form"]["data"][0]
    assert data[5] == sign * expected


@pytest.mark.parametrize("x,expected", [
    (2**53 + 2**29 + 1, 2**53 + 2**30),
    (2**53 + 3 * 2**29 - 1, 2**53 + 2**30),
    (2**128 - 2**103 - 1, 2**128 - 2**104),
])
def test_robust_scaling_large_integers(x, expected):
    result = _run("robust_scale", [[0, 0, 0, 1, x]], dim="feature")
    assert result["form"]["data"][0][-1] == expected


@pytest.mark.parametrize("name,row", [
    ("robust_scale", [0, 0, 0, 1, 2**128 - 2**103]),
    ("robust_scale", [0, 0, 0, 1, 2**128]),
    ("robust_scale", [-sys.float_info.max] * 2 + [sys.float_info.max] * 2),
    ("zscore", [-sys.float_info.max, sys.float_info.max]),
])
def test_invalid_extreme_scaling_stays_rejected(name, row):
    with pytest.raises(ValueError, match="finite"):
        _run(name, [row], dim="feature")


@pytest.mark.parametrize("z,side", [(-1.192092895507814e-07, 1), (-3.5762786865234756e-07, -1)])
def test_softmax_distinguishes_binary32_midpoint_sides(z, side):
    middle = 0.5 + 2**-24
    midpoint = middle - side * 2**-25
    with localcontext() as context:
        context.prec = 100
        exact = 1 / (1 + Decimal(z).exp())
        assert float(exact) == midpoint and (exact - Decimal(midpoint)) * side > 0
    rows = [[0, z, -sys.float_info.max], [None, z, -1000.0]]
    result = _run("softmax", rows)
    for row in result["form"]["data"]:
        assert row[0] == middle and row[2] == 0.0

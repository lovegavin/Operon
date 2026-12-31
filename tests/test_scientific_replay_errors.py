"""Check the supplemental replay measurements for docs/protocol/operator.md."""

from copy import deepcopy
from fractions import Fraction
import json
import math

import pytest

from test_packaged_scientific_replay import CLASSIFICATION, SEED, _compare


def example(expected, *, observed=None, deviation=0, tolerance=0.01, exact=False, library=("example", "1"),
            operator="read"):
    meta = dict(library_id=library[0], library_version=library[1], operator_id=operator,
                inputs={"csv": "text"}, parameters={})
    case = dict(input=dict(source="fixture", csv="x\n1\n"), parameters={},
                reference=dict(implementation="independent example", version="1"), expected=expected,
                observed=deepcopy(expected) if observed is None else observed, metric="exact" if exact else "max_abs",
                tolerance=0 if exact else tolerance, deviation=deviation, conclusion="pass",
                scope="measurement diagnostics", limitations="fixture only")
    return meta, case


def test_per_value_errors_preserve_positions_and_leave_the_original_case_unchanged():
    meta, saved = example([[-2., 0.], [1e-20]], observed=[[-1.99609375, 0.001], [2e-20]], deviation=1/256)
    live = deepcopy(saved)
    before = deepcopy(saved)
    report = _compare(meta, saved, live)
    assert saved == live == before == report["measurement"]
    details = report["numerical_errors"]
    assert details == dict(max_abs=1/256, max_relative_nonzero_reference=1, zero_references=1, values=[
        dict(path=[0, 0], absolute=1/256, relative=1/512, count_or_df=False),
        dict(path=[0, 1], absolute=.001, relative=None, count_or_df=False),
        dict(path=[1, 0], absolute=1e-20, relative=1, count_or_df=False)])
    assert json.loads(json.dumps(report, allow_nan=False)) == report


def test_exact_comparisons_retain_non_numeric_identity_and_missingness():
    meta, saved = example({"data": [[None, 0, .25]], "id": ["001", "1"], "flag": True}, exact=True)
    details = _compare(meta, saved, saved)["numerical_errors"]
    assert details["values"] == [dict(path=["data", 0, 1], absolute=0, relative=None, count_or_df=False),
                                 dict(path=["data", 0, 2], absolute=0, relative=0, count_or_df=False)]
    assert details["max_relative_nonzero_reference"] == details["max_abs"] == 0
    for key, value in (("id", ["1", "001"]), ("data", [[0, None, .25]]), ("flag", 1)):
        changed = dict(saved["expected"], **{key: value})
        with pytest.raises(ValueError):
            _compare(meta, saved, dict(saved, observed=changed))


@pytest.mark.parametrize("value", [0., -0., {"sample": "001", "flag": False}])
def test_no_nonzero_reference_is_not_zero_relative_error(value):
    meta, saved = example(value, exact=isinstance(value, dict))
    details = _compare(meta, saved, saved)["numerical_errors"]
    assert details["max_relative_nonzero_reference"] is None
    if isinstance(value, dict):
        assert details["max_abs"] is None and details["values"] == [] and not details["zero_references"]
    else:
        assert details["max_abs"] == 0 and details["zero_references"] == 1
        assert details["values"] == [dict(path=[], absolute=0, relative=None, count_or_df=False)]


def test_tiny_denominator_keeps_finite_json_and_the_absolute_criterion():
    tiny = math.ulp(0.)
    meta, saved = example(tiny, observed=.001, deviation=.001)
    result = _compare(meta, saved, saved)
    loss = json.loads(json.dumps(result, allow_nan=False))["numerical_errors"]
    assert loss["values"][0]["relative"] == loss["max_relative_nonzero_reference"]
    assert Fraction(loss["max_relative_nonzero_reference"]) == (Fraction(.001) - Fraction(tiny)) / Fraction(tiny)
    assert loss["max_abs"] == .001


@pytest.mark.parametrize("field", ["expected", "observed", "both"])
def test_count_drift_rejected_under_absolute_tolerance(field):
    meta, saved = example([[1., 9., 4., 2., 9., 3.]], library=SEED, operator="operonsi-seed.describe")
    live = deepcopy(saved)
    if field in ("expected", "both"):
        live["expected"][0][4] += 1/256
    if field in ("observed", "both"):
        live["observed"][0][4] += 1/256
    live["deviation"] = 0 if field == "both" else 1/256
    with pytest.raises(AssertionError, match="count or degrees of freedom"):
        _compare(meta, saved, live)
    # A measurement with an integer value still uses the actual absolute criterion.
    live = deepcopy(saved)
    live["observed"][0][0] += 1/256
    live["deviation"] = 1/256
    cells = _compare(meta, saved, live)["numerical_errors"]["values"]
    assert [v["count_or_df"] for v in cells] == [False] * 4 + [True] * 2


def test_flattened_counts_follow_missing_positions_and_log_names():
    meta, saved = example([[1., 8, .25, .125, 3], [2, .5]], library=CLASSIFICATION, operator="classification.example")
    saved["input"]["layout"] = dict(rows=2, features=["threshold", "auc", "n"], null_positions=[[0, 1]],
                                    numeric_summary=["n_pos", "prevalence"])
    cells = _compare(meta, saved, saved)["numerical_errors"]["values"]
    assert [x["path"] for x in cells if x["count_or_df"]] == [[0, 1], [0, 4], [1, 0]]
    for i, j in [(0, 1), (0, 4), (1, 0)]:
        live = deepcopy(saved)
        live["observed"][i][j] += 1/256
        live["deviation"] = 1/256
        with pytest.raises(AssertionError, match="count or degrees of freedom"):
            _compare(meta, saved, live)

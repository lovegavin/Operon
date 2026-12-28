"""Isolated source measurements. See docs/protocol/operator.md for the scope of release evidence."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import warnings

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _indexed, _matrix, _snapshot
from test_source_regression_diagnostics import isolated_runtime


SCRIPT = Path(__file__).with_name("ordered_reference.R")
CONTROL = SCRIPT.parent / "fixtures" / "ordered_lilliefors.json"
DISTRIBUTIONS = ("regular", "transposed", "reversed", "incomplete", "renamed", "smallest",
                 "n100", "n101", "ties", "skew", "large_offset", "balanced")


def records(case):
    size = {"smallest": 5, "n100": 100, "n101": 101, "balanced": 17}.get(case, 24)
    keys = ["001", "1", "s,3", "甲"] + [f"id{i:03d}" for i in range(4, size)]
    rows = []
    for i in range(size):
        x = (i*7 % 29 - 14) / 4
        z = (i*11 % 31 - 15) / 8
        y = (i*i*3 % 37 - 18) / 8 + x/4 - z/2
        if case == "large_offset":
            y += 2**14
        if case == "skew" and i == 1:
            y += 30
        if case == "ties":
            x, y = int(x), int(y)
        if case == "balanced":
            y = i - size//2
        if case == "incomplete":
            if i in (3, 8):
                y = None
            if i in (0, 13):
                x = None
            if i == 4:
                z = None
        rows.append([x, y, z])
    if case == "reversed":
        keys.reverse()
        rows.reverse()
    return keys, rows


def compute_controls():
    inputs = {c: [r[1] for r in records(c)[1] if r[1] is not None] for c in DISTRIBUTIONS}
    text = "".join(",".join(map(str, row))+"\n" for row in inputs.values())
    result = subprocess.run([os.environ["OPERON_NORTEST_R"], "--vanilla", "--slave", "-f", str(SCRIPT)],
                            input=text, capture_output=True, check=True, text=True, timeout=60)
    header, *answers = result.stdout.splitlines()
    r, nortest = header.split()
    rows = {}
    for case, answer in zip(inputs, answers, strict=True):
        statistic, p = map(float, answer.split(","))
        rows[case] = dict(values=inputs[case], statistic=statistic, p=p)
    return dict(R=r, nortest=nortest, script=sha256(SCRIPT.read_bytes()).hexdigest(), cases=rows)


LILLIE = ("lillie_test", "lilliefors_test")
SEN, LOWESS, DW = "sen_slope", "lowess", "durbin_watson"
COMMON = DISTRIBUTIONS[:6] + ("ties", "skew")
INVALID = ("absent_axis", "absent_label", "too_short")
CASES = [(name, c) for name in LILLIE for c in (*DISTRIBUTIONS, *INVALID, "constant")]
CASES += [(SEN, c) for c in (*COMMON, "confidence", *INVALID, "constant_x", "low_conf", "high_conf")]
CASES += [(LOWESS, c) for c in (*COMMON, "nonrobust", "span", *INVALID, "constant_x", "bad_frac", "bad_iterations")]
PERFECT = ("zero_residual", "perfect_fit")
CASES += [(DW, c) for c in (*COMMON, "subset", "swap", "small_residual", *INVALID, "no_x", "y_in_x", "unknown_x",
                             *PERFECT)]
TOL = dict(float32=2e-6, float64=5e-11, log=5e-11, count=0, relative32=1e-7, relative64=1e-9)


def _fixture(name, case):
    ids, source = records(case)
    a = np.array(source, dtype=float)
    labels = ["1", "001", "z"] if case != "renamed" else ["预测变量", "因变量", "z,2"]
    x, y, z = labels
    axis = "variable" if name == DW else "feature"
    params = dict(output="measured")
    if name in LILLIE:
        params.update(value_label=y)
    elif name == DW:
        params.update(response=y)
        if case == "subset":
            params.update(regressors=[x])
        if case == "swap":
            params.update(regressors=[z, x])
    else:
        params.update(x_label=x, y_label=y)
    if case == "confidence":
        params.update(confidence=0.9)
    if case == "nonrobust":
        params.update(iterations=0, frac=0.5)
    if case == "span":
        params.update(iterations=1, frac=1.0)
    bad = {
        "absent_axis": {"sample_dim": "unknown"},
        "absent_label": {"value_label" if name in LILLIE else "response" if name == DW else "y_label": "absent"},
        "low_conf": {"confidence": 0.0}, "high_conf": {"confidence": 1.0},
        "bad_frac": {"frac": 0.0}, "bad_iterations": {"iterations": -1},
        "no_x": {"regressors": []}, "y_in_x": {"regressors": [x, y]}, "unknown_x": {"regressors": ["absent"]},
    }
    params.update(bad.get(case, {}))
    if case == "too_short":
        a[4 if name in LILLIE else 2:, 1] = np.nan
    if case == "constant":
        a[:, 1] = 4.
    if case == "constant_x":
        a[:, 0] = 4.
    if case == "zero_residual":
        a[:, 1] = 0.
    if case in ("perfect_fit", "small_residual"):
        a[:, 1] = 2*a[:, 0]
        if case == "small_residual":
            a[3, 1] += 1/1024
    if case == "renamed":
        params["variable_dim" if name == DW else "feature_dim"] = axis = "columns"
    return _matrix(a, ids, axis, labels, case == "transposed"), params, ids, a, labels


def _scalar(method, fields, log=None, **extra):
    form = dict(data=[[v] for v in fields.values()], labels={"statistic": _indexed(fields), "value": {"value": 0}},
                info=dict(missing_code=None, method=method, **extra), axis_info={}, dtype="float32",
                dims=["statistic", "value"])
    return dict(form=form, log=fields if log is None else log)


def _lillie(name, case, a):
    from scipy.stats import kstest

    ref = json.loads(CONTROL.read_bytes())
    assert ref["script"] == _sha(SCRIPT)
    v = ref["cases"][case]
    x = a[np.isfinite(a[:, 1]), 1]
    assert x.tolist() == v["values"]
    statistic, p, n = v["statistic"], v["p"], len(x)
    cdf_stat = kstest(x, "norm", args=(x.mean(), x.std(ddof=1))).statistic
    assert abs(cdf_stat-statistic) <= TOL["log"]
    if name == LILLIE[0]:
        return _scalar("lilliefors", {"D": statistic, "p": p, "n": n}, p_method="Dallal-Wilkinson")
    fields = dict(statistic=statistic, p_value=p, n=n)
    form = dict(dims=["test", "value"], labels={"test": {"lilliefors": 0}, "value": _indexed(fields)},
                data=[list(fields.values())], info=dict(missing_code=None, method=name), axis_info={}, dtype="float32")
    return dict(form=form, log=fields)


def _slope(p, a):
    from scipy.stats import theilslopes

    x, y = a[np.isfinite(a[:, :2]).all(axis=1), :2].T
    alpha = p.get("confidence", 0.95)
    fitted = theilslopes(y, x, alpha=alpha, method="separate")
    slopes = [(v-u)/(b-a) for (a, u), (b, v) in combinations(zip(x, y), 2) if a != b]
    assert abs(median(slopes)-fitted.slope) <= TOL["log"]
    assert abs(median(y)-median(x)*median(slopes)-fitted.intercept) <= TOL["log"]
    fields = dict(slope=float(fitted.slope), intercept=float(fitted.intercept), ci_low=float(fitted.low_slope),
                  ci_high=float(fitted.high_slope), n=len(x), confidence=alpha)
    return _scalar("Theil-Sen / Sen median slope", fields)


def _smooth(p, ids, a):
    from statsmodels.nonparametric.smoothers_lowess import lowess

    order = sorted((i for i, row in enumerate(a) if np.isfinite(row[:2]).all()), key=lambda i: a[i, 0])
    keys = [ids[i] for i in order]
    x, y = a[order, :2].T
    frac, it = p.get("frac", 2/3), p.get("iterations", 3)
    fitted = lowess(y, x, frac=frac, it=it, is_sorted=True, return_sorted=False, missing="raise")
    assert np.isfinite(fitted).all()
    columns = dict(x=x.tolist(), y=y.tolist(), fitted=fitted.tolist(), residual=(y-fitted).tolist())
    context = dict(frac=frac, iterations=it, n=len(keys))
    form = dict(data=[list(r) for r in zip(*columns.values(), strict=True)], dims=["sample", "statistic"],
                labels={"sample": _indexed(keys), "statistic": _indexed(columns)}, axis_info={}, dtype="float64",
                info=dict(missing_code=None, method=LOWESS, **context))
    return dict(form=form, log=dict(columns, samples=keys, **context))


def _dw(p, a, labels):
    from statsmodels.stats.stattools import durbin_watson

    names = p.get("regressors", [labels[0], labels[2]])
    sub = a[:, [1, *(labels.index(v) for v in names)]]
    sub = sub[np.isfinite(sub).all(axis=1)]
    design = np.column_stack((np.ones(len(sub)), sub[:, 1:]))
    # Both exact-fit fixtures have dyadic values and known coefficients.
    if not sub[:, 0].any() or np.array_equal(sub[:, 0], 2*sub[:, 1]):
        return None
    residual = sub[:, 0] - design @ np.linalg.lstsq(design, sub[:, 0], rcond=None)[0]
    denominator = residual @ residual
    assert denominator > 0
    statistic = float(durbin_watson(residual))
    assert abs(np.dot(np.diff(residual), np.diff(residual))/denominator-statistic) <= TOL["log"]
    fields = dict(dw=statistic, n=len(sub))
    return _scalar(DW, fields, dict(fields, response=labels[1], regressors=names))


def _compare(expected, observed):
    errors = []

    def trace(a, b, path):
        if isinstance(a, dict):
            assert b.keys() == a.keys()
            for k, value in a.items():
                trace(value, b[k], [*path, k])
        elif isinstance(a, list):
            for i, (x, y) in enumerate(zip(a, b, strict=True)):
                trace(x, y, [*path, i])
        elif type(a) in (int, float):
            assert type(b) in (int, float) and math.isfinite(b)
            exact = isinstance(a, int) or path[-1] in ("n", "iterations")
            limit = TOL["count" if exact else "log" if path[0] == "log" else expected["form"]["dtype"]]
            if exact:
                assert a == b
            single = path[0] == "form" and expected["form"]["dtype"] == "float32"
            if single:
                assert b == float(np.float32(b))
            relative_limit = TOL["relative32" if single else "relative64"]
            errors.append(dict(path=path, expected=a, observed=b, absolute=abs(a-b), limit=limit,
                               relative=abs(a-b)/abs(a) if a else None, relative_limit=relative_limit))
        else:
            assert a == b

    for field in ("labels", "dims", "axis_info", "info", "dtype"):
        assert expected["form"][field] == observed["form"][field]
    trace(expected["form"]["data"], observed["form"]["data"], ["form", "data"])
    trace(expected["log"], observed["log"], ["log"])
    assert errors
    return errors


REFERENCE = {
    **dict.fromkeys(LILLIE, "R nortest::lillie.test for D and p. Independently check D with scipy.stats.kstest."),
    SEN: "scipy.stats.theilslopes and direct enumeration of all distinct-x pairs for the median slope",
    LOWESS: "statsmodels.nonparametric.smoothers_lowess.lowess on complete pairs sorted stably by x",
    DW: "statsmodels.stats.stattools.durbin_watson on numpy.linalg.lstsq residuals, checked by sums of squares",
}
REASONS = {"absent_axis": "unknown", "absent_label": "absent", "constant": "constant|zero variance",
           "too_short": "sample size|complete", "constant_x": "must not be constant|must vary",
           "low_conf": "confidence", "high_conf": "confidence", "bad_frac": "frac", "bad_iterations": "iterations",
           "no_x": "at least one", "y_in_x": "cannot also be", "unknown_x": "not found"}


@pytest.mark.parametrize("name,case", CASES)
def test_archived_ordered_statistics(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    form, params, ids, a, labels = _fixture(name, case)
    before = _snapshot(form)
    versions = {k: version(k) for k in ("numpy", "scipy", "statsmodels", "pandas")}
    if name in LILLIE:
        control = json.loads(CONTROL.read_bytes())
        versions.update(R=control["R"], nortest=control["nortest"])
        proof.update(reference_script=_sha(SCRIPT), reference_fixture=_sha(CONTROL))
    helpers = ("_ext_common.py", "_stats20_common.py", "_stats21_common.py")
    proof.update(helper_sha256={k: _sha(SEED / "src/task/step/steps" / k) for k in helpers},
                 case=case, input=before, parameters=params, test_sha256=_sha(Path(__file__)), versions=versions,
                 runtime_sha256=isolated_runtime["asset_sha256"], python=isolated_runtime["python"],
                 wheels=isolated_runtime["wheels"], tolerance=TOL, reference=REFERENCE[name],
                 metric="Absolute error per number with relative error on nonzero references. Exact IDs and counts.",
                 provenance="Synthetic labeled sample table with decoy column where applicable",
                 limitations="Historical source only. Finite samples, specified missing values and selected parameters. "
                             "No claims about population fit, prediction, time spacing or appropriateness for a study.")
    ctx = _Context(**deepcopy(params))
    errors = []
    if case in REASONS:
        with pytest.raises(StepError, match=REASONS[case]) as exc:
            step.run(ctx, [form])
        assert not ctx
        expected, actual, outcome = "reject", str(exc.value), "rejected"
    else:
        if name in LILLIE:
            expected = _lillie(name, case, a)
        elif name == SEN:
            expected = _slope(params, a)
        elif name == LOWESS:
            expected = _smooth(params, ids, a)
        else:
            expected = _dw(params, a, labels)
        if case in PERFECT:
            assert name == DW and expected is None
            coefficient = 2 if case == "perfect_fit" else 0
            assert all(row[1] == coefficient*row[0] for row in a)
            proof.update(reference="Exact residuals from a known linear fit with dyadic data. "
                         "Both sums of squares are zero.", coefficients=[0, coefficient, 0],
                         residual_sum_of_squares=0, difference_sum_of_squares=0)
            expected = "reject undefined ratio with zero residual sum of squares"
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                step.run(ctx, [form])
            log = step.export(ctx)
            assert list(ctx) == ["measured"] and log["n"] == len(a)
            if math.isnan(log["dw"]):
                assert np.isnan(ctx["measured"].data[0, 0])
                log = dict(log, dw="NaN")
            else:
                assert case == "perfect_fit" and math.isfinite(log["dw"])
                assert ctx["measured"].data[0, 0] == np.float32(log["dw"])
            actual = dict(form=_snapshot(ctx["measured"]), log=log,
                          warnings=[str(w.message) for w in caught])
            outcome = "discrepancy"
        else:
            step.run(ctx, [form])
            assert list(ctx) == ["measured"]
            actual = dict(form=_snapshot(ctx["measured"]), log=step.export(ctx))
            errors = _compare(expected, actual)
            outside = any(v["absolute"] > v["limit"] or
                          (v["relative"] is not None and v["relative"] > v["relative_limit"]) for v in errors)
            outcome = "discrepancy" if outside else "pass"
    assert before == _snapshot(form) and params == ctx.step_params
    proof.update(conclusion=outcome, expected=expected, observed=actual, errors=errors)
    record_property("source_ordered", json.dumps(proof, ensure_ascii=False, sort_keys=True, allow_nan=False))
    assert outcome == ("discrepancy" if case in PERFECT else "rejected" if case in REASONS else "pass")


def test_nortest_reference(record_property):
    control = json.loads(CONTROL.read_bytes())
    assert control["script"] == _sha(SCRIPT)
    assert control["cases"].keys() == set(DISTRIBUTIONS)
    for case, data in control["cases"].items():
        assert data["values"] == [row[1] for row in records(case)[1] if row[1] is not None]
        assert 0 < data["statistic"] <= 1 and 0 <= data["p"] <= 1
    live = bool(os.getenv("OPERON_NORTEST_R"))
    if live:
        assert compute_controls() == control
    record_property("ordered_controls", json.dumps(dict(
        live_R=live, cases=len(DISTRIBUTIONS), fixture=_sha(CONTROL), version=control["nortest"])))

"""Real table probes for the original entry points under docs/protocol/operator.md."""

from copy import deepcopy
import csv
from importlib.metadata import version
import json
import os
from pathlib import Path

import numpy as np
import pytest

from public_table_pins import DATA_COMMIT, FILES
from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


AXIS = ("zscore", "min_max_scale", "robust_scale", "softmax")
TRANSFORMS = (*AXIS, "winsorize", "rank_transform", "scale_features", "impute", "transpose")
ADJUST = {"bh_adjust": "fdr_bh", "by_adjust": "fdr_by", "holm_adjust": "holm", "bonferroni": "bonferroni"}
INVALID = {"bad_axis", "empty_slice", "bad_bounds", "bad_method", "bad_score", "no_data", "negative",
           "above_one", "bad_width", "missing_p", "same_axis"}
FIELDS = ["Height", "Girth", "Volume"]
RTOL, ATOL = 8e-8, 1e-13


def _table():
    path = Path(os.environ["OPERONSI_PUBLIC_INPUTS"]) / "trees.csv"
    n, pin = FILES["trees"]
    assert _sha(path) == pin
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == n
    data = np.asarray([[float(r[k]) for k in FIELDS] for r in rows])
    return data, [r["rownames"] for r in rows], dict(
        dataset="trees", sha256=pin, repository="vincentarelbundock/Rdatasets", commit=DATA_COMMIT,
        rows=n, columns=FIELDS)


def _cases(name):
    yield from ("default", "transpose", "missing", "bad_axis")
    if name != "transpose":
        yield "prior_rank"
    if name in AXIS:
        yield from ("by_feature", "empty_slice", "same_axis")
    if name == "rank_transform":
        yield from ("min", "max", "dense", "ordinal", "scores", "bad_method", "bad_score", "empty_slice")
    if name == "winsorize":
        yield from ("bad_bounds", "empty_slice")
    if name == "impute":
        yield from ("mean", "no_data", "bad_method")
    if name == "scale_features":
        yield from ("tiny_scale", "clip", "bound_equality")


def _fixture(name, case):
    a, labels, source = _table()
    params = dict(output="result")
    transposed = case == "transpose"
    if case in ("missing", "mean", "scores"):
        a[[1, 5, 9], [2, 1, 0]] = np.nan
    if case == "no_data":
        a[:] = np.nan
    if case == "empty_slice":
        if name == "softmax":
            a[0, :] = np.nan
        else:
            a[:, 0] = np.nan
    if case == "prior_rank":
        from scipy.stats import rankdata
        a = rankdata(a, method="min", axis=0).astype(float)
    if case == "tiny_scale":
        a *= 1e-16
    dim = "absent" if case == "bad_axis" else "sample"
    if name == "transpose":
        params["order"] = ["sample", "feature"] if transposed else ["feature", dim]
    elif name == "scale_features":
        params["dim"] = dim
        if case == "clip":
            params["max_value"] = 0.7
        if case == "bound_equality":
            a[:, 0] = np.r_[-np.ones(15), np.ones(15), np.nan]
            params["max_value"] = 1.0
    elif name == "impute":
        params["dim"] = "feature" if case != "bad_axis" else "absent"
        params["method"] = {"mean": "mean", "bad_method": "other"}.get(case, "median")
    elif name == "rank_transform":
        params.update(sample_dim=dim, method=case if case in ("min", "max", "ordinal", "dense", "bad_method")
                      else "average", normal_score="False" if case == "bad_score" else case == "scores")
    elif name == "winsorize":
        params.update(sample_dim=dim, lower=91 if case == "bad_bounds" else 9, upper=89)
    else:
        if case == "by_feature":
            params["dim"] = "feature"
        if case == "same_axis":
            params["feature_dim"] = "sample"
        if case == "bad_axis":
            params["dim"] = dim
        if transposed:
            params["dim"] = "sample"
    form = _matrix(a, labels, "feature", FIELDS, transposed)
    if case == "prior_rank":
        form.info.update(transform="rank", method="min", normal_score=False)
    form.info.update(source_unit=["ft", "in", "ft3"], note="trees")
    form.axis_info["feature"] = ["source_unit"]
    form.validate()
    source.update(condition=case, input_order=labels)
    return a, form, params, source


def _reference(name, a, form, params):
    from scipy import special, stats
    import pandas as pd
    from sklearn.preprocessing import RobustScaler, MinMaxScaler
    from sklearn.impute import SimpleImputer

    p = {k: v for k, v in params.items() if k != "output"}
    dim = p.get("dim", "feature" if name == "softmax" else "sample")
    axis = int(dim == "feature")
    summary = dict(n_samples=len(a), n_features=len(FIELDS))
    meta = dict(missing_code=None, origin=form.info["origin"], note="trees", source_unit=form.info["source_unit"])
    order = form.dims
    if name == "transpose":
        method = "pandas.DataFrame.transpose"
        order = p["order"]
        summary = dict(input_dims=form.dims, output_dims=order, input_shape=list(form.data.shape),
                       output_shape=list(form.data.T.shape))
        x = pd.DataFrame(form.data).transpose().to_numpy()
    elif name == "impute":
        method = "sklearn.impute.SimpleImputer"
        meta.update(representation="impute")
        n = int(np.isnan(a).sum())
        imp = SimpleImputer(strategy=p["method"]).fit(a)
        x = imp.transform(a)
        summary = dict(p, n_total=a.size, n_missing_before=n, n_imputed=n, min_scale=None, fill_value=None,
                       per_feature_fill=dict(zip(FIELDS, imp.statistics_.tolist(), strict=True)) if n else None,
                       all_missing_features=[])
    elif name == "scale_features":
        method = "scipy.stats.zscore(ddof=0)"
        meta.update(representation="scaled")
        x = stats.zscore(a, axis=axis, nan_policy="omit", ddof=0)
        cap = p.get("max_value")
        clipped = int((np.abs(x) > cap).sum()) if cap else 0
        if cap:
            x = x.clip(-cap, cap)
        summary = dict(dim=dim, max_value=cap, shape=list(form.data.shape), n_missing_in=int(np.isnan(a).sum()),
                       n_values_clipped=clipped)
    elif name == "winsorize":
        method = "pandas.DataFrame.quantile(linear), clip"
        low, high = p["lower"], p["upper"]
        meta.update(transform="winsorize", lower=low, upper=high)
        frame = pd.DataFrame(a)
        x = frame.clip(frame.quantile(low/100), frame.quantile(high/100), axis=1).to_numpy()
        summary.update(lower=low, upper=high)
    elif name == "rank_transform":
        method = "pandas.DataFrame.rank and scipy.special.ndtri"
        tie, normal = p["method"], p["normal_score"]
        summary.update(method=tie, normal_score=normal)
        meta.update(transform="rank", method=tie, normal_score=normal)
        ranks = pd.DataFrame(a).rank(method="first" if tie == "ordinal" else tie).to_numpy()
        x = special.ndtri((ranks-.5)/np.isfinite(a).sum(axis=0)) if normal else ranks
    else:
        summary.update(dim=dim)
        meta.update(transform=name)
        if name == "zscore":
            method = "scipy.stats.zscore(ddof=1)"
            x = stats.zscore(a, axis=axis, ddof=1, nan_policy="omit")
        elif name == "softmax":
            method = "scipy.special.softmax on observed cells"
            x = special.softmax(np.where(np.isnan(a), -np.inf, a), axis=axis)
            x[np.isnan(a)] = np.nan
        else:
            cls = MinMaxScaler if name == "min_max_scale" else RobustScaler
            method = "sklearn.preprocessing." + cls.__name__
            z = cls().fit_transform(a.T if axis else a)
            x = z.T if axis else z
    if name != "transpose" and order[0] == "feature":
        x = x.T
    return method, dict(form=dict(dims=order, labels=form.labels, info=meta, axis_info=form.axis_info,
                                  data=np.where(np.isnan(x), None, x).tolist(), dtype="float32"), log=summary)


def _adjustment(name, case):
    from scipy import stats
    from statsmodels.stats.multitest import multipletests

    a, _, source = _table()
    # Three marginal normality tests, with order chosen independently of the p-values.
    raw = stats.shapiro(a, axis=0).pvalue
    source.update(condition=case, selection="three scipy.stats.shapiro columns", unmodified_p=raw.tolist())
    keys = FIELDS.copy()
    if case == "ties":
        raw = np.r_[raw, raw[0], .0, 1., 1e-55]
        keys += ["copy", "0", "one", "tiny"]
    if case == "negative":
        raw[0] = -1e-8
    if case == "above_one":
        raw[0] = 1.0001
    if case == "missing_p":
        raw[1] = np.nan
    bon = name == "bonferroni"
    cols = ["other", "pvalue"] if bon else ["p"]
    dim = "statistic" if bon else "pvalue"
    values = np.column_stack([np.arange(len(raw)), raw]) if bon else raw[:, None]
    if case == "bad_width":
        cols.append("extra")
        values = np.column_stack([values, raw])
    form = _matrix(values, keys, dim, cols, case == "transpose")
    form.dims = ["feature" if v == "sample" else v for v in form.dims]
    form.labels["feature"] = form.labels.pop("sample")
    form.axis_info["feature"] = form.axis_info.pop("sample")
    params = dict(output="result")
    if case in ("bad_axis", "same_axis"):
        params.update(feature_dim=dim if case == "same_axis" else "absent")
    if case in INVALID:
        return form, params, source, None, None
    method = "statsmodels.stats.multitest.multipletests " + ADJUST[name]
    q = multipletests(raw, method=ADJUST[name])[1]
    if name in ("bh_adjust", "by_adjust"):
        np.testing.assert_allclose(stats.false_discovery_control(raw, method=name[:2]), q, atol=0, rtol=1e-13)
        method += " and scipy.stats.false_discovery_control"
    info = dict(missing_code=None, origin=keys)
    log = dict(n_tests=len(q))
    if name != "bh_adjust":
        log.update(method=name.removesuffix("_adjust"))
        info.update(correction=log["method"], n_tests=len(q))
    if not bon:
        log.update(n_significant_0_05=int((q < .05).sum()))
    expected = dict(form=dict(data=q[:, None].tolist(), dims=["feature", "statistic"],
                              labels=dict(feature=form.labels["feature"], statistic={"qvalue": 0}),
                              info=info, axis_info={"feature": ["origin"]}, dtype="float64"), log=log)
    return form, params, source, method, expected


def _compare(actual, expected):
    a, b = (np.asarray(r["form"]["data"], dtype=float) for r in (actual, expected))
    assert a.shape == b.shape
    finite = np.isfinite(a) & np.isfinite(b)
    delta = np.abs(a-b)
    issues = []
    if not np.array_equal(np.isnan(a), np.isnan(b)):
        issues.append("missingness")
    if not np.isfinite(a[~np.isnan(a)]).all() or not np.all(delta[finite] <= ATOL + RTOL*np.abs(b[finite])):
        issues.append("values")
    if expected["form"]["dtype"] == "float64" and not np.allclose(a, b, rtol=1e-13, atol=0):
        issues.append("relative_probability")
    issues.extend(k for k, v in expected["form"].items() if k != "data" and v != actual["form"][k])
    log = deepcopy(actual["log"])
    if expected["log"].get("per_feature_fill"):
        expected_fill = expected["log"]["per_feature_fill"]
        actual_fill = log["per_feature_fill"]
        if (actual_fill.keys() == expected_fill.keys() and all(
                abs(actual_fill[k]-v) <= ATOL for k, v in expected_fill.items())):
            log["per_feature_fill"] = expected_fill
    if log != expected["log"]:
        issues.append("log")
    return dict(errors=np.where(finite, delta, None).tolist(), deviation=float(delta[finite].max(initial=0)),
                issue=issues, conclusion="difference" if issues else "matched")


@pytest.mark.skipif(not os.getenv("OPERONSI_PUBLIC_INPUTS"), reason="Requires pinned public R tables")
@pytest.mark.parametrize("name,case", [(k, c) for k in TRANSFORMS for c in _cases(k)] +
                         [(k, c) for k in ADJUST for c in
                          ("original", "transpose", "ties", "negative", "above_one", "missing_p", "bad_axis",
                           "bad_width", "same_axis") if k != "bonferroni" or c != "bad_width"])
def test_public_transform(name, case, record_property):
    step, proof = _source(name)
    step.name = name
    if name in ADJUST:
        form, params, source, method, expected = _adjustment(name, case)
    else:
        data, form, params, source = _fixture(name, case)
        method, expected = (None, None) if case in INVALID else _reference(name, data, form, params)
    before = _snapshot(form)
    ctx = _Context(**deepcopy(params))
    directory = (SEED / proof["source"]).parent
    helpers = [directory / "_matrix_common.py", directory / "_p_adjust_common.py",
               Path(__file__).resolve().parents[1] / "src/core/forms/metadata.py"]
    proof.update(case=case, test_sha256=_sha(Path(__file__)), provenance=source, inputs=[before],
                 helper_sha256={path.name: _sha(path) for path in helpers}, parameters=params,
                 versions={k: version(k) for k in ("numpy", "pandas", "scipy", "scikit-learn", "statsmodels")},
                 expected=expected or "StepError", reference=method or "input precondition",
                 tolerance=dict(absolute=ATOL, relative=RTOL, adjusted_probability_relative=1e-13),
                 metric="Absolute error <= atol + rtol*abs(expected). Exact missing masks, axes, annotations "
                        "and counts. Preserve nonzero extreme adjusted probabilities.",
                 limitations="Source units only. Derived fixtures are marked. No claims on other distributions, "
                             "validity of normality assumptions, other file types or release packaging.")
    try:
        step.run(ctx, [form])
    except StepError as exc:
        assert not ctx and str(exc)
        proof.update(observed=dict(exception="StepError", reason=str(exc)),
                     conclusion="rejected" if case in INVALID else "unexpected_rejection")
    else:
        assert list(ctx) == ["result"]
        actual = dict(form=_snapshot(ctx["result"]), log=step.export(ctx))
        proof.update(observed=actual, **(_compare(actual, expected) if expected else dict(
            conclusion="unexpected_acceptance")))
    assert _snapshot(form) == before and ctx.step_params == params
    record_property("source_transform", json.dumps(proof, ensure_ascii=False, allow_nan=False))
    assert proof["conclusion"] == ("rejected" if case in INVALID else "matched"), proof.get("issue")

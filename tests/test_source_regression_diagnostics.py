"""Source checks only. See docs/protocol/operator.md for release validation requirements."""

from copy import deepcopy
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


BG, BP, RESET, WHITE, RAINBOW, VIF = (
    "breusch_godfrey", "breusch_pagan", "reset_test", "white_test", "rainbow_test", "vif")
METHODS = (BG, BP, RESET, WHITE, RAINBOW, VIF)
X, Y, Z = "001", "响应", "1"
FORM_ATOL, LOG_ATOL = 5e-6, 5e-9
HELPERS = {
    BG: ("_diagnostics29_common", "_stats21_common", "_ext_common"),
    RESET: ("_diagnostics29_common", "_stats21_common", "_ext_common"),
    BP: ("_stats20_common", "_ext_common"),
    WHITE: ("_stats21_common", "_ext_common"),
    RAINBOW: ("_stats20_common", "_regression54_common", "_ext_common"),
    VIF: ("_matrix_common", "_ext_common"),
}


@pytest.fixture(scope="module", autouse=True)
def isolated_runtime():
    if not os.getenv("OPERONSI_SOURCE_CHECK_INPUTS"):
        pytest.skip("Requires verified independent source-test assets")
    settings = json.loads(os.environ["OPERONSI_SOURCE_CHECK_INPUTS"])
    assert sys.flags.isolated and sys.flags.no_site and sys.version.split()[0] == settings["python"]
    assert settings["wheels"] and settings["asset_sha256"]
    return settings


def _fixture(name, case):
    # Distinct sample IDs, non-monotone covariates and non-uniform residuals.
    i = np.arange(24, dtype=float)
    x = ((7 * i) % 24 - 11) / 6
    z = ((11 * i) % 29 - 14) / 7
    y = (x - 2 * z) / 5 + ((i * i + 5 * i) % 19 - 9) * (1 + x / 5) / 8
    data = np.column_stack([x, y, z])
    ids = ["001", "1", "s,3", "甲"] + [f"s{n}" for n in range(4, 24)]
    cols = [X, Y, Z]
    if case == "huairou":
        from field_observations import ID, observations
        _, table, _, _, _ = observations("huairou")
        data = table[["DEWP", "TEMP", "WSPM"]].to_numpy()
        ids = table[ID].tolist()
        assert np.isfinite(data).all() and len(ids) == 168
    if case == "reversed":
        ids.reverse()
        data = data[::-1].copy()
    if case in ("missing_y", "missing_x"):
        data[[1, 5, 8, 13], int(case == "missing_y")] = np.nan
    if case == "too_short":
        data, ids = data[:1], ids[:1]
    if case == "transpose":
        cols, data = cols[::-1], data[:, ::-1]
    dim = "variable" if name in (BP, RAINBOW) else "feature"
    form = _matrix(data, ids, dim, cols, case == "transpose")
    params = dict(output="checked")
    if name == BP:
        params["response"] = Y
        if case != "reversed":
            params["regressors"] = [Z, X]
    elif name == RAINBOW:
        params.update(response=Y, regressor=X, fraction=.5, center=.5)
        if case != "reversed":
            params["order_by"] = Z
    elif name != VIF:
        params.update(response_label=Y, predictors=[Z, X])
        if name == BG:
            params["lags"] = 3 if case == "transpose" else 1
        if name == RESET:
            params["power"] = 3 if case == "reversed" else 2
    if case == "wrong_axis":
        params["sample_dim"] = "unknown"
    return params, form, dict(zip(cols, data.T, strict=True))


def _reference(name, p, columns):
    from statsmodels.regression.linear_model import OLS
    from statsmodels.stats import diagnostic
    from statsmodels.stats.outliers_influence import variance_inflation_factor

    info = dict(missing_code=None)
    if name in (VIF, BP, RAINBOW):
        info.update(method=name)
    if name == VIF:
        imputed = [np.where(np.isnan(v), np.nanmean(v), v) for v in columns.values()]
        design = np.column_stack([np.ones(len(imputed[0])), *imputed])
        values = {label: variance_inflation_factor(design, j) for j, label in enumerate(columns, 1)}
        log = dict(n_samples=len(design), n_features=len(columns))
        return values, log, info, "statsmodels.stats.outliers_influence.variance_inflation_factor"

    # The two column orders exercise selection by label, including implicit regressors.
    regressors = p.get("regressors", p.get("predictors", [k for k in columns if k != Y]))
    if name == RAINBOW:
        regressors = [X]
    order = columns[p.get("order_by", X)]
    design = np.column_stack([np.ones(len(order)), *(columns[k] for k in regressors)])
    keep = np.isfinite(columns[Y]) & np.isfinite(design).all(axis=1)
    indices = np.flatnonzero(keep)
    if name == RAINBOW:
        indices = indices[np.argsort(order[indices], kind="stable")]
    n = len(indices)
    design = design[indices]
    fit = OLS(columns[Y][indices], design).fit()
    if name == RESET:
        power = p["power"]
        test = diagnostic.linear_reset(fit, power=power, test_type="fitted", use_f=True)
        log = dict(f_statistic=float(test.statistic), p=float(test.pvalue),
                   df_num=int(test.df_num), df_denom=int(test.df_denom), power=power)
        values, method = log.copy(), "linear_reset"
    elif name == RAINBOW:
        assert n % 4 == 0
        stat, prob = diagnostic.linear_rainbow(fit, frac=.5)
        values = dict(statistic=stat, df1=n // 2, df2=n // 2 - 2, p=prob, n=n, subset_n=n // 2)
        values.update({"from": n // 4 + 1, "to": 3 * n // 4})
        log = dict(values, fraction=.5, center=.5, response=Y, regressor=X, order_by=p.get("order_by", X))
        method = "linear_rainbow"
    elif name == WHITE:
        lm, prob, f, fp = diagnostic.het_white(fit.resid, design)
        aux = np.column_stack([design[:, i] * design[:, j] for j in range(3) for i in range(j + 1)])
        df = int(np.linalg.matrix_rank(aux)) - 1
        values = dict(lm_statistic=lm, lm_df=df, lm_p=prob, f_statistic=f, f_df1=df,
                      f_df2=n - df - 1, f_p=fp, n=n)
        log = dict(lm_statistic=lm, lm_p=prob, f_statistic=f, f_p=fp, df=df, n=n)
        method = "het_white"
    elif name == BP:
        lm, prob, f, fp = diagnostic.het_breuschpagan(fit.resid, design, robust=True)
        values = dict(lm_statistic=lm, lm_p=prob, f_statistic=f, f_p=fp, n=n)
        log = dict(values, response=Y, regressors=regressors)
        method = "het_breuschpagan"
    else:
        assert name == BG
        lags = p["lags"]
        lm, prob, f, fp = diagnostic.acorr_breusch_godfrey(fit, nlags=lags)
        log = dict(lm_statistic=lm, lm_p=prob, f_statistic=f, f_p=fp, df=lags, n=n)
        values, method = dict(log, lags=lags), "acorr_breusch_godfrey"
    return values, log, info, "statsmodels.stats.diagnostic." + method


def _check(name, observed, log, reference, expected_log, info):
    axis, other, column = ("feature", "statistic", "vif") if name == VIF else ("statistic", "value", "value")
    assert observed["dims"] == [axis, other]
    assert observed["labels"] == {axis: {k: i for i, k in enumerate(reference)}, other: {column: 0}}
    assert observed["info"] == info and observed["dtype"] == ("float64" if name == BG else "float32") and not observed["axis_info"]
    observed_data = np.array(observed["data"], dtype=float)
    assert observed_data.shape == (len(reference), 1)
    errors = np.abs(observed_data[:, 0] - list(reference.values()))
    assert np.isfinite(errors).all()
    assert log.keys() == expected_log.keys()
    numeric = {}
    for k, expected in expected_log.items():
        if isinstance(expected, (str, list, int)):
            assert type(log[k]) is type(expected) and log[k] == expected
        else:
            numeric[k] = float(abs(log[k] - expected))
            assert np.isfinite(numeric[k])
    return dict(form=float(errors.max()), log=max(numeric.values(), default=0.))


@pytest.mark.parametrize("name,case", [(n, c) for n in METHODS for c in (
    "complete", "transpose", "reversed", "missing_y", "missing_x", "too_short", "wrong_axis", "huairou")]
    + [(BG, "fractional_lags"), (BG, "boolean_lags")])
def test_source_regression_diagnostic(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    params, form, columns = _fixture(name, case)
    if case.endswith("_lags"):
        params["lags"] = True if case == "boolean_lags" else 1.5
    folder = (SEED / proof["source"]).parent
    proof.update(test_sha256=_sha(Path(__file__)), case=case, parameters=deepcopy(params),
                 input=_snapshot(form), input_arity=1, python=isolated_runtime["python"],
                 runtime_sha256=isolated_runtime["asset_sha256"], wheels=isolated_runtime["wheels"],
                 helper_sha256={m: _sha(folder / (m + ".py")) for m in HELPERS[name]},
                 versions={k: version(k) for k in ("scipy", "statsmodels", "numpy", "pandas")},
                 limitations="Synthetic numeric inputs only. VIF uses column means, regressions use complete "
                             "cases. Full-rank designs with an intercept. No protocol or release credit.")
    if case == "huairou":
        from field_observations import SOURCES
        proof.update(provenance=dict(SOURCES["huairou"], columns={X: "DEWP", Y: "TEMP", Z: "WSPM"}),
                     limitations="One week of hourly measurements. Numerical comparisons only, no inference claim.")
    ctx = _Context(**params)
    if case in ("too_short", "wrong_axis", "fractional_lags", "boolean_lags"):
        with pytest.raises(StepError) as error:
            step.run(ctx, [form])
        assert not ctx
        proof.update(conclusion="rejected", expected="StepError and no outputs", observed=str(error.value))
    else:
        expected, expected_log, info, target = _reference(name, params, columns)
        proof.update(expected=expected, reference_log=expected_log, reference=target, expected_info=info,
                     metric="max_abs", tolerance=dict(form=FORM_ATOL, log=LOG_ATOL))
        step.run(ctx, [form])
        assert list(ctx) == ["checked"]
        observed, log = _snapshot(ctx["checked"]), step.export(ctx)
        deviation = _check(name, observed, log, expected, expected_log, info)
        if name == BG:
            proof["tolerance"].update(form=LOG_ATOL, positive_tail_rtol=2e-11)
            proof["metric"] += " and relative error on nonzero LM and F probabilities"
            for key in ("lm_p", "f_p"):
                r = expected[key]
                cell = observed["data"][observed["labels"]["statistic"][key]][0]
                assert cell == log[key] and r > 0
                deviation[key + "_relative"] = abs(cell-r) / r
                assert deviation[key + "_relative"] <= proof["tolerance"]["positive_tail_rtol"]
            assert deviation["form"] <= LOG_ATOL
        proof.update(observed=observed, observed_log=log, deviation=deviation, conclusion="pass")
        assert deviation["form"] <= FORM_ATOL and deviation["log"] <= LOG_ATOL
    assert ctx.step_params == proof["parameters"] and _snapshot(form) == proof["input"]
    record_property("source_diagnostic", json.dumps(proof, ensure_ascii=False, sort_keys=True, allow_nan=False))

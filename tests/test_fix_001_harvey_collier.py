"""Regression test for the Harvey-Collier recursive-residual slice (FIX-001).

statsmodels' ``linear_harvey_collier`` tests ``rr[3][3:]``.  The recursive
residuals only start at position ``skip`` (the number of estimated parameters),
so a model with four or more parameters keeps NaNs in the test sample and the
statistic becomes NaN.  The operator now slices at ``skip`` and matches a
from-scratch expanding-window recursion.
"""
from __future__ import annotations

import numpy as np
import pytest
from scipy import stats

from src.core import Form
from src.task.step.steps.harvey_collier import HarveyCollierStep, harvey_collier


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


def _form(y, x, response="y"):
    columns = np.column_stack([y] + [x[:, i] for i in range(x.shape[1])])
    names = [response] + [f"x{i + 1}" for i in range(x.shape[1])]
    form = Form(
        data=columns,
        dims=["sample", "feature"],
        labels={"sample": {f"s{i}": i for i in range(columns.shape[0])},
                "feature": {name: i for i, name in enumerate(names)}},
        info={"missing_code": np.nan},
    )
    form.validate()
    return form


def _run(form, predictors, output="hc"):
    params = {"response_label": "y", "predictors": list(predictors), "output": output}
    ctx = Ctx(params)
    step = HarveyCollierStep()
    step.run(ctx, [form])
    return step.export(ctx)


def _design(y, x):
    return np.column_stack([np.ones(len(y)), x])


def _reference_test(y, x):
    design = _design(y, x)
    skip = design.shape[1]
    scaled = []
    for t in range(skip, len(y)):
        beta, *_ = np.linalg.lstsq(design[:t], y[:t], rcond=None)
        residual = y[t] - design[t] @ beta
        leverage = 1.0 + design[t] @ np.linalg.pinv(design[:t].T @ design[:t]) @ design[t]
        scaled.append(residual / np.sqrt(leverage))
    scaled = np.asarray(scaled, dtype=float)
    sigma2 = scaled.var(ddof=1)
    test = stats.ttest_1samp(scaled / np.sqrt(sigma2), 0.0)
    return float(test.statistic), float(test.pvalue), int(scaled.size - 1)


def _data(n, p, seed=20261201):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, p))
    beta = np.array([0.5, -0.3, 0.2, 0.1, -0.15, 0.25])[:p]
    y = 1.0 + x @ beta + rng.normal(scale=0.7, size=n)
    return y, x


@pytest.mark.parametrize("p", [1, 2, 3, 4, 5])
def test_harvey_collier_is_finite_and_matches_recursion(p):
    y, x = _data(240, p)
    exported = _run(_form(y, x), [f"x{i + 1}" for i in range(p)])
    ref_t, ref_p, ref_df = _reference_test(y, x)
    assert np.isfinite(exported["statistic"])
    assert np.isfinite(exported["p"])
    assert exported["df"] == ref_df
    assert exported["statistic"] == pytest.approx(ref_t, abs=1e-8)
    assert exported["p"] == pytest.approx(ref_p, abs=1e-8)


def test_harvey_collier_survives_four_parameters():
    """The pre-fix crash: k = 5 (intercept + 4 predictors) raised ValueError."""
    y, x = _data(200, 4)
    exported = _run(_form(y, x), ["x1", "x2", "x3", "x4"])
    # four predictors: skip = 5 parameters, so n - 5 recursive residuals -> df n - 6
    assert exported["df"] == len(y) - 6
    assert 0.0 <= exported["p"] <= 1.0


def test_harvey_collier_helper_rejects_short_design():
    class Fake:
        nobs = 4
        model = None

    with pytest.raises(Exception):
        harvey_collier(Fake(), 1)

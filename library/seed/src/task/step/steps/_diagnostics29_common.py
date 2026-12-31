"""Shared OLS setup for the 0.29 regression diagnostics."""
from __future__ import annotations

import statsmodels.api as sm

from src.core import StepError

from ._stats21_common import complete_design, table_frame


def fit_linear(
    form,
    sample_dim: str,
    feature_dim: str,
    response_label: str,
    predictors: list[str],
    categorical: list[str],
    label: str,
):
    """Fit an intercept OLS model after dropping non-finite rows."""
    frame = table_frame(form, sample_dim, feature_dim, label)
    _, y, X, names = complete_design(frame, response_label, predictors, categorical, label)
    if y.size <= X.shape[1] + 2:
        raise StepError(f"{label}: not enough observations for the regression")
    result = sm.OLS(y, X).fit()
    return result, X, y, names


def validate_lags(lags: int, n: int, k: int, label: str) -> None:
    if lags < 1:
        raise StepError(f"{label}: lags must be at least 1")
    if lags >= n - k:
        raise StepError(f"{label}: lags must be smaller than residual degrees of freedom")

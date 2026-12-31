"""Shared helpers for the b82 statistical-learning operators."""

from __future__ import annotations

from fractions import Fraction

import numpy as np

from src.core.errors import StepError
from src.core.forms.form import Form


def data_table(form, params):
    row = params.get("row_dim", "row")
    field = params.get("field_dim", "field")
    if form.data.ndim != 2 or row == field or set(form.dims) != {row, field}:
        raise StepError(f"expected dimensions {row!r} and {field!r}")
    data = np.asarray(form.data, dtype=np.float64)
    if form.dims[0] != row:
        data = data.T
    axes = []
    for key, width in zip((row, field), data.shape, strict=True):
        labels = form.labels[key]
        if not width or sorted(labels.values()) != list(range(width)):
            raise StepError(f"invalid {key} labels or empty axis")
        axes.append(sorted(labels, key=labels.get))
    return data, *axes


def split_scores(form, params, *, binary):
    alpha = float(params.get("alpha", 0.1))
    if not 0.0 < alpha < 1.0:
        raise StepError("alpha must be in (0, 1)")
    data, names, _ = data_table(form, params)
    if data.shape[1] < 3:
        raise StepError("expected outcome, prediction and phase")
    y, prediction, phase = data[:, :3].T
    if not np.isfinite(phase).all():
        raise StepError("finite phase required")
    if not np.isin(phase, [0, 1]).all():
        raise StepError("phase must be 0 or 1")
    cal = phase == 0
    n = int(cal.sum())
    if n < 2 or not (~cal).any():
        raise StepError("need at least two calibration and one test row")
    if not np.isfinite(data[cal, :2]).all():
        raise StepError("finite calibration required")
    if not np.isfinite(data[~cal, :2]).all():
        raise StepError("finite test values required")
    if binary:
        if not np.isin(y, [0, 1]).all():
            raise StepError("class labels must be 0 or 1")
        if ((prediction < 0) | (prediction > 1)).any():
            raise StepError("scores must lie in [0, 1]")
    # ceil((n+1)*(1-alpha)) from the decimal parameter, with one-based ranks.
    rank = n + 1 - int((n + 1) * Fraction(str(alpha)))
    if rank > n:
        raise StepError("no finite empirical order statistic at this alpha")
    residuals = np.abs(y[cal] - prediction[cal])
    q = float(np.partition(residuals, rank - 1)[rank - 1])
    return names, y, prediction, ~cal, q


def table(names, rows, columns):
    labels = {
        "entry": {name: idx for idx, name in enumerate(names)},
        "statistic": {name: idx for idx, name in enumerate(columns)},
    }
    out = Form(
        data=np.asarray(rows, dtype=np.float64),
        dims=["entry", "statistic"],
        labels=labels,
        info={"format": "table", "missing_code": np.nan},
    )
    out.validate()
    return out

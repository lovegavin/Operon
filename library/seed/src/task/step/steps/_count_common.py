"""Shared preparation for Poisson and negative-binomial regressions."""
from __future__ import annotations

import numpy as np

from src.core import StepError

from ._stats21_common import complete_design, table_frame


def count_design(form, sample_dim: str, feature_dim: str, response_label: str,
                 predictors: list[str], categorical: list[str], label: str):
    """Return (frame, response, design, term names) for a count regression."""
    frame = table_frame(form, sample_dim, feature_dim, label)
    frame, response, design, terms = complete_design(
        frame, response_label, predictors, categorical, label, support="counts"
    )
    if response.size <= design.shape[1] + 1:
        raise StepError(f"{label}: not enough observations for the model")
    return frame, response, design, terms


def result_rows(params, bse, pvalues, conf, terms: list[str]) -> list[list[float]]:
    rows: list[list[float]] = []
    for i, _term in enumerate(terms):
        coef = float(params[i])
        se = float(bse[i])
        z = coef / se if np.isfinite(se) and se > 0 else float("nan")
        p = float(pvalues[i])
        low, high = float(conf[i, 0]), float(conf[i, 1])
        rows.append([
            coef,
            se,
            z,
            p,
            low,
            high,
            float(np.exp(coef)),
            float(np.exp(low)),
            float(np.exp(high)),
        ])
    return rows

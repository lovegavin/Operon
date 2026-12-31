"""Shared helpers for 0.33 method-comparison regressions."""
from __future__ import annotations

import numpy as np

from src.core import StepError
from ._agreement32_common import paired_columns


def passing_bablok(x: np.ndarray, y: np.ndarray):
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if np.any(x < 0) or np.any(y < 0):
        raise StepError("passing_bablok: method values must be non-negative")

    # Kendall's sign selects the direction. Coincident points contribute no
    # slope, while vertical lines occupy the high end in the oriented order.
    slopes = []
    vertical = 0
    for i in range(x.size - 1):
        dx = x[i + 1:] - x[i]
        dy = y[i + 1:] - y[i]
        keep = dx != 0
        vertical += np.count_nonzero(~keep & (dy != 0))
        slopes.append(dy[keep] / dx[keep])
    if not slopes or not any(v.size for v in slopes):
        raise StepError("passing_bablok: no usable pairs with distinct method_a values")
    slopes = np.concatenate(slopes)
    if not np.isfinite(slopes).all():
        raise StepError("passing_bablok: nonfinite pairwise slopes")
    direction = 1 if np.count_nonzero(slopes > 0) >= np.count_nonzero(slopes < 0) else -1
    slopes *= direction
    slopes = slopes[slopes != -1]
    # Passing and Bablok (1983), arithmetic mean of central slopes, as in
    # mcr::mcreg(method.reg="PaBa", slope.measure="tangent").
    offset = np.count_nonzero(slopes < -1)
    count = len(slopes) + vertical
    lower = (count - 1) // 2 + offset
    upper = count // 2 + offset
    if count == 0 or upper >= len(slopes):
        raise StepError("passing_bablok: no finite central slope")
    slopes.partition((lower, upper))
    slope = float(direction * (slopes[lower] / 2 + slopes[upper] / 2))
    intercept = float(np.median(y - slope * x))
    if not np.isfinite(intercept):
        raise StepError("passing_bablok: nonfinite intercept")
    return slope, intercept, int(x.size)


def deming(x: np.ndarray, y: np.ndarray, error_ratio: float):
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if x.size < 3:
        raise StepError("deming_regression: need at least three complete pairs")
    if not np.isfinite(error_ratio) or error_ratio <= 0:
        raise StepError("deming_regression: error_ratio must be positive")
    # A common unit change must leave the slope unchanged.
    xmean, ymean = x.mean(), y.mean()
    dx, dy = x - xmean, y - ymean
    scale = max(np.max(np.abs(dx)), np.max(np.abs(dy)))
    if scale == 0 or not np.isfinite(scale):
        raise StepError("deming_regression: both methods must vary on a finite scale")
    dx, dy = dx / scale, dy / scale
    sxx, syy, sxy = np.mean(dx*dx), np.mean(dy*dy), np.mean(dx*dy)
    if sxx == 0 or syy == 0:
        raise StepError("deming_regression: both methods must vary")
    if sxy == 0:
        raise StepError("deming_regression: covariance is zero")
    # error_ratio is Var(error_y)/Var(error_x). Rationalize the root
    # when the usual numerator would subtract almost equal magnitudes.
    delta = syy - error_ratio * sxx
    root = np.hypot(delta, 2 * np.sqrt(error_ratio) * sxy)
    if delta < 0:
        slope = sxy / ((root/2 - delta/2) / error_ratio)
    else:
        slope = (root/2 + delta/2) / sxy
    intercept = float(ymean - slope * xmean)
    if not np.isfinite([slope, intercept]).all():
        raise StepError("deming_regression: nonfinite coefficients")
    return float(slope), intercept, int(x.size)


def method_pairs(form, sample_dim: str, feature_dim: str, method_a: str, method_b: str, label: str):
    if method_a == method_b:
        raise StepError(f"{label}: method_a and method_b must differ")
    return paired_columns(form, sample_dim, feature_dim, method_a, method_b, label)

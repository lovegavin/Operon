"""Shared matrix helpers for multivariate reliability operators."""
from __future__ import annotations

import numpy as np

from src.core import StepError

from ._stats21_common import numeric_column, table_frame


def frame_matrix(
    form,
    sample_dim: str,
    feature_dim: str,
    label: str,
    columns: list[str] | None = None,
):
    """Decode a table into sample labels and a numeric matrix."""
    frame = table_frame(form, sample_dim, feature_dim, label)
    if columns:
        if len(set(columns)) != len(columns):
            raise StepError(f"{label}: duplicate feature selection")
        missing = [name for name in columns if name not in frame.columns]
        if missing:
            raise StepError(f"{label}: columns not found: {missing}")
        names = [str(name) for name in columns]
    else:
        names = [name for name in frame.columns if name != "__sample__"]
    if len(names) < 1:
        raise StepError(f"{label}: at least one feature column is required")
    matrix = np.column_stack(
        [numeric_column(frame, name, label) for name in names]
    )
    samples = [str(value) for value in frame["__sample__"].tolist()]
    return samples, names, matrix.astype(np.float64, copy=False)


def aligned_matrices(
    form_a,
    form_b,
    sample_dim: str,
    feature_a: str,
    feature_b: str,
    label: str,
):
    """Align and center complete, column-scaled rows for canonical correlation."""
    samples_a, names_a, matrix_a = frame_matrix(
        form_a, sample_dim, feature_a, label
    )
    samples_b, names_b, matrix_b = frame_matrix(
        form_b, sample_dim, feature_b, label
    )
    b_map = {name: index for index, name in enumerate(samples_b)}
    keep = [index for index, name in enumerate(samples_a) if name in b_map]
    if len(keep) < 3:
        raise StepError(f"{label}: fewer than three shared samples")
    X = matrix_a[keep]
    Y = matrix_b[[b_map[samples_a[index]] for index in keep]]
    valid = np.isfinite(X).all(axis=1) & np.isfinite(Y).all(axis=1)
    X = X[valid]
    Y = Y[valid]
    if X.shape[0] < 3:
        raise StepError(f"{label}: fewer than three finite shared samples")
    for side, matrix in (("first", X), ("second", Y)):
        if matrix.shape[1] >= matrix.shape[0]:
            raise StepError(f"{label}: need more samples than variables")
        scales = np.max(np.abs(matrix), axis=0)
        matrix /= np.where(scales > 0, scales, 1.)
        matrix -= matrix.mean(axis=0)
        if np.linalg.matrix_rank(matrix) < matrix.shape[1]:
            raise StepError(f"{label}: centered {side} matrix is rank deficient")
    return names_a, names_b, X, Y

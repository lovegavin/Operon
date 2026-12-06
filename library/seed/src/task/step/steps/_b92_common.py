"""Shared helpers for the b92 causal-forest operators."""

from __future__ import annotations

import numpy as np

from src.core import Form


def matrix(form):
    return np.asarray(form.data, dtype=float)


def row_names(form):
    spec = form.labels.get(form.dims[0], {})
    if isinstance(spec, dict) and spec:
        ordered = sorted(spec.items(), key=lambda item: item[1])
        return [str(name) for name, _ in ordered]
    return [str(i) for i in range(form.data.shape[0])]


def column(form, name, dim=None):
    axis = dim or form.dims[1]
    spec = form.labels.get(axis, {})
    idx = spec[name] if isinstance(spec, dict) and name in spec else None
    if idx is None:
        raise ValueError(f"missing column {name!r} on dim {axis!r}")
    return np.asarray(form.data[:, idx], dtype=float)


def table(names, values, columns):
    if len(names) == 1:
        names = [names[0], "statistic"]
    cols = list(columns)
    data = np.column_stack([np.asarray(values[c], dtype=float) for c in cols])
    return Form(
        dims=[names[0], names[1]],
        data=np.round(data, 6),
        labels={names[0]: {names[0]: 0}, names[1]: {c: i for i, c in enumerate(cols)}},
    )


def design(form, drop, outcome=None, treatment=None):
    """Build the covariate matrix, removing leaked copies of ``y`` and ``t``.

    Column selection follows three explicit rules:

    1. columns named in ``drop`` are removed by name (the declared outcome and
       treatment columns);
    2. any remaining column that is elementwise identical to ``outcome`` or
       ``treatment`` (exact float equality, NaN equal to NaN) is removed as a
       duplicate copy, which is how a table that carries both ``re78`` and an
       ``outcome`` alias leaks the dependent variable into the design;
    3. every other column is a covariate.

    Rule 2 matters: a duplicated outcome column makes the nuisance regression
    fit the outcome exactly (R^2 = 1, residual sd near 1e-12), so every residual
    is numerically zero and the forest reports ATE/CATE = 0.

    Returns ``(matrix, kept_names, dropped_names)`` where ``dropped_names``
    lists only the duplicate copies removed by rule 2.
    """
    spec = form.labels.get(form.dims[1], {})
    if not isinstance(spec, dict) or not spec:
        raise ValueError("input table needs named columns")
    guards = [np.asarray(vector, dtype=float) for vector in (outcome, treatment)
              if vector is not None and np.asarray(vector).size]
    keep = []
    dropped = []
    for name in sorted(spec, key=lambda item: spec[item]):
        if name in drop:
            continue
        values = np.asarray(form.data[:, spec[name]], dtype=float)
        if any(values.shape == guard.shape and np.array_equal(values, guard, equal_nan=True)
               for guard in guards):
            dropped.append(name)
            continue
        keep.append(name)
    if not keep:
        raise ValueError(
            "no covariates left after removing the outcome/treatment columns; "
            "provide at least one covariate column"
        )
    return (np.column_stack([np.asarray(form.data[:, spec[name]], dtype=float) for name in keep]),
            keep, dropped)


def residual_sd(x, y):
    """In-sample residual standard deviation of an OLS fit of ``y`` on ``x``."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    design_matrix = np.column_stack([np.ones(x.shape[0]), x])
    coef, *_ = np.linalg.lstsq(design_matrix, y, rcond=None)
    residual = y - design_matrix @ coef
    return float(np.std(residual, ddof=1)) if residual.size > 1 else 0.0


def forest_kwargs(params):
    """Keyword arguments the three causal-forest operators share."""
    kwargs = {
        "discrete_treatment": True,
        "n_estimators": int(params["n_estimators"]),
        "min_samples_leaf": int(params["min_samples_leaf"]),
        "random_state": int(params["seed"]),
        "cv": 2,
    }
    max_depth = params.get("max_depth")
    if max_depth is not None:
        kwargs["max_depth"] = int(max_depth)
    return kwargs

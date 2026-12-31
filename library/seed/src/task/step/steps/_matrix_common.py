"""Small shared helpers for projection and group-test operators."""
from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from ._ext_common import group_values


def _rows(form: Form, sample_dim: str, feature_dim: str):
    if form.data.ndim != 2:
        raise StepError(f"expected a 2D form, got ndim={form.data.ndim}")
    if sample_dim == feature_dim or sample_dim not in form.dims or feature_dim not in form.dims:
        raise StepError(
            f"expected dims {sample_dim!r} and {feature_dim!r}, got {form.dims}"
        )
    axis = form.dims.index(sample_dim)
    X = np.moveaxis(numeric_values(form), axis, 0)
    if X.shape[0] < 2 or X.shape[1] < 1:
        raise StepError("need at least two samples and one feature")
    return X, _ordered(form.labels[sample_dim]), _ordered(form.labels[feature_dim])


def numeric_values(form):
    data = np.asarray(form.data, dtype=np.float64)
    missing = form.info.get("missing_code")
    if missing is not None:
        if isinstance(missing, (bool, np.bool_)) or not isinstance(missing, (int, float, np.integer, np.floating)):
            raise StepError("expected a numeric missing marker")
        if np.isfinite(missing):
            data = np.where(data == missing, np.nan, data)
    if np.isinf(data).any():
        raise StepError("expected finite values or missing cells")
    return data


def transform_columns(form, sample_dim, feature_dim):
    data, samples, features = _rows(form, sample_dim, feature_dim)
    if np.isnan(data).all(axis=0).any():
        raise StepError("each feature needs an observed value")
    return data, samples, features


def _impute(X):
    col_mean = np.nanmean(X, axis=0)
    col_mean = np.where(np.isfinite(col_mean), col_mean, 0.0)
    return np.where(np.isfinite(X), X, col_mean)


def matrix(form: Form, sample_dim: str, feature_dim: str):
    X, samples, features = _rows(form, sample_dim, feature_dim)
    return _impute(X), samples, features


def _ordered(labels: dict) -> list[str]:
    return [k for k, _ in sorted(labels.items(), key=lambda kv: kv[1])]


def projection(ctx, out_name: str, X, sample_dim: str, samples, prefix: str):
    data = np.asarray(X, dtype=np.float32)
    ctx[out_name] = Form(
        data=data,
        dims=[sample_dim, "component"],
        labels={
            sample_dim: {name: i for i, name in enumerate(samples)},
            "component": {f"{prefix}{i + 1}": i for i in range(data.shape[1])},
        },
        info={"missing_code": np.nan},
    )


def alternative(params):
    tail = params.get("alternative", "two-sided")
    if tail not in ("two-sided", "less", "greater"):
        raise StepError("alternative must be two-sided, less or greater")
    return tail


def observations(form, sample_dim, feature_dim, minimum):
    X, samples, features = _rows(form, sample_dim, feature_dim)
    if (np.isfinite(X).sum(axis=0) < minimum).any():
        raise StepError(f"need at least {minimum} finite observations per feature and no infinities")
    if (np.nanmax(X, axis=0) == np.nanmin(X, axis=0)).any():
        raise StepError("constant feature has no sample variation")
    return X, samples, features


def observed_groups(form, meta, sample_dim, feature_dim, group_dim, group_label):
    return grouped(form, meta, sample_dim, feature_dim, group_dim, group_label, impute=False)


def observed_feature(columns, index, *, paired=False):
    values = [block[:, index] for block in columns]
    if paired:
        if len({len(v) for v in values}) != 1:
            raise StepError("requires equal paired group sizes")
        keep = np.isfinite(values).all(axis=0)
        values = [v[keep] for v in values]
    else:
        values = [v[np.isfinite(v)] for v in values]
    if min(map(len, values)) < 2:
        raise StepError("need at least two observed values per group after missing-value removal")
    return values


def grouped(form, meta, sample_dim, feature_dim, group_dim, group_label, *, impute=True):
    X, samples, features = _rows(form, sample_dim, feature_dim)
    meta_samples, values = group_values(meta, group_dim, group_label)
    shared = set(samples).intersection(meta_samples)
    if len(shared) < 4:
        raise StepError(f"only {len(shared)} shared samples between data and metadata")
    levels, assignments = {}, {}
    for name, value in zip(meta_samples, values, strict=True):
        if name not in shared:
            continue
        if value is None or (isinstance(value, (int, float, np.number)) and not np.isfinite(value)):
            raise StepError("missing or nonfinite group label")
        assignments[name] = levels.setdefault(str(value), len(levels))
    keep = [i for i, name in enumerate(samples) if name in shared]
    X = X[keep]
    if np.isnan(X).all(axis=0).any():
        raise StepError("group contrasts need finite observations in each aligned feature")
    if impute:
        X = _impute(X)
    codes = np.asarray([assignments[samples[i]] for i in keep])
    groups = list(range(len(levels)))
    if len(groups) < 2:
        raise StepError("need at least two groups")
    columns = []
    for g in groups:
        mask = codes == g
        if int(mask.sum()) < 2:
            raise StepError(f"group {g} has fewer than two samples")
        columns.append(X[mask])
    return columns, features, groups

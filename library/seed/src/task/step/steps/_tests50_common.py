"""Shared alignment helpers for the 0.50 group tests."""
from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from ._ext_common import labels_in_order, require_dims
from ._observed_values import missing_mask, observed_matrix


def expression_matrix(form: Form, sample_dim: str, feature_dim: str):
    """Return [sample, feature] values without imputing missing cells."""
    values = observed_matrix(form, sample_dim, feature_dim, "expression")
    return values, labels_in_order(form, sample_dim), labels_in_order(form, feature_dim)


def _group_name(value, encoder):
    if encoder is not None:
        if (not isinstance(value, (int, float, np.integer, np.floating))
                or not np.isfinite(value) or int(value) != value
                or int(value) not in getattr(encoder, "inverse", {})):
            raise StepError(f"metadata: invalid group code {value!r}")
        value = encoder.inverse[int(value)]
    if (value is None or isinstance(value, (float, np.floating)) and not np.isfinite(value)
            or not str(value).strip()):
        raise StepError("metadata: missing group label")
    return str(value)


def _group_lookup(meta, axis, field):
    meta.validate()
    require_dims(meta, axis, label="metadata")
    if "missing_code" not in meta.info:
        raise StepError("metadata: numeric input requires info.missing_code")
    mask = missing_mask(meta.data, meta.info)
    other = next(dim for dim in meta.dims if dim != axis)
    encoders = meta.info.get("encoders", {})
    names = None
    if field in meta.labels[other]:
        pos = meta.labels[other][field]
        column_axis = meta.axis(other)
        if np.take(mask, pos, axis=column_axis).any():
            raise StepError("metadata: missing group label")
        # Keep integer group IDs in their native representation, even above 2**53.
        values = np.take(meta.data, pos, axis=column_axis)
        encoder = encoders.get(other, {}).get(field)
        names = [_group_name(v, encoder) for v in values]
    if field in meta.axis_info.get(axis, []):
        encoder = encoders.get(axis, {}).get(field)
        annotation = [_group_name(v, encoder) for v in meta.info[field]]
        if names is not None and annotation != names:
            raise StepError("metadata: group column and axis annotation disagree")
        names = annotation
    if names is None:
        raise StepError(f"metadata: group column {field!r} not found")
    return dict(zip(labels_in_order(meta, axis), names, strict=True))


def grouped_expression(
    expression: Form,
    meta: Form,
    sample_dim: str,
    feature_dim: str,
    group_dim: str,
    group_label: str,
):
    """Align an expression table with one group value per sample."""
    X, samples, features = expression_matrix(expression, sample_dim, feature_dim)
    lookup = _group_lookup(meta, group_dim, group_label)
    keep = [i for i, sample in enumerate(samples) if sample in lookup]
    if len(keep) < 4:
        raise StepError(f"only {len(keep)} shared samples between expression and metadata")
    X = X[keep]
    kept = [samples[i] for i in keep]
    groups = [lookup[sample] for sample in kept]
    labels = sorted(set(groups))
    if len(labels) < 2:
        raise StepError("need at least two groups")
    for label in labels:
        if groups.count(label) < 2:
            raise StepError(f"group {label!r} has fewer than two samples")
    return X, features, kept, groups, labels

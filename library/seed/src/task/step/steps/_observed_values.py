"""Numeric source adapters. See docs/protocol/form-info.md for the wire format."""

import numpy as np

from src.core import StepError


def missing_mask(data, info):
    if data.dtype.kind not in "iuf" or np.isinf(data).any():
        raise StepError("expected finite real numbers or missing cells")
    mask = np.isnan(data)
    marker = info.get("missing_code")
    if marker is not None:
        if (isinstance(marker, (bool, np.bool_)) or not isinstance(marker, (int, float, np.integer, np.floating))
                or np.isinf(marker)):
            raise StepError("expected a finite numeric missing_code or null")
        if not np.isnan(marker):
            mask |= data == marker
    return mask


def observed_matrix(form, first, second, label):
    if first == second or form.data.ndim != 2 or first not in form.dims or second not in form.dims:
        raise StepError(f"{label}: dims {first!r} and {second!r} not in distinct axes of {form.dims}")
    if "missing_code" not in form.info:
        raise StepError(f"{label}: numeric input requires info.missing_code")
    return np.moveaxis(observed_data(form), form.dims.index(first), 0)


def observed_data(form):
    form.validate()
    mask = missing_mask(form.data, form.info)
    return np.where(mask, np.nan, form.data.astype(np.float64, copy=False))

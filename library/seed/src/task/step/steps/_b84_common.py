"""Shared helpers for the b84 image-analysis batch."""

from __future__ import annotations

import numpy as np


def matrix(form):
    return np.asarray(form.data, dtype=float)


def image_matrix(form, params, *, row_first=False):
    from src.core import StepError
    from ._observed_values import observed_data

    data = observed_data(form)
    if data.ndim != 2 or not data.size:
        raise StepError("expected a nonempty matrix with two image axes")
    row = params.get("row_dim", form.dims[0])
    field = params.get("field_dim", form.dims[1])
    if row == field or row not in form.dims or field not in form.dims:
        raise StepError("expected distinct row and field axes present in the image")
    return data.T if row_first and form.dims[1] == row else data


def row_names(form):
    labels = form.labels.get(form.dims[0], {})
    if isinstance(labels, dict) and labels:
        return [str(k) for k in sorted(labels, key=labels.get)]
    return [str(i) for i in range(form.data.shape[0])]


def derived_image(form, pixels):
    from copy import deepcopy
    from src.core import Form
    from src.core.forms.metadata import project_metadata

    info, axes = project_metadata(form, derived=True)
    info["missing_code"] = np.nan
    return Form(pixels, list(form.dims), deepcopy(form.labels), info=deepcopy(info), axis_info=axes)

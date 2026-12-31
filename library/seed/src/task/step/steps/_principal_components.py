"""Shared numerical implementation for the two legacy PCA entries."""

import numpy as np

from src.core import StepError
from ._observed_values import observed_data


def decompose(form, sample_dim, feature_dim, requested, scale):
    if (form.data.ndim != 2 or sample_dim == feature_dim or sample_dim not in form.dims
            or feature_dim not in form.dims):
        raise StepError("PCA requires distinct sample and feature axes on a matrix")
    if isinstance(requested, bool) or not isinstance(requested, (int, np.integer)) or requested < 1:
        raise StepError("n_components must be a positive integer")
    if not isinstance(scale, bool):
        raise StepError("scale must be boolean")
    x = np.moveaxis(observed_data(form), form.dims.index(sample_dim), 0)
    if x.shape[0] < 2 or x.shape[1] < 1:
        raise StepError("PCA needs at least two samples and one feature")
    if np.isnan(x).all(axis=0).any():
        raise StepError("PCA needs observed values for each feature")
    varying = np.nanmin(x, axis=0) != np.nanmax(x, axis=0)
    if not varying.any():
        raise StepError("PCA requires nonzero variation")

    # Scale before taking moments to keep the standardized problem invariant to units.
    if scale:
        magnitude = np.nanmax(np.abs(x), axis=0)
        x = x / np.where(magnitude > 0, magnitude, 1.)
    centered = x - np.nanmean(x, axis=0)
    centered[:, ~varying] = 0.
    if scale:
        sd = np.sqrt(np.nanmean(centered**2, axis=0))
        if np.any(sd[varying] == 0):
            raise StepError("PCA cannot resolve feature variation")
        centered /= np.where(varying, sd, 1.)
    centered[np.isnan(x)] = 0.
    if not np.isfinite(centered).all():
        raise StepError("PCA centering exceeds the finite range")
    u, s, vt = np.linalg.svd(centered, full_matrices=False)
    if not np.isfinite(s).all() or s[0] <= 0:
        raise StepError("PCA requires finite positive variance")
    k = min(int(requested), len(s))
    weights = (s / s[0]) ** 2
    return u[:, :k], s[:k], vt[:k], weights[:k] / weights.sum()

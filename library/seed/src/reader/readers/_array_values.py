"""Numeric array conversion for the source readers. See docs/protocol/form-info.md."""

import numpy as np

from src.core import ReaderError
from src.core.numeric import compact_numeric


def require_axes(dims, label):
    if (not isinstance(dims, (list, tuple)) or len(dims) != 2
            or not all(isinstance(dim, str) and dim for dim in dims) or dims[0] == dims[1]):
        raise ReaderError(f"{label} reader requires two distinct nonempty dims, got {dims!r}")


def numeric_matrix(values, label):
    if values.ndim != 2:
        raise ReaderError(f"{label} reader: expected a 2D array, got shape {values.shape}")
    if not values.size:
        raise ReaderError(f"{label} reader: dataset is empty")
    if values.dtype.kind not in "iuf" or np.isinf(values).any():
        raise ReaderError(f"{label} reader: expected real numeric values or missing cells")
    # Test integer precision in the original dtype. A comparison after automatic
    # promotion to float can miss a rounded 64-bit integer.
    if values.dtype.itemsize >= 8 and values.dtype != np.dtype("float64"):
        with np.errstate(invalid="ignore", over="ignore"):
            restored = values.astype(np.float64).astype(values.dtype)
        if not np.array_equal(restored, values, equal_nan=True):
            raise ReaderError(f"{label} reader: values cannot be represented exactly in float64")
    return compact_numeric(values)

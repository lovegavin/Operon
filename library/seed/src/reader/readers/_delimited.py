"""Decode text fields before numeric conversion. See docs/protocol/operator.md."""

from decimal import Decimal
import math

import numpy as np
import pandas as pd

from src.core import ReaderError


_MISSING = {"", "NA", "N/A", "NaN", "nan", "-NaN", "-nan", "NULL", "null", "None", "<NA>",
            "n/a", "#NA", "#N/A", "#N/A N/A", "1.#IND", "-1.#IND", "1.#QNAN", "-1.#QNAN"}


def read_fields(path, sep, has_header):
    # Reading the header as data keeps duplicate names and short records detectable.
    try:
        table = pd.read_csv(path, sep=sep, header=None, engine="python", dtype=str, keep_default_na=False)
    except (pd.errors.EmptyDataError, pd.errors.ParserError) as exc:
        raise ReaderError(f"Invalid delimited table: {exc}") from exc
    if table.isna().any().any():
        raise ReaderError("Short record in delimited table")
    if has_header:
        names = table.iloc[0].tolist()
        if any(not name.strip() for name in names):
            raise ReaderError("Empty column name in header")
        table = table.iloc[1:]
        table.columns = names
    return table


def row_labels(values):
    if any(not label.strip() for label in values):
        raise ReaderError("Empty row identifier")
    result = {label: i for i, label in enumerate(values)}
    if len(result) != len(values):
        raise ReaderError("Duplicate row identifier")
    return result


def numeric_values(column):
    try:
        numbers = np.array([np.nan if v in _MISSING else float(v) for v in column], dtype=np.float64)
    except ValueError:
        return None
    for raw, value in zip(column, numbers, strict=True):
        if raw in _MISSING:
            continue
        if not math.isfinite(value):
            raise ReaderError("Nonfinite numeric value")
        if abs(value) >= 2**53:
            decimal = Decimal(raw)
            if decimal == decimal.to_integral_value() and decimal != int(value):
                raise ReaderError("Integer cannot be represented exactly in float64")
    return numbers

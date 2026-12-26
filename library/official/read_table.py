"""Project rectangular tabular input to a labeled numeric matrix and sample annotations."""

import csv
from decimal import Decimal, InvalidOperation
import io
from itertools import chain
import json
import math
import re
from sys import float_info


PARAMETERS = {
    "format": {"type": "string", "required": True},
    "column_names": {"type": "string", "required": False},
    "columns": {"type": "string", "required": False},
    "info_columns": {"type": "string", "required": False},
    "representation": {"type": "string", "required": False},
}
OUTPUTS = {"form": "form"}


def _unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON column")
    return fields


def _nonfinite(token):
    raise ValueError(f"Non-finite JSON number: {token}")


def _selection(value):
    rows = csv.reader(io.StringIO(value.strip(), newline=""), skipinitialspace=True, strict=True)
    fields = next(rows, [])
    if not fields or next(rows, None) is not None:
        raise ValueError("Expected one CSV record of column names")
    return [field.strip() for field in fields]


def _records(text, kind, column_names):
    if column_names is not None and kind not in ("csv_no_header", "tsv_no_header"):
        raise ValueError("Use column_names only for csv_no_header or tsv_no_header")
    if kind == "json":
        # Defer conversion until column selection: int("-0") loses its sign and
        # float("1e-500") loses even the distinction between zero and nonzero.
        obj = json.loads(text, object_pairs_hook=_unique, parse_int=str, parse_float=str,
                         parse_constant=_nonfinite)
        if isinstance(obj, dict) and obj and all(isinstance(values, list) for values in obj.values()):
            return list(obj), zip(*obj.values(), strict=True)
        if isinstance(obj, list) and obj and isinstance(obj[0], dict):
            names = list(obj[0])
            if all(isinstance(row, dict) and row.keys() == obj[0].keys() for row in obj):
                return names, ([row[k] for k in names] for row in obj)
        raise ValueError("Expected records or columns with identical fields and lengths")
    if kind not in ("csv_header", "csv_no_header", "tsv_header", "tsv_no_header"):
        raise ValueError("Choose a format: csv_header, csv_no_header, tsv_header, tsv_no_header or json")
    rows = csv.reader(io.StringIO(text, newline=""), delimiter="," if kind.startswith("csv") else "\t",
                      strict=True)
    first = next(rows, [])
    if kind.endswith("_no_header"):
        header = (_selection(column_names) if column_names is not None
                  else [f"column_{i + 1}" for i in range(len(first))])
        return header, chain((first,), rows)
    return first, rows


def _fields(value, available):
    result = _selection(value)
    if len(set(result)) != len(result) or not set(result) <= available:
        raise ValueError("Select distinct columns present in the table")
    return result


def _number(cell, *, explicit):
    if cell is None or cell == "":
        return None
    if not isinstance(cell, str):
        raise ValueError("Expected a numeric cell or null")
    try:
        value = float(cell)
    except ValueError as exc:
        raise ValueError("Use numeric data or select non-numeric columns in info_columns") from exc
    if not math.isfinite(value):
        raise ValueError("Expected finite numeric data")
    if value.is_integer():
        try:
            exact = Decimal(cell)
        except InvalidOperation as exc:
            raise ValueError("Number outside the supported range") from exc
        if exact != Decimal.from_float(value):
            # Explicit measurements can contain exact integers from Form writers.
            # Keep the existing float representation for -0 and exact binary64 values.
            if explicit and re.fullmatch(r"[+-]?[0-9]+", cell.strip()):
                if exact.copy_abs() > Decimal.from_float(float_info.max):
                    raise ValueError("Expected finite numeric data")
                return int(exact)
            # Preserve binary64 round trips written in scientific notation.
            if "e" not in cell.lower() or exact != Decimal(str(value)):
                raise ValueError("Precision loss in numeric column; use info_columns for identifiers")
    return value


def run(inputs, params):
    text = inputs["text"].removeprefix("\ufeff")
    counts = "representation" in params
    if counts and params["representation"] != "counts":
        raise ValueError("Omit representation for unknown values or confirm source counts with representation=counts")
    # The CSV parser has a process-wide field limit. This worker parses one
    # input at a time. Keep the bound in place until lazy row iteration ends.
    previous_limit = csv.field_size_limit()
    expand = params.get("format", "").lower() != "json" and len(text) > previous_limit
    if expand:
        csv.field_size_limit(len(text))
    try:
        header, rows = _records(text, params.get("format", "").lower(), params.get("column_names"))
        if (not header or len(set(header)) != len(header)
                or any(not name.strip() or name != name.strip() for name in header)):
            raise ValueError("Expected distinct nonempty column names without surrounding whitespace")
        available = set(header)
        fields = _fields(params["info_columns"], available) if "info_columns" in params else []
        names = (_fields(params["columns"], available) if "columns" in params
                 else [key for key in header if key not in fields])
        reserved = {"missing_code", "encoders", "representation", "ploidy", "alphabet",
                    "transform", "lower", "upper", "normal_score", "method"}
        if not names or set(names) & set(fields) or reserved & set(fields):
            raise ValueError("Expected numeric columns and separate, non-reserved annotation names")
        index = {name: pos for pos, name in enumerate(header)}
        info = {field: [] for field in fields}
        data = []
        # Do not guess whether "001" and "1" are distinct group keys or the same
        # measurement. Explicit numeric selections opt into numeric conversion.
        spellings = {} if "columns" not in params else None
        for row in rows:
            if len(row) != len(header):
                raise ValueError("Unexpected number of columns")
            if len(data) >= 50000 or (len(data) + 1) * len(header) > 200000:
                raise ValueError("Input exceeds the tabular Form size limit")
            values = []
            for name in names:
                cell = row[index[name]]
                value = _number(cell, explicit=spellings is None)
                if counts and value is not None and (value < 0 or int(value) != value or Decimal(cell) != value):
                    raise ValueError(f"Expected nonnegative integer source counts in column {name!r}")
                # An exact integer in binary64 can have a shorter, different
                # decimal spelling in JSON. Keep confirmed counts exact there too.
                if counts and type(value) is float and value >= 2**53 and Decimal(str(value)) != value:
                    value = int(value)
                if spellings is not None and value is not None:
                    previous = spellings.setdefault((name, value), cell)
                    if (previous != cell or "_" in cell or not cell.strip().isascii()
                            or re.match(r"^[+-]?0[0-9]", cell.strip())):
                        raise ValueError(f"Ambiguous column {name!r}. For identifiers or groups use "
                                         "info_columns. For measurements explicitly select columns.")
                values.append(value)
            data.append(values)
            for field in fields:
                cell = row[index[field]]
                if cell is not None and not isinstance(cell, str):
                    raise ValueError("Expected scalar annotations")
                info[field].append("" if cell is None else cell)
    except csv.Error as exc:
        raise ValueError("Invalid delimited input") from exc
    finally:
        if expand:
            csv.field_size_limit(previous_limit)
    if not data:
        raise ValueError("Table has no observations")
    if counts:
        info["representation"] = "counts"
    return {"form": {"dims": ["sample", "feature"], "data": data,
                     "labels": {"sample": {str(i): i for i in range(len(data))},
                                "feature": {key: i for i, key in enumerate(names)}},
                     "info": {"missing_code": None, **info},
                     "axis_info": {"sample": fields} if fields else {}}}

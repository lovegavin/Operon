"""Project rectangular tabular input to a labeled numeric matrix and sample annotations."""

import csv
import io
import json
import math


PARAMETERS = {
    "format": {"type": "string", "required": False},
    "columns": {"type": "string", "required": False},
    "info_columns": {"type": "string", "required": False},
}
OUTPUTS = {"form": "form"}


def _unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON column")
    return fields


def _records(text, kind):
    if kind == "json":
        obj = json.loads(text, object_pairs_hook=_unique)
        if isinstance(obj, dict) and obj and all(isinstance(values, list) for values in obj.values()):
            return list(obj), zip(*obj.values(), strict=True)
        if isinstance(obj, list) and obj and isinstance(obj[0], dict):
            names = list(obj[0])
            if all(isinstance(row, dict) and row.keys() == obj[0].keys() for row in obj):
                return names, ([row[k] for k in names] for row in obj)
        raise ValueError("Expected records or columns with identical fields and lengths")
    if kind not in ("csv", "tsv"):
        raise ValueError("format must be csv, tsv or json")
    rows = csv.reader(io.StringIO(text, newline=""), delimiter="," if kind == "csv" else "\t", strict=True)
    return next(rows, []), rows


def _fields(value, available):
    result = [item.strip() for item in value.split(",")]
    if len(set(result)) != len(result) or not set(result) <= available:
        raise ValueError("Select distinct columns present in the table")
    return result


def _number(cell):
    if cell is None or cell == "":
        return None
    if type(cell) in (int, float, str):
        try:
            value = float(cell)
            if math.isfinite(value):
                return value
        except (OverflowError, ValueError):
            pass
    raise ValueError("Use finite numeric data, or select non-numeric columns in info_columns")


def run(inputs, params):
    text = inputs["text"].removeprefix("\ufeff")
    try:
        header, rows = _records(text, params.get("format", "csv").lower())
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
        for row in rows:
            if len(row) != len(header):
                raise ValueError("Unexpected number of columns")
            if len(data) >= 50000 or (len(data) + 1) * len(header) > 200000:
                raise ValueError("Input exceeds the tabular Form size limit")
            data.append([_number(row[index[name]]) for name in names])
            for field in fields:
                cell = row[index[field]]
                if type(cell) not in (int, float, str, type(None)) or (type(cell) is float and not math.isfinite(cell)):
                    raise ValueError("Expected scalar annotations")
                info[field].append("" if cell is None else str(cell))
    except csv.Error as exc:
        raise ValueError("Invalid delimited input") from exc
    if not data:
        raise ValueError("Table has no observations")
    return {"form": {"dims": ["sample", "feature"], "data": data,
                     "labels": {"sample": {str(i): i for i in range(len(data))},
                                "feature": {key: i for i, key in enumerate(names)}},
                     "info": {"missing_code": None, **info},
                     "axis_info": {"sample": fields} if fields else {}}}

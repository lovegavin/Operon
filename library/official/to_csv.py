"""Return a table of feature values and sample annotations in their declared order."""

import csv
from decimal import Decimal
import io
import math


PARAMETERS = {}
OUTPUTS = {"csv": "text"}


def _measurement(value):
    # Shortest float formatting can round a large integer in decimal even
    # when a binary64 reader would recover the same bits.
    if type(value) is float and abs(value) >= 2**53 and value.is_integer() and Decimal(str(value)) != value:
        return int(value)
    return value


def run(inputs, params):
    form = inputs["form"]
    if not isinstance(form, dict) or form.get("dims") != ["sample", "feature"]:
        raise ValueError("Expected a sample by feature matrix Form")
    data, labels = form.get("data"), form.get("labels")
    axes, info = form.get("axis_info", {}), form.get("info", {})
    if (not isinstance(data, list) or not data or not isinstance(labels, dict) or not isinstance(info, dict)
            or not isinstance(axes, dict) or info.get("missing_code") is not None):
        raise ValueError("Invalid matrix or metadata")
    columns = labels.get("feature")
    if (not isinstance(columns, dict) or not columns or set(columns.values()) != set(range(len(columns)))
            or not all(isinstance(key, str) and key and type(i) is int for key, i in columns.items())):
        raise ValueError("Invalid feature labels")
    fields = axes.get("sample", [])
    if (not isinstance(fields, list) or not all(isinstance(f, str) and f for f in fields)
            or len(fields) != len(set(fields)) or set(fields) & columns.keys()
            or any(not isinstance(info.get(f), list) or len(info[f]) != len(data) for f in fields)):
        raise ValueError("Invalid sample annotations")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    header = [*sorted(columns, key=columns.get), *fields]
    # A literal U+FEFF in the first label must not become a file signature.
    if header[0].startswith("\ufeff"):
        csv.writer(stream, lineterminator="\r\n", quoting=csv.QUOTE_ALL).writerow(header)
    else:
        writer.writerow(header)
    for index, row in enumerate(data):
        if (not isinstance(row, list) or len(row) != len(columns)
                or any(x is not None and (type(x) not in (int, float) or not math.isfinite(x)) for x in row)):
            raise ValueError("Expected rectangular numeric data")
        annotations = [info[field][index] for field in fields]
        if any(type(x) not in (int, float, str, type(None)) for x in annotations):
            raise ValueError("Expected scalar annotations")
        writer.writerow([*map(_measurement, row), *annotations])
    return {"csv": stream.getvalue()}

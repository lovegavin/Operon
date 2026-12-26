"""Summarize finite matrix entries and named axes."""

from math import isqrt
from statistics import mean, pstdev
from sys import float_info


PARAMETERS = {}
OUTPUTS = {"form": "form", "summary": "json"}


def _number(value):
    return type(value) in (int, float) and -float_info.max <= value <= float_info.max


def _matrix(form):
    if not isinstance(form, dict):
        raise ValueError("Expected a numeric matrix Form")
    dims, labels, rows = form.get("dims"), form.get("labels"), form.get("data")
    info, axes = form.get("info", {}), form.get("axis_info", {})
    if (not isinstance(dims, list) or len(dims) != 2 or not all(isinstance(d, str) and d for d in dims)
            or dims[0] == dims[1] or not isinstance(labels, dict) or labels.keys() != set(dims)):
        raise ValueError("Expected two distinct labeled dimensions")
    if (not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]
            or any(not isinstance(row, list) or len(row) != len(rows[0]) for row in rows)):
        raise ValueError("Expected a non-empty rectangular matrix")
    if not isinstance(info, dict) or not isinstance(axes, dict) or not axes.keys() <= set(dims):
        raise ValueError("Invalid Form metadata")
    if info.get("missing_code") is not None or any(x is not None and not _number(x) for row in rows for x in row):
        raise ValueError("Use finite numbers and null for missing values")
    bound = set()
    for dim, size in zip(dims, (len(rows), len(rows[0]))):
        mapping = labels[dim]
        if (not isinstance(mapping, dict) or len(mapping) != size
                or any(type(i) is not int for i in mapping.values()) or set(mapping.values()) != set(range(size))):
            raise ValueError(f"Invalid labels for {dim}")
        fields = axes.get(dim, [])
        if not isinstance(fields, list):
            raise ValueError(f"Invalid axis metadata for {dim}")
        for field in fields:
            if (not isinstance(field, str) or field in bound or not isinstance(info.get(field), list)
                    or len(info[field]) != size or any(isinstance(x, list) for x in info[field])):
                raise ValueError(f"Invalid axis field for {dim}")
            bound.add(field)
    return dims, rows


def _moments(values):
    if not values:
        return None, None
    # statistics accumulates the original integers and floats exactly. Restore
    # whole-number results that cannot be represented by its binary64 return.
    center, spread = mean(values), pstdev(values)
    if abs(center) >= 2**53 or spread >= 2**53:
        # The input denominators are powers of two, so the largest is
        # a common unit for integer arithmetic without rounding any cell.
        unit = max(x.as_integer_ratio()[1] for x in values)
        total = squares = 0
        for x in values:
            n, d = x.as_integer_ratio()
            scaled = n * (unit // d)
            total += scaled
            squares += scaled * scaled
        divisor = unit * len(values)
        whole, remainder = divmod(total, divisor)
        if not remainder and whole != center:
            center = whole
        if spread >= 2**53:
            squared, remainder = divmod(len(values) * squares - total * total, divisor**2)
            root = isqrt(squared)
            if not remainder and root * root == squared and root != spread:
                spread = root
    return center, spread


def run(inputs, params):
    form = inputs["form"]
    dims, rows = _matrix(form)
    values = [x for row in rows for x in row if x is not None]
    center, spread = _moments(values)
    stats = {
        "min": min(values, default=None),
        "max": max(values, default=None),
        "mean": center,
        "std": spread,
        "n_valid": len(values),
        "n_missing": len(rows) * len(rows[0]) - len(values),
    }
    # A one-row matrix can feed any compatible downstream operator, including a CSV writer.
    result = {"dims": ["sample", "feature"], "labels": {"sample": {"global": 0},
              "feature": {key: i for i, key in enumerate(stats)}}, "data": [list(stats.values())],
              "info": {"missing_code": None}, "axis_info": {}}
    return {"form": result, "summary": {"shape": [len(rows), len(rows[0])], "dims": dims, "labels": form["labels"],
                                       "info": form.get("info", {}), "axis_info": form.get("axis_info", {}),
                                       "global": stats}}

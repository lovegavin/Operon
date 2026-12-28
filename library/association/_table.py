"""One two-way frequency table per Form under docs/protocol/{operator,form-info}.md."""

from math import fsum, sqrt


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}


def _table(form, key):
    if not isinstance(form, dict) or form.get("dims") != ["sample", "feature"]:
        raise ValueError("Expected a sample by feature frequency table")
    info, axes = form.get("info"), form.get("axis_info")
    labels, data = form.get("labels"), form.get("data")
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require info.missing_code=null")
    if info.get("representation") != "counts":
        raise ValueError("Confirm raw frequencies with info.representation=counts")
    if info.keys() & {"transform", "ploidy", "alphabet", "method", "normal_score", "lower", "upper"}:
        raise ValueError("Conflicting properties on a frequency table")
    if (not isinstance(data, list) or len(data) < 2 or not isinstance(data[0], list) or len(data[0]) < 2
            or not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()):
        raise ValueError("Expected at least two rows and two columns with axis labels")
    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict) or not encoders.keys() <= labels.keys():
        raise ValueError("Invalid encoding dimensions")
    seen = set()
    for axis, size in (("sample", len(data)), ("feature", len(data[0]))):
        index, fields, codes = labels[axis], axes.get(axis, []), encoders.get(axis, {})
        if (not isinstance(index, dict) or len(index) != size
                or any(not isinstance(k, str) or not k.strip() or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Expected unique labels at every position")
        if not isinstance(fields, list):
            raise ValueError("Expected an annotation list")
        for field in fields:
            if (not isinstance(field, str) or not field.strip() or field in seen
                    or not isinstance(info.get(field), list) or len(info[field]) != size
                    or any(isinstance(x, (dict, list)) for x in info[field])):
                raise ValueError("Invalid axis annotation")
            seen.add(field)
        if not isinstance(codes, dict) or not codes.keys() <= index.keys() | set(fields):
            raise ValueError("Invalid encoding targets")
    if (not isinstance(key, str) or key not in axes.get("sample", [])
            or not all(isinstance(v, str) and v.strip() for v in info[key]) or len(set(info[key])) != len(data)):
        raise ValueError("Bind unique nonempty text row categories to row_key on the sample axis")
    features = labels["feature"]
    if key in encoders.get("sample", {}) or features.keys() & encoders.get("feature", {}).keys():
        raise ValueError("Encoded categories or cell values cannot supply raw counts")
    table = []
    for row in data:
        if (not isinstance(row, list) or len(row) != len(features)
                or any(type(x) not in (int, float) or not 0 <= x < 2**53 or int(x) != x for x in row)):
            raise ValueError("Expected complete rectangular nonnegative integer counts below 2**53")
        table.append([int(x) for x in row])
    rows = [sum(r) for r in table]
    cols = [sum(c) for c in zip(*table)]
    if min(rows) == 0 or min(cols) == 0:
        raise ValueError("Each row and column must have a positive total")
    if sum(rows) >= 2**53:
        raise ValueError("Table total must be below 2**53")
    return table, rows, cols, info[key], sorted(features, key=features.get)


def run(inputs, params):
    data, rows, cols, labels, features = _table(inputs["form"], params["row_key"])
    n = sum(rows)
    value = association(data, rows, cols, n, params)
    out = {"dims": ["sample", "feature"], "labels": {"sample": {"0": 0}, "feature": {METHOD: 0}},
           "data": [[value]], "info": {"missing_code": None}, "axis_info": {}}
    return {"form": out, "summary": {"method": METHOD, "value": value, "n": n, "parameters": params,
                                    "rows": labels, "columns": features, "row_totals": rows, "column_totals": cols}}

"""Paired observations in either orientation under docs/protocol/{operator,form-info}.md."""

from math import fsum, isfinite


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _text(key):
    return isinstance(key, str) and bool(key.strip())


def _numeric(x):
    return x is None or (type(x) is float and isfinite(x)) or (type(x) is int and abs(x) < 2**53)


def _pairs(form, key, outcome, probability):
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "axis_info", "info"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Require a matrix with sample and feature axes")
    data, labels, info, axes = (form[k] for k in ("data", "labels", "info", "axis_info"))
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()):
        raise ValueError("Require valid axes and missing_code=null")
    if info.keys() & _CONFLICTS:
        raise ValueError("Conflicting properties for binary outcomes and probabilities")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)
            or any(not _numeric(v) for row in data for v in row)):
        raise ValueError("Expected a rectangular matrix of finite numbers or null")
    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict) or not encoders.keys() <= labels.keys():
        raise ValueError("Invalid encoder dimensions")
    bound = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
        index, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(fields, list)
                or any(not _text(k) or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid labels or positions")
        for field in fields:
            if (not _text(field) or field in bound or not isinstance(info.get(field), list)
                    or len(info[field]) != size or any(isinstance(v, (list, dict)) for v in info[field])):
                raise ValueError("Invalid axis annotations")
            bound.add(field)
        mapping = encoders.get(dim, {})
        if not isinstance(mapping, dict) or not mapping.keys() <= index.keys() | set(fields):
            raise ValueError("Invalid encoder target")
    if key not in axes.get("sample", []) or key in encoders.get("sample", {}):
        raise ValueError("Select an unencoded sample ID annotation")
    ids = info[key]
    if not all(map(_text, ids)) or len(ids) != len(set(ids)):
        raise ValueError("Require unique nonempty text sample IDs")
    cols = labels["feature"]
    if (outcome == probability or not {outcome, probability} <= cols.keys()
            or {outcome, probability} & encoders.get("feature", {}).keys()):
        raise ValueError("Choose distinct unencoded outcome and probability columns")
    rows = data if form["dims"][0] == "sample" else zip(*data, strict=True)
    keep, excluded = [], []
    for sid, row in zip(ids, rows, strict=True):
        y, p = row[cols[outcome]], row[cols[probability]]
        if y is not None and y not in (0, 1):
            raise ValueError("Outcome must be binary 0 or 1")
        if p is not None and not 0 <= p <= 1:
            raise ValueError("Predicted probability must be in [0, 1]")
        if y is None or p is None:
            excluded.append(sid)
        else:
            keep.append((sid, int(y), float(p)))
    if len(keep) < 4 or len({y for _, y, _ in keep}) != 2:
        raise ValueError("Require at least four complete pairs with both outcome classes")
    return keep, excluded


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys()
            or not isinstance(params, dict) or params.keys() != PARAMETERS.keys()
            or not all(_text(params[k]) for k in ("sample_key", "outcome", "probability"))):
        raise ValueError("Expected the declared Form, parameters and nonempty column names")
    pairs, omitted = _pairs(inputs["form"], params["sample_key"], params["outcome"], params["probability"])
    reports, details = calculate(pairs, params)
    fields = list(reports[0])
    labels = dict(feature={k: i for i, k in enumerate(fields)}, sample={str(i): i for i in range(len(reports))})
    values = [[row[k] for k in fields] for row in reports]
    if not all(isfinite(v) for row in values for v in row):
        raise ValueError("Nonfinite calibration result")
    result = dict(data=values, dims=["sample", "feature"], labels=labels, axis_info={}, info={"missing_code": None})
    summary = dict(parameters=params, n=len(pairs), events=sum(y for _, y, _ in pairs),
                   included_ids=[s for s, _, _ in pairs], excluded_ids=omitted, **details)
    return {"form": result, "summary": summary}

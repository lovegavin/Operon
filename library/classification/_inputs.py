"""Matched binary observations under docs/protocol/{operator,form-info}.md."""

from sys import float_info


OUTPUTS = {"form": "form", "summary": "json"}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def _number(x):
    return type(x) in (int, float) and -float_info.max <= x <= float_info.max


def _integer(x):
    return _number(x) and abs(x) < 2**53 and int(x) == x


def _column(form, key, field, *, target=False):
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "info", "axis_info"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Expected sample and feature axes in either order")
    info, axes, labels, data = (form[k] for k in ("info", "axis_info", "labels", "data"))
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()):
        raise ValueError("Invalid axes or missing marker, require info.missing_code=null")
    if info.keys() & _CONFLICTS:
        raise ValueError("Conflicting value properties for binary labels or numeric scores")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)
            or any(x is not None and not _number(x) for row in data for x in row)):
        raise ValueError("Require a rectangular matrix of finite numbers or null")
    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict) or not encoders.keys() <= labels.keys():
        raise ValueError("Invalid encoder dimensions")
    bound = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
        index, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(fields, list)
                or any(not _text(k) or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError(f"Invalid {dim} labels or positions")
        for name in fields:
            if (not _text(name) or name in bound or not isinstance(info.get(name), list)
                    or len(info[name]) != size or any(isinstance(v, (dict, list)) for v in info[name])):
                raise ValueError(f"Invalid {dim} annotation")
            bound.add(name)
        mapping = encoders.get(dim, {})
        if not isinstance(mapping, dict) or not mapping.keys() <= index.keys() | set(fields):
            raise ValueError("Invalid encoder target")
    if key not in axes.get("sample", []) or key in encoders.get("sample", {}):
        raise ValueError("Select an unencoded sample ID annotation")
    ids = info[key]
    if not all(map(_text, ids)) or len(set(ids)) != len(ids):
        raise ValueError("Require unique nonempty text sample IDs")
    if field not in labels["feature"]:
        raise ValueError(f"Missing feature {field!r}")
    col = labels["feature"][field]
    values = data[col] if form["dims"][0] == "feature" else [row[col] for row in data]
    features = encoders.get("feature", {})
    if target:
        present = [v for v in values if v is not None]
        if not all(map(_integer, present)):
            raise ValueError("Class codes must be integers with absolute value below 2^53")
        if field in features:
            mapping = features[field]
            if (not isinstance(mapping, dict) or not all(map(_text, mapping))
                    or not all(map(_integer, mapping.values())) or len(set(mapping.values())) != len(mapping)
                    or not set(present) <= set(mapping.values())):
                raise ValueError("Expected unambiguous encoding of all observed classes")
            names = {v: k for k, v in mapping.items()}
        else:
            names = {v: str(int(v)) for v in present}
        if len(set(present)) != 2:
            raise ValueError("Require exactly two observed target classes")
        values = [names[v] if v is not None else None for v in values]
    elif field in features:
        raise ValueError("Select an unencoded score column")
    return dict(zip(ids, values, strict=True))


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys()
            or not isinstance(params, dict) or params.keys() != PARAMETERS.keys()
            or any(not (_text(params[k]) if spec["type"] == "string" else _number(params[k]))
                   for k, spec in PARAMETERS.items())):
        raise ValueError("Expected declared Forms and explicit nonempty parameters")
    key, positive = params["sample_key"], params["positive_label"]
    truth = _column(inputs["labels"], key, params["target_label"], target=True)
    scores = [_column(inputs[port], key, params[field]) for port, field in SCORE_COLUMNS]
    shared = [s for s in truth if all(s in column for column in scores)]
    keep = [s for s in shared if truth[s] is not None and all(column[s] is not None for column in scores)]
    if len(keep) < 4:
        raise ValueError("Require at least four complete matched samples")
    classes = sorted({truth[s] for s in keep})
    if len(classes) != 2 or positive not in classes:
        raise ValueError("Require both classes including the specified positive label after matching")
    y = [int(truth[s] == positive) for s in keep]
    values = [[column[s] for s in keep] for column in scores]
    columns, rows, details = calculate(y, *values, params)
    result = dict(dims=["sample", "feature"], data=rows, axis_info={}, info={"missing_code": None},
                  labels=dict(sample={str(i): i for i in range(len(rows))},
                              feature={name: i for i, name in enumerate(columns)}))
    counts = {port: len(form["info"][key]) - len(shared) for port, form in inputs.items()}
    summary = dict(parameters=params, classes=classes, n_samples=len(y), n_pos=sum(y), n_neg=len(y)-sum(y),
                   unmatched_by_port=counts, missing_excluded=len(shared)-len(keep), **details)
    return {"form": result, "summary": summary}

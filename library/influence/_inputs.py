"""Single-matrix OLS diagnostics under docs/protocol/{operator,form-info}.md."""

from math import fsum, isfinite, sqrt


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {"response": {"type": "string", "required": True}, "sample_key": {"type": "string", "required": True}}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return (type(value) is float and isfinite(value)) or (type(value) is int and abs(value) < 2**53)


def _table(form, key, response):
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "axis_info", "info"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Require a sample and feature matrix")
    info, bound, data, labels = (form[k] for k in ("info", "axis_info", "data", "labels"))
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(bound, dict) or not bound.keys() <= labels.keys()):
        raise ValueError("Invalid axes or missing_code marker")
    if info.keys() & _CONFLICTS:
        raise ValueError("Conflicting value properties for quantitative regression")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)
            or any(x is not None and not _number(x) for row in data for x in row)):
        raise ValueError("Require a rectangular matrix of finite numbers or null")
    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict) or not encoders.keys() <= labels.keys():
        raise ValueError("Invalid encoder dimensions")
    seen = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0]))):
        index, fields = labels[dim], bound.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(fields, list)
                or any(not _text(k) or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid labels or positions")
        for name in fields:
            if (not _text(name) or name in seen or not isinstance(info.get(name), list)
                    or len(info[name]) != size or any(isinstance(v, (list, dict)) for v in info[name])):
                raise ValueError("Invalid axis annotations")
            seen.add(name)
        codes = encoders.get(dim, {})
        if not isinstance(codes, dict) or not codes.keys() <= index.keys() | set(fields):
            raise ValueError("Invalid encoder targets")
    if (key not in bound.get("sample", []) or key in encoders.get("sample", {})
            or encoders.get("feature", {}).keys() & labels["feature"].keys()):
        raise ValueError("Require an unencoded sample ID and unencoded numeric columns")
    ids = info[key]
    if not all(_text(v) for v in ids) or len(set(ids)) != len(ids):
        raise ValueError("Require unique nonempty text sample IDs")
    features = labels["feature"]
    if response not in features or len(features) < 2:
        raise ValueError("Choose a response and at least one predictor")
    predictors = [k for k in sorted(features, key=features.get) if k != response]
    samples = sorted(labels["sample"], key=labels["sample"].get)
    rows = data if form["dims"][0] == "sample" else list(zip(*data, strict=True))
    keep = [i for i, row in enumerate(rows) if None not in row]
    if len(keep) <= len(features) + 1:
        raise ValueError("Require positive residual degrees of freedom after deleting one observation")
    columns = [[rows[i][features[name]] for i in keep] for name in [response, *predictors]]
    return (columns, predictors, [samples[i] for i in keep], [ids[i] for i in keep],
            [ids[i] for i, row in enumerate(rows) if None in row])


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or params.keys() != PARAMETERS.keys() or not all(map(_text, params.values()))):
        raise ValueError("Require one Form, a response and a sample key")
    response, key = params["response"], params["sample_key"]
    columns, predictors, samples, ids, omitted = _table(inputs["form"], key, response)
    try:
        fields, rows, aggregate = calculate(columns, predictors)
        if any(not isfinite(x) for row in rows for x in row):
            raise ValueError("Nonfinite diagnostic")
    except (OverflowError, ZeroDivisionError) as exc:
        raise ValueError("Regression outside the numerical range") from exc
    info, axes = {"missing_code": None}, {}
    if aggregate:
        samples = ["fit"]
    else:
        if key in fields:
            raise ValueError("Sample key conflicts with an output column")
        info[key] = ids
        axes["sample"] = [key]
    labels = {dim: {item: i for i, item in enumerate(items)}
              for dim, items in (("sample", samples), ("feature", fields))}
    result = dict(data=rows, dims=["sample", "feature"], labels=labels, info=info, axis_info=axes)
    summary = dict(n=len(ids), p=len(columns), response=response, predictors=predictors,
                   missing_excluded=len(omitted), excluded_ids=omitted)
    return {"form": result, "summary": summary}

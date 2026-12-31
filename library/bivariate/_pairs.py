"""Input checks and summary assembly for docs/protocol/{operator,form-info}.md."""

from math import isfinite


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "x_column": {"type": "string", "required": True},
    "y_column": {"type": "string", "required": True},
    "missing": {"type": "string", "required": True},
}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def _numeric(x):
    return type(x) is float and isfinite(x) or type(x) is int and abs(x) < 2**53


def _pairs(form, params):
    if (not isinstance(form, dict) or form.keys() != {"dims", "labels", "data", "info", "axis_info"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Require a sample by feature Form in either orientation")
    info, bound, labels, data = (form[k] for k in ("info", "axis_info", "labels", "data"))
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require missing_code=null")
    if _CONFLICTS & info.keys():
        raise ValueError("Conflicting value properties on measurement table")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0])
                   or any(x is not None and not _numeric(x) for x in row) for row in data)):
        raise ValueError("Require a rectangular matrix of finite measurements or null")
    codes = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(bound, dict) or not bound.keys() <= labels.keys()
            or not isinstance(codes, dict) or not codes.keys() <= labels.keys()):
        raise ValueError("Invalid axes or encoder bindings")
    used = set()
    for axis, length in zip(form["dims"], (len(data), len(data[0])), strict=True):
        positions, fields = labels[axis], bound.get(axis, [])
        if (not isinstance(positions, dict) or len(positions) != length or not isinstance(fields, list)
                or any(not _text(k) or type(i) is not int for k, i in positions.items())
                or set(positions.values()) != set(range(length))):
            raise ValueError("Labels must identify every axis position once")
        for field in fields:
            if (not _text(field) or field in used or not isinstance(info.get(field), list)
                    or len(info[field]) != length or any(isinstance(x, (list, dict)) for x in info[field])):
                raise ValueError("Invalid axis annotation")
            used.add(field)
        encoding = codes.get(axis, {})
        if not isinstance(encoding, dict) or not encoding.keys() <= positions.keys() | set(fields):
            raise ValueError("Invalid encoder targets")
    key, a, b = (params[k] for k in ("sample_key", "x_column", "y_column"))
    columns = labels["feature"]
    if a == b or not {a, b} <= columns.keys():
        raise ValueError("Select two distinct existing measurements")
    if (key not in bound.get("sample", []) or key in codes.get("sample", {})
            or {a, b} & codes.get("feature", {}).keys()):
        raise ValueError("Require unencoded measurements and an unencoded sample annotation")
    ids = info[key]
    if not all(_text(s) for s in ids) or len(set(ids)) != len(ids):
        raise ValueError("Require unique nonempty sample IDs, including incomplete rows")
    rows = data if form["dims"][0] == "sample" else zip(*data, strict=True)
    x, y, retained, excluded = [], [], [], []
    for name, row in zip(ids, rows, strict=True):
        left, right = row[columns[a]], row[columns[b]]
        if left is None or right is None:
            if params["missing"] == "reject":
                raise ValueError("Incomplete pair in selected columns")
            excluded.append(name)
        else:
            x.append(left)
            y.append(right)
            retained.append(name)
    if len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        raise ValueError("Require at least three complete pairs with both variables nonconstant")
    return x, y, retained, excluded


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys()
            or not isinstance(params, dict) or params.keys() != PARAMETERS.keys()
            or not all(_text(v) for v in params.values()) or params["missing"] not in ("reject", "omit")):
        raise ValueError("Supply the declared inputs, column names and missing policy (reject or omit)")
    x, y, included, excluded = _pairs(inputs["form"], params)
    try:
        estimates = _estimate(x, y)
    except ArithmeticError as error:
        raise ValueError("Estimates outside the numeric range") from error
    if not all(_numeric(v) for v in estimates.values()):
        raise ValueError("Estimates outside the numeric range")
    values = dict(n=len(x), **estimates)
    result = dict(dims=["sample", "feature"], data=[list(values.values())],
                  labels=dict(sample={"0": 0}, feature={k: i for i, k in enumerate(values)}),
                  axis_info={}, info={"missing_code": None})
    return dict(form=result, summary=dict(parameters=params, included_ids=included, excluded_ids=excluded))

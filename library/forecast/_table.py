"""Numeric tables and selected identifiers under docs/protocol/form-info.md."""

from math import isfinite


OUTPUTS = {"form": "form", "summary": "json"}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return (type(value) is float and isfinite(value)) or (type(value) is int and abs(value) < 2**53)


def _table(form, key):
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "axis_info", "info"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Require a sample and feature matrix")
    info, bound, data, labels = (form[k] for k in ("info", "axis_info", "data", "labels"))
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(bound, dict) or not bound.keys() <= labels.keys()):
        raise ValueError("Invalid axes or missing_code marker")
    if info.keys() & _CONFLICTS:
        raise ValueError("Conflicting value properties on numeric inputs")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)
            or any(x is not None and not _number(x) for row in data for x in row)):
        raise ValueError("Require a rectangular matrix of finite numbers or null")
    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict) or not encoders.keys() <= labels.keys():
        raise ValueError("Invalid encoder dimensions")
    seen = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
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
    rows = data if form["dims"][0] == "sample" else list(zip(*data, strict=True))
    return rows, labels["feature"], ids


def _select(table, *names):
    rows, fields, _ = table
    if len(set(names)) != len(names) or not set(names) <= fields.keys():
        raise ValueError("Select distinct existing numeric columns")
    return [[row[fields[k]] for k in names] for row in rows]


def run(inputs, params):
    required = {k for k, v in PARAMETERS.items() if v["required"]}
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or not required <= params.keys() <= PARAMETERS.keys()):
        raise ValueError("Supply the declared inputs and parameters")
    for k, v in params.items():
        kind = PARAMETERS[k]["type"]
        if (kind == "string" and not _text(v) or kind == "number" and not _number(v)
                or kind == "integer" and type(v) is not int):
            raise ValueError("Invalid parameter " + k)
    key = params["sample_key"]
    reserved = _CONFLICTS | {"missing_code", "encoders", "spot", "row", "col", "x", "y", "total"}
    if key in reserved or key in FIELDS:
        raise ValueError("Choose an ID column distinct from reserved and output names")
    tables = {k: _table(f, key) for k, f in inputs.items()}
    try:
        positions, rows, summary = _compute(tables, params)
    except ArithmeticError as exc:
        raise ValueError("Computation outside the numeric range") from exc
    if any(v is not None and not _number(v) for row in rows for v in row):
        raise ValueError("Output outside the numeric range")
    axis = inputs["form"]["labels"]["sample"]
    names = sorted(axis, key=axis.get)
    ids = [tables["form"][2][i] for i in positions]
    labels = dict(sample={names[i]: j for j, i in enumerate(positions)},
                  feature={name: i for i, name in enumerate(FIELDS)})
    result = dict(dims=["sample", "feature"], labels=labels, data=rows,
                  info={"missing_code": None, key: ids}, axis_info={"sample": [key]})
    return dict(form=result, summary=dict(parameters=params, output_ids=ids, **summary))

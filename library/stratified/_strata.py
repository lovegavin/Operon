"""Stratified count Forms under docs/protocol/form-info.md."""

from decimal import Decimal, localcontext
import math


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
_CONFLICTS = {"transform", "lower", "upper", "method", "normal_score", "alphabet", "ploidy"}
_RESERVED = _CONFLICTS | {"missing_code", "encoders", "representation"}


def _text(value):
    return type(value) is str and value.strip() and "\0" not in value and not any(
        0xD800 <= ord(c) <= 0xDFFF for c in value)


def _table(form, params):
    if not isinstance(form, dict) or form.keys() != {"dims", "labels", "data", "info", "axis_info"}:
        raise ValueError("Expected a matrix Form")
    row, col = params.get("stratum_dim", "stratum"), params.get("feature_dim", "feature")
    if not _text(row) or not _text(col) or row == col or form["dims"] not in ([row, col], [col, row]):
        raise ValueError("Select separate stratum and feature dimensions")
    info, labels, axes = form["info"], form["labels"], form["axis_info"]
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or info.get("representation") != "counts" or _CONFLICTS & info.keys()):
        raise ValueError("Confirm raw counts with representation=counts and a null missing marker")
    enc = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {row, col}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(enc, dict) or not enc.keys() <= labels.keys()):
        raise ValueError("Invalid label, annotation or encoder dimensions")
    data = form["data"]
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(r, list) or len(r) != len(data[0]) for r in data)):
        raise ValueError("Require complete rectangular input")
    seen = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
        index, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size
                or any(not _text(k) or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(size)) or not isinstance(fields, list)):
            raise ValueError("Every stratum and cell requires one distinct label")
        for key in fields:
            if (not _text(key) or key in seen or key in _RESERVED
                    or not isinstance(info.get(key), list) or len(info[key]) != size
                    or any(isinstance(v, (dict, list)) for v in info[key])):
                raise ValueError("Invalid or misaligned axis annotation")
            seen.add(key)
        codecs = enc.get(dim, {})
        if not isinstance(codecs, dict) or not codecs.keys() <= set(fields) or codecs.keys() & index.keys():
            raise ValueError("Counts and stratum identifiers cannot be category codes")
        for codec in codecs.values():
            if (not isinstance(codec, dict) or not codec
                    or any(not _text(k) or type(i) is not int for k, i in codec.items())
                    or len(set(codec.values())) != len(codec)):
                raise ValueError("Invalid annotation encoding")
    names = [params.get(key, default) for key, default in _COLUMNS]
    if (not all(_text(x) for x in names) or len(set(names)) != 4
            or labels[col].keys() != set(names) or len(labels[row]) < 2):
        raise ValueError("Select four distinct cells and supply at least two strata")
    rows = data if form["dims"][0] == row else zip(*data, strict=True)
    tables = []
    for record in rows:
        if any(type(x) not in (int, float) or not 0 <= x < 2**53 or int(x) != x for x in record):
            raise ValueError("Each count must be a complete nonnegative integer below 2**53")
        a, b, c, d = (int(record[labels[col][k]]) for k in names)
        if min(a+b, c+d, a+c, b+d) == 0:
            raise ValueError("Require positive row and column margins in every stratum")
        tables.append((a, b, c, d))
    total = sum(map(sum, tables))
    if total >= 2**53:
        raise ValueError("Raw total must be below 2**53")
    return tables, total, names, sorted(labels[row], key=labels[row].get)


def run(inputs, params):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys():
        raise ValueError("Supply one stratified count matrix")
    if not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unexpected parameter")
    tables, total, names, strata = _table(inputs["form"], params)
    with localcontext() as ctx:
        ctx.prec = 64
        values, details = _compute(tables, total, params)
    if not all(math.isfinite(x) for x in values):
        raise ValueError("Statistic outside binary64 range")
    log = dict(method=_TEST, strata=strata, cells=names, statistics=dict(zip(_FIELDS, values, strict=True)), **details)
    return dict(form=dict(dims=["statistic", "value"], labels={"statistic": {k: i for i, k in enumerate(_FIELDS)},
                          "value": {"value": 0}}, data=[[x] for x in values], info={"missing_code": None},
                          axis_info={}), summary=log)

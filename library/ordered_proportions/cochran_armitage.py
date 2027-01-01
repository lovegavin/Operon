"""Ordered group count Forms under docs/protocol/form-info.md."""

from decimal import Decimal, localcontext
from fractions import Fraction
import json


PARAMETERS = {
    "group_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "cases_column": {"type": "string", "required": False},
    "total_column": {"type": "string", "required": False},
    "group_scores": {"type": "string", "required": False},
}
_COLUMNS = (("cases_column", "cases"), ("total_column", "total"))
_FIELDS = ("statistic", "p", "z", "slope", "n_total", "n_groups")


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
    row, col = params.get("group_dim", "group"), params.get("feature_dim", "feature")
    if not _text(row) or not _text(col) or row == col or form["dims"] not in ([row, col], [col, row]):
        raise ValueError("Select separate group and feature dimensions")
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
            raise ValueError("Every group and cell requires one distinct label")
        for key in fields:
            if (not _text(key) or key in seen or key in _RESERVED
                    or not isinstance(info.get(key), list) or len(info[key]) != size
                    or any(isinstance(v, (dict, list)) for v in info[key])):
                raise ValueError("Invalid or misaligned axis annotation")
            seen.add(key)
        codecs = enc.get(dim, {})
        if not isinstance(codecs, dict) or not codecs.keys() <= set(fields) or codecs.keys() & index.keys():
            raise ValueError("Counts and group identifiers cannot be category codes")
        for codec in codecs.values():
            if (not isinstance(codec, dict) or not codec
                    or any(not _text(k) or type(i) is not int for k, i in codec.items())
                    or len(set(codec.values())) != len(codec)):
                raise ValueError("Invalid annotation encoding")
    names = [params.get(key, default) for key, default in _COLUMNS]
    if (not all(_text(x) for x in names) or len(set(names)) != 2
            or labels[col].keys() != set(names) or len(labels[row]) < 2):
        raise ValueError("Select separate event and total columns and supply at least two groups")
    rows = data if form["dims"][0] == row else zip(*data, strict=True)
    tables = []
    for record in rows:
        if any(type(x) not in (int, float) or not 0 <= x < 2**53 or int(x) != x for x in record):
            raise ValueError("Each count must be a complete nonnegative integer below 2**53")
        cases, total = (int(record[labels[col][k]]) for k in names)
        if total == 0 or cases > total:
            raise ValueError("Require positive group totals and at most that many events")
        tables.append((cases, total))
    n = sum(x[1] for x in tables)
    events = sum(x[0] for x in tables)
    if n >= 2**53 or events in (0, n):
        raise ValueError("Require both outcomes and a total below 2**53")
    return tables, n, events, names, sorted(labels[row], key=labels[row].get)


def _score_number(text):
    number = float(text)
    if number == 0 and any(c in "123456789" for c in text.lower().partition("e")[0]):
        raise ValueError("Nonzero score below the finite output range")
    return number


def _scores(params, size):
    if "group_scores" not in params:
        return list(range(size))
    raw = params["group_scores"]
    if not isinstance(raw, str):
        raise ValueError("Encode group scores as a JSON number array in a string")
    try:
        scores = json.loads(raw, parse_float=_score_number)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Malformed group scores") from exc
    if (not isinstance(scores, list) or len(scores) != size
            or any(type(x) not in (int, float) or not -1.7976931348623157e308 <= x <= 1.7976931348623157e308
                   for x in scores) or min(scores) == max(scores)):
        raise ValueError("Supply one finite numeric score per group with at least two distinct scores")
    return scores


def run(inputs, params):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys():
        raise ValueError("Supply one ordered group table")
    if not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unexpected parameter")
    rows, n, events, names, groups = _table(inputs["form"], params)
    raw = _scores(params, len(rows))
    scores = [Fraction(x) for x in raw]
    # Center exactly. A common score offset must not affect the test.
    weighted = sum(count*s for (_, count), s in zip(rows, scores, strict=True))
    xy = n*sum(cases*s for (cases, _), s in zip(rows, scores, strict=True)) - events*weighted
    xx = n*sum(count*s*s for (_, count), s in zip(rows, scores, strict=True)) - weighted*weighted
    q = xy*xy*n/(xx*events*(n-events))
    try:
        statistic = float(q)
        slope = float(xy/xx)
    except OverflowError as exc:
        raise ValueError("Trend outside finite output range") from exc
    if xy and (not statistic or not slope):
        raise ValueError("Trend below finite output range")
    with localcontext() as ctx:
        ctx.prec = 48
        z = float((Decimal(q.numerator)/Decimal(q.denominator)).sqrt())
    if xy < 0:
        z = -z
    values = [statistic, _chi_tail(statistic, 1), z, slope, n, len(rows)]
    result = dict(dims=["statistic", "value"], labels={"statistic": {k: i for i, k in enumerate(_FIELDS)},
                  "value": {"value": 0}}, data=[[x] for x in values], info={"missing_code": None}, axis_info={})
    summary = dict(method="cochran_armitage", groups=groups, columns=names, scores=raw,
                   statistics=dict(zip(_FIELDS, values, strict=True)))
    return {"form": result, "summary": summary}

"""Fixed-break Chow regression test under docs/protocol/operator.md."""

from fractions import Fraction
import json
from math import isfinite

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "response_label": {"type": "string", "required": True},
    "predictors": {"type": "string", "required": True},
    "break_fraction": {"type": "number", "required": False},
}

_FIELDS = ("F", "df1", "df2", "p", "rss_pooled", "rss1", "rss2", "n", "break_index")
_CONFLICTS = {"transform", "lower", "upper", "method", "normal_score", "alphabet", "ploidy"}
_RESERVED = _CONFLICTS | {"missing_code", "encoders", "representation"}


def _text(x):
    return type(x) is str and x.strip() and "\0" not in x and not any(0xD800 <= ord(c) <= 0xDFFF for c in x)


def _numeric(x):
    return (type(x) is int and abs(x) < 2**53) or (type(x) is float and isfinite(x))


def _rows(form, params, selected):
    if not isinstance(form, dict) or form.keys() != {"data", "dims", "labels", "axis_info", "info"}:
        raise ValueError("Expected a numeric Form")
    row, col = params.get("sample_dim", "sample"), params.get("feature_dim", "feature")
    if row == col or form["dims"] not in ([row, col], [col, row]):
        raise ValueError("Require sample and feature axes")
    data, labels, info, axes = (form[k] for k in ("data", "labels", "info", "axis_info"))
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or info.keys() & _CONFLICTS or "representation" in info):
        raise ValueError("Use quantitative observations without conflicting value properties and a null marker")
    enc = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {row, col}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(enc, dict) or not enc.keys() <= labels.keys()):
        raise ValueError("Invalid dimensions, annotations or encodings")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(r, list) or len(r) != len(data[0]) for r in data)):
        raise ValueError("Expected a rectangular nonempty matrix")
    known = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
        mapping, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(mapping, dict) or len(mapping) != size
                or any(not _text(k) or type(v) is not int for k, v in mapping.items())
                or set(mapping.values()) != set(range(size)) or not isinstance(fields, list)):
            raise ValueError("Require unique axis labels at every position")
        for key in fields:
            if (not _text(key) or key in known or key in _RESERVED or not isinstance(info.get(key), list)
                    or len(info[key]) != size or any(isinstance(v, (dict, list)) for v in info[key])):
                raise ValueError("Invalid or misaligned annotation")
            known.add(key)
        codecs = enc.get(dim, {})
        if not isinstance(codecs, dict) or not codecs.keys() <= set(fields) or codecs.keys() & mapping.keys():
            raise ValueError("Only unrelated axis annotations may be encoded")
        for codec in codecs.values():
            if (not isinstance(codec, dict) or not codec
                    or any(not _text(k) or type(v) is not int for k, v in codec.items())
                    or len(set(codec.values())) != len(codec)):
                raise ValueError("Invalid encoding")
    if not set(selected) <= labels[col].keys():
        raise ValueError("Missing response or predictor column")
    indices = [labels[col][k] for k in selected]
    rows = data if form["dims"][0] == row else zip(*data, strict=True)
    ids = sorted(labels[row], key=labels[row].get)
    included, omitted, records = [], [], []
    for label, values in zip(ids, rows, strict=True):
        if any(v is not None and not _numeric(v) for v in values):
            raise ValueError("Require finite numbers or null cells")
        if any(values[i] is None for i in indices):
            omitted.append(label)
        else:
            records.append(tuple(Fraction(values[i]) for i in indices))
            included.append(label)
    return records, included, omitted


def _rss(rows):
    # Eliminate the intercept by centering, then the predictors via exact Schur complements.
    cols = list(zip(*rows, strict=True))
    sums = [sum(c) for c in cols]
    k = len(cols)
    gram = [[sum(a*b for a, b in zip(x, y, strict=True)) - sums[i]*sums[j]/len(rows)
             for j, y in enumerate(cols)] for i, x in enumerate(cols)]
    for i in range(k-1):
        if gram[i][i] <= 0:
            raise ValueError("Require a full-rank design with intercept in both segments")
        for j in range(i+1, k):
            factor = gram[j][i]/gram[i][i]
            for h in range(i+1, k):
                gram[j][h] -= factor*gram[i][h]
    return gram[-1][-1]


def _finite(value):
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError("Statistic outside the finite range") from exc
    if not isfinite(number) or value < 0 or (value > 0 and number == 0):
        raise ValueError("Statistic outside the supported numerical range")
    return number


def run(inputs, params):
    if (type(inputs) is not dict or inputs.keys() != INPUTS.keys() or type(params) is not dict
            or not {"response_label", "predictors"} <= params.keys() <= PARAMETERS.keys()
            or any(not _text(v) for k, v in params.items() if k != "break_fraction")):
        raise ValueError("Specify the response label and predictor list")
    fraction = params.get("break_fraction", 0.5)
    if not _numeric(fraction) or not 0.1 <= fraction <= 0.9:
        raise ValueError("Break fraction must lie in [0.1, 0.9]")
    try:
        names = json.loads(params["predictors"])
    except (ValueError, RecursionError) as exc:
        raise ValueError("Predictors must be a JSON array of column names") from exc
    response = params["response_label"]
    if (not isinstance(names, list) or not names or not all(_text(k) for k in names)
            or len(set(names)) != len(names) or response in names):
        raise ValueError("Require distinct predictor names excluding the response")
    rows, ids, omitted = _rows(inputs["form"], params, names+[response])
    n, k = len(rows), len(names)+1
    cut = round(n*fraction)
    if min(cut, n-cut) <= k:
        raise ValueError("Each segment needs more complete observations than coefficients")
    left, right = _rss(rows[:cut]), _rss(rows[cut:])
    if left+right <= 0:
        raise ValueError("Require positive residual variance across the two segments")
    pooled = _rss(rows)
    df2 = n-2*k
    statistic = _finite((pooled-left-right)*df2/(k*(left+right)))
    if not isfinite(statistic*k):
        raise ValueError("Scaled F statistic exceeds the finite range")
    p = _f_tails(statistic, k, df2)[1]
    if not 0 <= p <= 1:
        raise ValueError("Upper tail outside the unit interval")
    values = [statistic, k, df2, p, _finite(pooled), _finite(left), _finite(right), n, cut]
    labels = {"statistic": {key: i for i, key in enumerate(_FIELDS)}, "value": {"value": 0}}
    form = dict(dims=["statistic", "value"], labels=labels, axis_info={}, info={"missing_code": None},
                data=[[v] for v in values])
    log = dict(method="chow_test", response_label=response, predictors=names, break_fraction=fraction,
               first_ids=ids[:cut], second_ids=ids[cut:], omitted_ids=omitted,
               statistics=dict(zip(_FIELDS, values, strict=True)))
    return {"form": form, "summary": log}

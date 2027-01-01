"""Goldfeld-Quandt test for simple linear regression per docs/protocol/operator.md."""

from fractions import Fraction
from math import ceil, floor, isfinite

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "variable_dim": {"type": "string", "required": False},
    "response": {"type": "string", "required": True},
    "regressor": {"type": "string", "required": True},
    "order_by": {"type": "string", "required": False},
    "fraction": {"type": "number", "required": False},
    "alternative": {"type": "string", "required": False},
}

_FIELDS = ("statistic", "df1", "df2", "p", "n", "segment1_n", "segment2_n")
_CONFLICTS = {"transform", "lower", "upper", "method", "normal_score", "alphabet", "ploidy"}
_RESERVED = _CONFLICTS | {"missing_code", "encoders", "representation"}


def _text(x):
    return type(x) is str and x.strip() and "\0" not in x and not any(0xD800 <= ord(c) <= 0xDFFF for c in x)


def _numeric(x):
    return (type(x) is int and abs(x) < 2**53) or (type(x) is float and isfinite(x))


def _ordered(form, params):
    if not isinstance(form, dict) or form.keys() != {"data", "dims", "labels", "axis_info", "info"}:
        raise ValueError("Expected a numeric Form")
    row, col = params.get("sample_dim", "sample"), params.get("variable_dim", "variable")
    if row == col or form["dims"] not in ([row, col], [col, row]):
        raise ValueError("Require sample and variable axes")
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
    y, x = params["response"], params["regressor"]
    order = params.get("order_by", x)
    if x == y or not {x, y, order} <= labels[col].keys():
        raise ValueError("Choose different response and regressor columns and a valid ordering column")
    selected = [labels[col][key] for key in (x, y, order)]
    ids = sorted(labels[row], key=labels[row].get)
    rows = data if form["dims"][0] == row else zip(*data, strict=True)
    values, omitted = [], []
    for key, r in zip(ids, rows, strict=True):
        if any(not _numeric(v) and v is not None for v in r):
            raise ValueError("Require finite observations in the selected columns")
        if any(r[j] is None for j in selected):
            omitted.append(key)
            continue
        values.append((r[selected[0]], r[selected[1]], r[selected[2]], key))
    return sorted(values, key=lambda item: item[2]), order, omitted


def _rss(records):
    # Accumulate exact centered cross-products of the supplied binary numbers.
    n = len(records)
    sx = sy = xx = yy = xy = 0
    for a, b, _, _ in records:
        x, y = Fraction(a), Fraction(b)
        sx += x
        sy += y
        xx += x*x
        yy += y*y
        xy += x*y
    vx, vy, cross = n*xx - sx*sx, n*yy - sy*sy, n*xy - sx*sy
    if not vx:
        raise ValueError("The regressor must vary within each segment")
    return (vy - cross*cross/vx)/n


def _small_tail(ratio, df1, df2, use_lower, two_sided):
    # Compute the beta prefactor and apply the two-sided multiplier before rounding tiny probabilities.
    numerator, denominator = ratio.numerator*df1, ratio.denominator*df2
    if not use_lower:
        numerator, denominator = denominator, numerator
        df1, df2 = df2, df1
    with localcontext() as context:
        context.prec = 44
        a, b = Decimal(df1)/2, Decimal(df2)/2
        odds = Decimal(numerator)/Decimal(denominator)
        x = float(odds/(1+odds))
        normalizer = _log_gamma(a+b) - _log_gamma(a) - _log_gamma(b)
        factor = (normalizer + a*odds.ln() - (a+b)*(1+odds).ln()).exp()
        fraction = Decimal(_beta_fraction(float(a), float(b), x))
        return float(factor*fraction*(2 if two_sided else 1)/a)


def run(inputs, params):
    if (type(inputs) is not dict or inputs.keys() != INPUTS.keys() or type(params) is not dict
            or not {"regressor", "response"} <= params.keys() <= PARAMETERS.keys()
            or any(not _text(v) for k, v in params.items() if k != "fraction")):
        raise ValueError("Select one Form and specify the response and regressor")
    fraction, alternative = params.get("fraction", 0.), params.get("alternative", "greater")
    if not _numeric(fraction) or not 0 <= fraction < 0.5:
        raise ValueError("Omission fraction must lie in [0, 0.5)")
    if alternative not in ("greater", "less", "two-sided"):
        raise ValueError("Choose greater, less or two-sided")
    records, order, omitted = _ordered(inputs["form"], params)
    n = len(records)
    # Match the fractional breakpoint and one-based rounding in lmtest::gqtest.
    stop = floor((0.5-fraction/2)*n)
    start = ceil((0.5+fraction/2)*n + 0.01)-1
    if min(stop, n-start) < 3 or start < stop:
        raise ValueError("Require at least three observations per disjoint segment")
    first, second = records[:stop], records[start:]
    df1, df2 = len(second)-2, len(first)-2
    rss1, rss2 = _rss(first), _rss(second)
    if rss1 == 0:
        raise ValueError("Require positive residual variance in the first segment")
    ratio = rss2*df2/(rss1*df1)
    try:
        stat = float(ratio)
    except OverflowError as exc:
        raise ValueError("F statistic exceeds the finite range") from exc
    if ratio < 0 or (ratio and not stat) or not isfinite(stat*df1):
        raise ValueError("F statistic outside the supported numerical range")
    lower, upper = _f_tails(stat, df1, df2)
    if not 0 <= lower <= 1 or not 0 <= upper <= 1:
        raise ValueError("F probability outside the unit interval")
    if alternative == "greater":
        p = upper
    elif alternative == "less":
        p = lower
    else:
        p = min(1., 2*min(lower, upper))
    if stat and p < 1e-280:
        p = _small_tail(ratio, df1, df2, lower < upper, alternative == "two-sided")
        if not 0 <= p <= 1:
            raise ValueError("Tail probability outside the unit interval")
    numbers = [stat, df1, df2, p, n, len(first), len(second)]
    labels = {"statistic": {key: i for i, key in enumerate(_FIELDS)}, "value": {"value": 0}}
    result = dict(dims=["statistic", "value"], labels=labels, data=[[z] for z in numbers],
                  info={"missing_code": None}, axis_info={})
    log = dict(method="goldfeld_quandt", response=params["response"], regressor=params["regressor"],
               order_by=order, fraction=fraction, alternative=alternative, omitted_ids=omitted,
               first_ids=[r[3] for r in first], second_ids=[r[3] for r in second],
               middle_ids=[r[3] for r in records[stop:start]], statistics=dict(zip(_FIELDS, numbers, strict=True)))
    return {"form": result, "summary": log}

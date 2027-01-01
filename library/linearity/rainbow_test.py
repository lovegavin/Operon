"""Rainbow test for simple linear regression per docs/protocol/operator.md."""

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
    "center": {"type": "number", "required": False},
}

_FIELDS = ("statistic", "df1", "df2", "p", "n", "subset_n", "from", "to")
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
    values = []
    for key, r in zip(ids, rows, strict=True):
        if any(not _numeric(v) and v is not None for v in r) or any(r[j] is None for j in selected):
            raise ValueError("Require finite observations in the selected columns")
        values.append((r[selected[0]], r[selected[1]], r[selected[2]], key))
    return sorted(values, key=lambda item: item[2]), order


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
        raise ValueError("The regressor must vary in the selected subset")
    return (vy - cross*cross/vx)/n


def run(inputs, params):
    if (type(inputs) is not dict or inputs.keys() != INPUTS.keys() or type(params) is not dict
            or not {"regressor", "response"} <= params.keys() <= PARAMETERS.keys()
            or any(not _text(v) for k, v in params.items() if k not in ("center", "fraction"))):
        raise ValueError("Select one Form and specify the response and regressor")
    center, fraction = params.get("center", 0.5), params.get("fraction", 0.5)
    if (not all(_numeric(x) and 0 < x < 1 for x in (center, fraction))
            or center - fraction/2 < 0 or center + fraction/2 > 1):
        raise ValueError("Choose a nonempty fraction and a center that keep the interval inside [0, 1]")
    records, order = _ordered(inputs["form"], params)
    n = len(records)
    # One-based type-7 quantile, rounded up as in lmtest::raintest.
    start = ceil(1 + (n-1)*(center-fraction/2)) - 1
    size = floor(n*fraction)
    end = start + size
    if size < 3 or size >= n or start < 0 or end > n:
        raise ValueError("Require at least three central observations and one outside")
    central = records[start:end]
    rss = _rss(central)
    if rss <= 0:
        raise ValueError("Require positive residual variance in the central subset")
    df1, df2 = n-size, size-2
    ratio = (_rss(records) - rss)*df2/(df1*rss)
    try:
        stat = float(ratio)
    except OverflowError as exc:
        raise ValueError("F statistic exceeds the finite range") from exc
    if ratio < 0 or (ratio and not stat) or not isfinite(stat*df1):
        raise ValueError("F statistic outside the supported numerical range")
    p = _f_tails(stat, df1, df2)[1]
    if not 0 <= p <= 1:
        raise ValueError("F probability outside the unit interval")
    numbers = [stat, df1, df2, p, n, size, start+1, end]
    labels = {"statistic": {key: i for i, key in enumerate(_FIELDS)}, "value": {"value": 0}}
    result = dict(dims=["statistic", "value"], labels=labels, data=[[z] for z in numbers],
                  info={"missing_code": None}, axis_info={})
    log = dict(method="rainbow_test", response=params["response"], regressor=params["regressor"],
               order_by=order, fraction=fraction, center=center, ordered_ids=[r[3] for r in records],
               subset_ids=[r[3] for r in central], statistics=dict(zip(_FIELDS, numbers, strict=True)))
    return {"form": result, "summary": log}

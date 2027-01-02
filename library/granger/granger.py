"""Bivariate lag tests for ordered measurements under docs/protocol/operator.md."""

from fractions import Fraction
from math import isfinite

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "time_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "cause_label": {"type": "string", "required": True},
    "effect_label": {"type": "string", "required": True},
    "max_lag": {"type": "integer", "required": False},
    "time_annotation": {"type": "string", "required": False},
}
_RESERVED = {"missing_code", "encoders", "representation", "transform", "method", "normal_score",
             "lower", "upper", "alphabet", "ploidy"}


def _text(value):
    return type(value) is str and value.strip() and "\0" not in value and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)


def _number(value):
    if type(value) is int:
        return abs(value) <= 1.7976931348623157e308 and int(float(value)) == value
    return type(value) is float and isfinite(value)


def _check_axes(form, lengths, row, field, numeric):
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(labels, dict) or labels.keys() != lengths.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(axes, dict) or not axes.keys() <= lengths.keys()):
        raise ValueError("Expected labeled numeric axes with a null missing marker")
    if (info.keys() & (_RESERVED - {"missing_code", "encoders", "representation"})
            or "representation" in info and info["representation"] not in ("raw", "table", "counts")):
        raise ValueError("Require direct measurements without transformation metadata")
    codecs = info.get("encoders", {})
    if not isinstance(codecs, dict) or not codecs.keys() <= lengths.keys():
        raise ValueError("Invalid encoder axes")
    attached = set()
    for axis, length in lengths.items():
        index = labels[axis]
        if (not isinstance(index, dict) or len(index) != length
                or any(not _text(k) or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(length))):
            raise ValueError("Expected one distinct label per position")
        names = axes.get(axis, [])
        if not isinstance(names, list):
            raise ValueError("Expected annotation names by axis")
        for name in names:
            values = info.get(name) if _text(name) else None
            if (not isinstance(values, list) or len(values) != length or name in attached
                    or name in _RESERVED or any(x is not None and not isinstance(x, (str, bool))
                                                and not _number(x) for x in values)):
                raise ValueError("Misaligned or conflicting axis annotation")
            attached.add(name)
        targets = codecs.get(axis, {})
        if not isinstance(targets, dict):
            raise ValueError("Expected encoder mappings")
        for key, mapping in targets.items():
            if (not _text(key) or (key in index) == (key in names)
                    or not isinstance(mapping, dict) or not mapping
                    or any(not _text(k) or type(v) is not int or not _number(v) for k, v in mapping.items())
                    or len(set(mapping.values())) != len(mapping)):
                raise ValueError("Invalid, ambiguous or stale encoder")
            if key in index:
                if axis == row or key in numeric:
                    raise ValueError("Encoded numeric predictors and responses are ambiguous")
                j = index[key]
                data = form["data"]
                cells = data[j] if form["dims"][0] == field else (r[j] for r in data)
                valid = set(mapping.values())
                if any(x is not None and x not in valid for x in cells):
                    raise ValueError("Unknown code in an encoded column")
            else:
                valid = set(mapping.values())
                if any(x is not None and (type(x) is not int or x not in valid) for x in info[key]):
                    raise ValueError("Unknown annotation code")


def _series(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or not params.keys() <= PARAMETERS.keys() or not {"cause_label", "effect_label"} <= params.keys()
            or not all(_text(v) for k, v in params.items() if k != "max_lag")):
        raise ValueError("Specify an ordered table and two distinct named series")
    limit = params.get("max_lag", 2)
    row, field = params.get("time_dim", "sample"), params.get("feature_dim", "feature")
    cause, effect = params["cause_label"], params["effect_label"]
    form = inputs["form"]
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "info", "axis_info"}
            or row == field or cause == effect or form["dims"] not in ([row, field], [field, row])):
        raise ValueError("Expected two different series and a table with time and feature axes")
    data = form["data"]
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(r, list) or len(r) != len(data[0]) or any(x is not None and not _number(x) for x in r)
                   for r in data)):
        raise ValueError("Expected a rectangular numeric matrix")
    lengths = dict(zip(form["dims"], (len(data), len(data[0])), strict=True))
    n = lengths[row]
    _check_axes(form, lengths, row, field, {cause, effect})
    if type(limit) is not int or limit < 1 or n <= 3*limit+1:
        raise ValueError("Require a positive integer lag and n > 3*max_lag+1")
    stamp = params.get("time_annotation")
    if stamp is not None:
        if (stamp not in form["axis_info"].get(row, [])
                or stamp in form["info"].get("encoders", {}).get(row, {})):
            raise ValueError("Time coordinates must be a numeric annotation on the time axis")
        times = form["info"][stamp]
        if not all(map(_number, times)):
            raise ValueError("Missing or nonnumeric time coordinate")
        ticks = list(map(Fraction, times))
        step = ticks[1]-ticks[0]
        if step <= 0 or any(t-s != step for s, t in zip(ticks, ticks[1:])):
            raise ValueError("Require strictly increasing and exactly equally spaced time coordinates")
    labels = form["labels"][field]

    def get(label):
        if label not in labels:
            raise ValueError("Unknown series label")
        i = labels[label]
        values = data[i] if form["dims"][0] == field else [r[i] for r in data]
        if None in values:
            raise ValueError("Missing observations would change the lag intervals")
        scale = max(v.as_integer_ratio()[1] for v in values)
        integers = [u*(scale//d) for u, d in (v.as_integer_ratio() for v in values)]
        if min(integers) == max(integers):
            raise ValueError("Both series must vary")
        return [v-integers[0] for v in integers]

    x, y = get(cause), get(effect)
    i = next(i for i, v in enumerate(x) if v)
    if all(a*y[i] == b*x[i] for a, b in zip(x, y, strict=True)):
        raise ValueError("Collinear series")
    sequence = sorted(form["labels"][row], key=form["labels"][row].get)
    return x, y, limit, sequence, stamp


def _ratio(x, y, lag):
    # Eliminate intercept, own lags and then added lags in the augmented
    # cross-product matrix. Exact Bareiss pivots retain the two residual sums.
    n = len(y)
    columns = [[1]*(n-lag)]
    for series in (y, x):
        columns.extend(series[lag-k:n-k] for k in range(1, lag+1))
    columns.append(y[lag:])
    a = [[sum(u*v for u, v in zip(c, d, strict=True)) for d in columns] for c in columns]
    divisor = 1
    for i in range(len(columns)-1):
        pivot = a[i][i]
        if pivot <= 0:
            raise ValueError("Rank-deficient lag design")
        for j in range(i+1, len(columns)):
            for k in range(i+1, len(columns)):
                a[j][k] = (pivot*a[j][k] - a[j][i]*a[i][k])//divisor
        divisor = pivot
        if i == lag:
            restricted = Fraction(a[-1][-1], divisor)
    full = Fraction(a[-1][-1], divisor)
    if full <= 0:
        raise ValueError("Perfect prediction in the unrestricted regression")
    df = n-3*lag-1
    return (restricted-full)*df/(full*lag), df


def _rounded(x):
    if x > 1.7976931348623157e308:
        raise ValueError("Statistic exceeds binary64 range")
    z = float(x)
    if abs(Fraction(z)-x)*10**14 > x:
        raise ValueError("Statistic below reliable binary64 precision")
    return z


def _probability(stat, p, df):
    if not stat:
        return 1.
    with localcontext() as ctx:
        ctx.prec = 42
        a, b = Decimal(p)/2, Decimal(df)/2
        r = Decimal(stat.numerator*p)/Decimal(stat.denominator*df)
        x, y = r/(1+r), 1/(1+r)
        log_beta = _log_gamma(a)+_log_gamma(b)-_log_gamma(a+b)
        factor = (a*r.ln()-(a+b)*(1+r).ln()-log_beta).exp()
        if x < (a+1)/(a+b+2):
            tail = 1-factor*_fraction(a, b, x)/a
        else:
            tail = factor*_fraction(b, a, y)/b
        if not 0 <= tail <= 1:
            raise ValueError("Invalid F tail probability")
        return float(tail)


def _fraction(a, b, x):
    tiny = Decimal("1e-100")
    c = Decimal(1)
    d = 1 / max(tiny, 1 - (a+b)*x/(a+1))
    result = d
    for i in range(1, 10001):
        q = a+2*i
        for coef in (i*(b-i)*x/((q-1)*q), -(a+i)*(a+b+i)*x/(q*(q+1))):
            d, c = 1+coef*d, 1+coef/c
            d = 1/(d if abs(d) >= tiny else tiny)
            c = c if abs(c) >= tiny else tiny
            change = d*c
            result *= change
        if abs(change-1) < Decimal("1e-33"):
            return result
    raise ValueError("F tail did not converge")


def run(inputs, params):
    x, y, limit, labels, stamp = _series(inputs, params)
    rows, underflow = [], []
    for lag in range(1, limit+1):
        f, df = _ratio(x, y, lag)
        probability = _probability(f, lag, df)
        rows.append([_rounded(f), probability, df, lag])
        if probability == 0:
            underflow.append(lag)
    fields = ["F", "p", "df_denom", "df_num"]
    form = dict(dims=["lag", "statistic"], labels={"lag": {str(i+1): i for i in range(limit)},
                "statistic": dict(zip(fields, range(4), strict=True))}, data=rows, info={"missing_code": None}, axis_info={})
    summary = dict(cause=params["cause_label"], effect=params["effect_label"], max_lag=limit, n=len(y),
                   F=[r[0] for r in rows], p=[r[1] for r in rows], time_annotation=stamp, ordered_ids=labels,
                   observations=[len(y)-k for k in range(1, limit+1)], probability_underflow=underflow)
    return {"form": form, "summary": summary}

"""Two-sample variance ratio under docs/protocol/operator.md and form-info.md."""

from fractions import Fraction
from math import comb, isfinite


INPUTS = {"first": "form", "second": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "value_dim": {"type": "string", "required": False},
    "first_label": {"type": "string", "required": False},
    "second_label": {"type": "string", "required": False},
    "alternative": {"type": "string", "required": False},
    "confidence": {"type": "number", "required": False},
}

_FIELDS = ("ratio", "df1", "df2", "p", "ci_lower", "ci_upper", "n1", "n2")
_CONFLICTS = {"transform", "lower", "upper", "method", "normal_score", "alphabet", "ploidy"}
_RESERVED = _CONFLICTS | {"missing_code", "encoders", "representation"}


def _text(x):
    return type(x) is str and x.strip() and "\0" not in x and not any(0xD800 <= ord(c) <= 0xDFFF for c in x)


def _numeric(x):
    return (type(x) is int and abs(x) < 2**53) or (type(x) is float and isfinite(x))


def _sample(form, params, side):
    if not isinstance(form, dict) or form.keys() != {"data", "dims", "labels", "axis_info", "info"}:
        raise ValueError("Expected a numeric Form")
    row, col = params.get("sample_dim", "sample"), params.get("value_dim", "value")
    if row == col or form["dims"] not in ([row, col], [col, row]):
        raise ValueError("Require sample and value axes")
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
        for key, codec in codecs.items():
            if (not isinstance(codec, dict) or not codec
                    or any(not _text(k) or type(v) is not int or not _numeric(v) for k, v in codec.items())
                    or len(set(codec.values())) != len(codec)
                    or any(v is not None and (not _numeric(v) or v not in codec.values()) for v in info[key])):
                raise ValueError("Invalid encoding")
    column = params.get(side + "_label", min(labels[col], key=labels[col].get))
    if column not in labels[col]:
        raise ValueError("Unknown sample column")
    field = labels[col][column]
    ids = sorted(labels[row], key=labels[row].get)
    rows = data if form["dims"][0] == row else zip(*data, strict=True)
    values, keep, omitted = [], [], []
    for label, cells in zip(ids, rows, strict=True):
        if any(v is not None and not _numeric(v) for v in cells):
            raise ValueError("Require finite numeric cells or null")
        value = cells[field]
        if value is None:
            omitted.append(label)
        else:
            keep.append(label)
            values.append(float(value))
    n = len(keep)
    if n < 2:
        raise ValueError("Each sample requires two or more observations")
    # Integer centering prevents overflow and cancellation under a shared offset or unit change.
    terms = [v.as_integer_ratio() for v in values]
    unit = max(q for p, q in terms)
    integers = [p*(unit//q) for p, q in terms]
    ss = n*sum(x*x for x in integers) - sum(integers)**2
    if not ss:
        raise ValueError("Require positive sample variances")
    return Fraction(ss, unit*unit*n*(n-1)), dict(label=column, retained_ids=keep, omitted_ids=omitted)


def _fraction(a, b, x):
    # Incomplete beta continued fraction (DLMF 8.17.22) evaluated on the convergent side.
    c = Decimal(1)
    d = 1/(1-x*(a+b)/(a+1))
    product = d
    for j in range(1, 10001):
        t = a+2*j
        for term in (j*(b-j)*x/((t-1)*t), -(a+j)*(a+b+j)*x/(t*(t+1))):
            c = 1+term/c
            d = 1/(1+term*d)
            change = c*d
            product *= change
        if abs(change-1) <= Decimal("1e-32"):
            return product
    raise ValueError("Incomplete beta expansion did not converge")


def _probabilities(value, d1, d2):
    a, b = Decimal(d1)/2, Decimal(d2)/2
    odds = value*d1/d2
    flip = odds*(b+1) > a+1
    if flip:
        a, b, odds = b, a, 1/odds
    base = _log_gamma(a+b)-_log_gamma(a)-_log_gamma(b)
    density = (base+a*odds.ln()-(a+b)*(1+odds).ln()).exp()
    tail = density*_fraction(a, b, odds/(1+odds))/a
    if not 0 <= tail <= 1:
        raise ValueError("F probability outside the unit interval")
    return (1-tail, tail) if flip else (tail, 1-tail)


def _quantile(target, d1, d2):
    # Invert only a lower tail at most 1/2. Exponential bracketing also handles subnormal levels.
    lo, hi = Decimal(1), Decimal(1)
    step = 1
    if _probabilities(hi, d1, d2)[0] < target:
        while _probabilities(hi, d1, d2)[0] < target:
            lo, hi = hi, Decimal(2)**step
            step *= 2
    else:
        while _probabilities(lo, d1, d2)[0] > target:
            hi, lo = lo, Decimal(2)**(-step)
            step *= 2
    for _ in range(86):
        mid = (lo*hi).sqrt()
        if _probabilities(mid, d1, d2)[0] < target:
            lo = mid
        else:
            hi = mid
    return (lo+hi)/2


def _tails(ratio, value, d1, d2):
    # For modest integer beta shapes, sum the binomial polynomial before rounding.
    # This retains the sign of a correction smaller than the decimal working precision.
    if d1 % 2 or d2 % 2 or d1+d2 > 128:
        return _probabilities(value, d1, d2)
    a, b = d1//2, d2//2
    n = a+b-1
    x = ratio.numerator*d1
    y = ratio.denominator*d2
    top = sum(comb(n, j)*x**j*y**(n-j) for j in range(a, n+1))
    lower = Fraction(top, (x+y)**n)
    return lower, 1-lower


def _finite(x):
    try:
        result = float(x)
    except OverflowError as exc:
        raise ValueError("Ratio or interval endpoint exceeds the binary64 range") from exc
    if not isfinite(result) or result <= 0:
        raise ValueError("Ratio or positive interval endpoint outside the binary64 range")
    return result


def run(inputs, params):
    if (type(inputs) is not dict or inputs.keys() != INPUTS.keys() or type(params) is not dict
            or not params.keys() <= PARAMETERS.keys()
            or any(not _text(v) for k, v in params.items() if k != "confidence")):
        raise ValueError("Supply two sample Forms and declared parameters")
    alternative, confidence = params.get("alternative", "two-sided"), params.get("confidence", 0.95)
    if alternative not in ("less", "greater", "two-sided"):
        raise ValueError("Choose less, greater or two-sided")
    if not _numeric(confidence) or not 0 < confidence < 1:
        raise ValueError("Confidence must be strictly between zero and one")
    vx, first = _sample(inputs["first"], params, "first")
    vy, second = _sample(inputs["second"], params, "second")
    d1, d2 = len(first["retained_ids"])-1, len(second["retained_ids"])-1
    ratio = vx/vy
    with localcontext() as context:
        context.prec = 46
        value = Decimal(ratio.numerator)/ratio.denominator
        statistic = _finite(ratio)
        lower, upper = _tails(ratio, value, d1, d2)
        level = Decimal(confidence)
        if alternative == "two-sided":
            p = min(1, 2*min(lower, upper))
            tail = (1-level)/2
            low = _finite(value*_quantile(tail, d2, d1))
            high = _finite(value/_quantile(tail, d1, d2))
        elif alternative == "less":
            p, low = lower, 0.
            high = _finite(value/_quantile(1-level, d1, d2) if level > Decimal("0.5")
                           else value*_quantile(level, d2, d1))
        else:
            p, high = upper, None
            low = _finite(value*_quantile(1-level, d2, d1) if level > Decimal("0.5")
                          else value/_quantile(level, d1, d2))
    numbers = [statistic, d1, d2, float(p), low, high, d1+1, d2+1]
    labels = {"metric": {"variance_ratio": 0}, "statistic": {x: i for i, x in enumerate(_FIELDS)}}
    form = dict(data=[numbers], dims=["metric", "statistic"], labels=labels, info={"missing_code": None}, axis_info={})
    summary = dict(method="variance_ratio", alternative=alternative, confidence=confidence, first=first, second=second,
                   ci_upper_unbounded=high is None, statistics=dict(zip(_FIELDS, numbers, strict=True)))
    return {"form": form, "summary": summary}

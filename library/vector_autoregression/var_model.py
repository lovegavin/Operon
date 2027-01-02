"""Vector autoregression for ordered measurements under docs/protocol/operator.md."""

from decimal import Decimal, localcontext
from fractions import Fraction
from json import dumps
from math import isfinite

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "lags": {"type": "integer", "required": False},
    "trend": {"type": "string", "required": False},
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


def _check_axes(form, lengths):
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
                raise ValueError("Encoded observations are ambiguous for numeric series")
            else:
                valid = set(mapping.values())
                if any(x is not None and (type(x) is not int or x not in valid) for x in info[key]):
                    raise ValueError("Unknown annotation code")


def _series(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or not params.keys() <= PARAMETERS.keys() or not all(_text(v) for k, v in params.items() if k != "lags")):
        raise ValueError("Expected a time series table and declared parameters")
    lag = params.get("lags", 1)
    trend = params.get("trend", "c")
    row, field = params.get("sample_dim", "sample"), params.get("feature_dim", "feature")
    form = inputs["form"]
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "info", "axis_info"}
            or row == field or form["dims"] not in ([row, field], [field, row])):
        raise ValueError("Expected a two-dimensional table with time and feature axes")
    data = form["data"]
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(r, list) or len(r) != len(data[0]) for r in data)):
        raise ValueError("Expected a rectangular table")
    if any(x is None for r in data for x in r):
        raise ValueError("Missing observations would change the lag intervals")
    if not all(_number(x) for r in data for x in r):
        raise ValueError("Require finite binary64 measurements")
    lengths = dict(zip(form["dims"], (len(data), len(data[0])), strict=True))
    n, k = lengths[row], lengths[field]
    if type(lag) is not int or lag < 1 or trend not in ("c", "ct", "n"):
        raise ValueError("Require positive integer lags and trend c, ct or n")
    if k < 2 or n-lag < k*lag + {"c": 1, "ct": 2, "n": 0}[trend] + k:
        raise ValueError("Need multiple series and residual degrees of freedom at least the number of series")
    _check_axes(form, lengths)
    stamp = params.get("time_annotation")
    if stamp is not None:
        if (stamp not in form["axis_info"].get(row, [])
                or stamp in form["info"].get("encoders", {}).get(row, {})):
            raise ValueError("Time must be a numeric annotation bound to the time axis")
        values = form["info"][stamp]
        if not all(_number(x) for x in values):
            raise ValueError("Incomplete or invalid time coordinates")
        ticks = list(map(Fraction, values))
        step = ticks[1]-ticks[0]
        if step <= 0 or any(x != ticks[0]+i*step for i, x in enumerate(ticks)):
            raise ValueError("Time coordinates must be strictly increasing at exactly equal intervals")
    names = sorted(form["labels"][field], key=form["labels"][field].get)
    ids = sorted(form["labels"][row], key=form["labels"][row].get)
    columns = data if form["dims"][0] == field else list(zip(*data, strict=True))
    if any(min(v) == max(v) for v in columns):
        raise ValueError("Each series must vary")
    return columns, ids, names, lag, trend, stamp


def _dot(x, y):
    return sum(a*b for a, b in zip(x, y, strict=True))


def _estimate(columns, lag, trend):
    # Scale columns to integers. Solve for coefficients and the inverse Gram matrix together.
    k, n = len(columns), len(columns[0])
    m = n-lag
    scales = [max(x.as_integer_ratio()[1] for x in v) for v in columns]
    block = [[u*(s//d) for u, d in (x.as_integer_ratio() for x in v)]
             for s, v in zip(scales, columns, strict=True)]
    y = [v[lag:] for v in block]
    x = [] if trend == "n" else [[1]*m]
    if trend == "ct":
        x.append(range(lag+1, n+1))
    factors = [1]*len(x) + scales*lag
    x.extend(v[lag-j:n-j] for j in range(1, lag+1) for v in block)
    q = len(x)
    cross = [[_dot(u, v) for v in y] for u in x]
    aug = [list(map(Fraction, [_dot(u, v) for v in x]+cross[i]+[int(i == j) for j in range(q)]))
           for i, u in enumerate(x)]
    for i, basis in enumerate(aug):
        pivot = basis[i]
        if pivot <= 0:
            raise ValueError("Rank-deficient lag design")
        basis[i:] = [a/pivot for a in basis[i:]]
        for j, row in enumerate(aug):
            if i != j and row[i]:
                row[i:] = [a-row[i]*b for a, b in zip(row[i:], basis[i:], strict=True)]
    sse = [[_dot(u, v)-sum(cross[h][i]*aug[h][q+j] for h in range(q))
            for j, v in enumerate(y)] for i, u in enumerate(y)]
    # The conditional Gaussian likelihood needs a positive definite residual covariance.
    det = Fraction(1)
    for i in range(k):
        pivot = sse[i][i]
        if pivot <= 0:
            raise ValueError("Singular residual covariance")
        det *= pivot / (m*scales[i]**2)
        for j in range(i+1, k):
            factor = sse[j][i]/pivot
            for h in range(i+1, k):
                sse[j][h] -= factor*sse[i][h]
    estimates = []
    for j in range(k):
        ss = _dot(y[j], y[j])-sum(cross[h][j]*aug[h][q+j] for h in range(q))
        for i in range(q):
            scale = Fraction(factors[i], scales[j])
            coefficient = aug[i][q+j]*scale
            variance = aug[i][q+k+i]*ss*scale**2/(m-q)
            estimates.append((coefficient, variance))
    return estimates, det, m, q


_PI = Decimal("3.141592653589793238462643383279502884197169399375105820974944592307816")


def _normal(z):
    # Two-sided normal probability from the upper incomplete gamma at shape 1/2.
    z = abs(z)
    if z == 0:
        return 1.
    if z > 39:
        return 0.
    a = Decimal("0.5")
    x = z*z/2
    density = (x/_PI).sqrt()*(-x).exp()
    if x < 2:
        term = total = Decimal(2)
        for i in range(1, 512):
            term *= x/(a+i)
            total += term
            if term < Decimal("1e-39"):
                return float(1-density*total)
    else:
        b = x+a
        c, d = Decimal("1e80"), 1/b
        value = d
        for i in range(1, 1025):
            b += 2
            coef = i*(a-i)
            c, d = b+coef/c, 1/(b+coef*d)
            value *= c*d
            if abs(c*d-1) < Decimal("1e-38"):
                return float(density*value)
    raise ValueError("Normal tail failed to converge")


def _decimal(value):
    return Decimal(value.numerator)/value.denominator


def _finite(x):
    f = float(x)
    if not isfinite(f) or (x and abs(Decimal(f)-x) > abs(x)*Decimal("1e-14")):
        raise ValueError("Statistic outside reliable binary64 range")
    return f


def run(inputs, params):
    columns, ids, names, lag, trend, stamp = _series(inputs, params)
    estimates, det, m, q = _estimate(columns, lag, trend)
    k = len(names)
    terms = [] if trend == "n" else [["const", None]]
    if trend == "ct":
        terms.append(["trend", None])
    terms.extend([j, name] for j in range(1, lag+1) for name in names)
    labels = [dumps([out, *term], ensure_ascii=False, separators=(",", ":")) for out in names for term in terms]
    values = []
    with localcontext() as ctx:
        ctx.prec = 48
        for coefficient, variance in estimates:
            b = _decimal(coefficient)
            se = _decimal(variance).sqrt()
            z = b/se
            values.append([_finite(b), _finite(se), _finite(z), _normal(z)])
        ld = _decimal(det).ln()
        log_m = Decimal(m).ln()
        penalty = Decimal(k*q)/m
        metrics = dict(llf=_finite(-m*(k*(1+(2*_PI).ln())+ld)/2), aic=_finite(ld+2*penalty),
                       bic=_finite(ld+log_m*penalty), hqic=_finite(ld+2*log_m.ln()*penalty))
    form = dict(dims=["coefficient", "statistic"], data=values, info={"missing_code": None}, axis_info={},
                labels={"coefficient": dict(zip(labels, range(len(labels)), strict=True)),
                        "statistic": {"coef": 0, "se": 1, "t": 2, "p": 3}})
    summary = dict(series=names, terms=terms, lags=lag, trend=trend, nobs=m, neqs=k, df_resid=m-q, ordered_ids=ids,
                   time_annotation=stamp, probability="two-sided normal", probability_underflow=[
                       label for label, row in zip(labels, values, strict=True) if not row[3]], **metrics)
    return {"form": form, "summary": summary}

"""One-way MANOVA under docs/protocol/operator.md."""

from fractions import Fraction
from math import isfinite, lcm

INPUTS = {"measurements": "form", "groups": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "response_dim": {"type": "string", "required": False},
    "group_dim": {"type": "string", "required": False},
    "group_label": {"type": "string", "required": True},
    "test": {"type": "string", "required": False},
    "group_source": {"type": "string", "required": False},
    "sample_id": {"type": "string", "required": False},
}
_GLOBAL = {"missing_code", "representation", "transform", "encoders", "method", "normal_score",
           "lower", "upper", "ploidy", "alphabet"}


def _text(x):
    return type(x) is str and x.strip() and "\0" not in x and not any(0xD800 <= ord(c) <= 0xDFFF for c in x)


def _number(x):
    if type(x) is int:
        return abs(x) <= 1.7976931348623157e308 and int(float(x)) == x
    return type(x) is float and isfinite(x)


def _matrix(form, sample, field, identifier, grouping):
    if not isinstance(form, dict) or form.keys() != {"dims", "labels", "info", "axis_info", "data"}:
        raise ValueError("Expected a numeric Form")
    dims, data = form["dims"], form["data"]
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(dims, list) or len(dims) != 2 or not all(map(_text, dims)) or dims[0] == dims[1]
            or sample not in dims or field not in dims or sample == field
            or not isinstance(labels, dict) or labels.keys() != set(dims)
            or not isinstance(axes, dict) or not axes.keys() <= set(dims)
            or not isinstance(info, dict) or info.get("missing_code", False) is not None):
        raise ValueError("Check the axes and null missing value marker")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(r, list) or len(r) != len(data[0]) or any(not _number(x) for x in r)
                   for r in data)):
        raise ValueError("Expected complete, finite rectangular data")
    if (info.keys() & (_GLOBAL - {"encoders", "missing_code", "representation"})
            or "representation" in info and info["representation"] not in ("raw", "table", "counts", "scaled")):
        raise ValueError("Unsupported representation or transformation")
    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict) or not encoders.keys() <= set(dims):
        raise ValueError("Unexpected dimension in category encoders")
    other = dims[1-dims.index(sample)]
    ordered, seen = {}, set()
    for axis, size in zip(dims, (len(data), len(data[0])), strict=True):
        labels_at = labels[axis]
        if (not isinstance(labels_at, dict) or len(labels_at) != size
                or any(not _text(k) or type(i) is not int for k, i in labels_at.items())
                or set(labels_at.values()) != set(range(size))):
            raise ValueError("Expected one distinct label per position")
        ordered[axis] = sorted(labels_at, key=labels_at.get)
        names, codes = axes.get(axis, []), encoders.get(axis, {})
        if not isinstance(names, list) or not isinstance(codes, dict):
            raise ValueError("Invalid annotation bindings or encoders")
        for key in names:
            series = info.get(key) if _text(key) else None
            if (not _text(key) or key in seen or key in _GLOBAL or not isinstance(series, list) or len(series) != size
                    or any(x is not None and type(x) not in (str, bool) and not _number(x) for x in series)):
                raise ValueError("Invalid, misplaced or repeated annotation")
            seen.add(key)
        for key, table in codes.items():
            if (not _text(key) or (key in labels_at) == (key in names) or not isinstance(table, dict) or not table
                    or any(not _text(k) or type(v) is not int for k, v in table.items())
                    or len(set(table.values())) != len(table)):
                raise ValueError("Invalid or ambiguous category encoding")
            valid = set(table.values())
            if key in names:
                if any(v is not None and (type(v) is not int or v not in valid) for v in info[key]):
                    raise ValueError("Unknown code in sample or variable annotations")
            elif not grouping or axis != other:
                raise ValueError("Cannot use categories as quantitative measurements")
            else:
                i = labels_at[key]
                column = data[i] if axis == dims[0] else [r[i] for r in data]
                if any(x not in valid for x in column):
                    raise ValueError("Unknown category code in metadata")
    samples = ordered[sample]
    if identifier is not None:
        if identifier not in axes.get(sample, []) or identifier in encoders.get(sample, {}):
            raise ValueError("Select an unencoded sample identifier annotation on both Forms")
        samples = info[identifier]
        if not all(map(_text, samples)) or len(set(samples)) != len(samples):
            raise ValueError("Require distinct, nonempty text identifiers")
    matrix = data if dims[0] == sample else [list(r) for r in zip(*data, strict=True)]
    return samples, matrix, other, ordered[other]


def _groups(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or not params.keys() <= PARAMETERS.keys() or not {"group_label"} <= params.keys()
            or not all(map(_text, params.values()))):
        raise ValueError("Supply both Forms and a group label in the declared parameters")
    key = params["group_label"]
    sample, feature = params.get("sample_dim", "sample"), params.get("response_dim", "response")
    ident = params.get("sample_id")
    source = params.get("group_source", "column")
    if source not in ("column", "annotation") or (source == "annotation" and ident == key):
        raise ValueError("Check distinct groups, grouping source and ID annotation")
    test = params.get("test", "pillai")
    if test not in ("pillai", "wilks", "hotelling_lawley", "roy"):
        raise ValueError("Unknown MANOVA statistic")
    ids, data, _, features = _matrix(inputs["measurements"], sample, feature, ident, False)
    f = inputs["groups"]
    keys, rows, other, columns = _matrix(f, sample, params.get("group_dim", "feature"), ident, True)
    if set(keys) != set(ids):
        raise ValueError("The two Forms must contain the same set of sample IDs")
    annotation = source == "annotation"
    if key not in (f["axis_info"].get(sample, []) if annotation else columns):
        raise ValueError("Missing group column or annotation")
    if annotation:
        values = f["info"][key]
    else:
        index = columns.index(key)
        values = [row[index] for row in rows]
    codes = f["info"].get("encoders", {}).get(sample if annotation else other, {}).get(key, {})
    lookup = {v: k for k, v in codes.items()}
    by_id, kind = {}, None
    for name, tag in zip(keys, values, strict=True):
        if _number(tag) and int(tag) == tag and abs(tag) <= 2**53-1:
            by_id[name] = lookup.get(tag, str(int(tag)))
            current = "integer"
        elif annotation and not lookup and _text(tag):
            by_id[name] = tag
            current = "text"
        else:
            raise ValueError("Require whole group codes or nonempty text annotations")
        if kind is not None and kind != current:
            raise ValueError("Mixed group code types")
        kind = current
    blocks, used = {}, {}
    for name, row in zip(ids, data, strict=True):
        tag = by_id[name]
        blocks.setdefault(tag, []).append(row)
        used.setdefault(tag, []).append(name)
    if len(ids) < 8 or len(blocks) < 2 or min(map(len, blocks.values())) < 2 or len(ids)-len(blocks) < len(features):
        raise ValueError("Require eight samples, two or more groups of at least two and enough residual degrees of freedom")
    return blocks, used, features, test


def _scatter(blocks):
    # Shift first and use one exact binary scale per column. Multiplying the
    # sums of products by a common denominator leaves generalized roots unchanged.
    n = sum(map(len, blocks))
    rows = [r for block in blocks for r in block]
    lengths = [len(b) for b in blocks]
    common = lcm(n, *lengths)
    columns = []
    for data in zip(*rows, strict=True):
        pairs = [x.as_integer_ratio() for x in data]
        scale = max(b for a, b in pairs)
        values = [a*(scale//b) for a, b in pairs]
        columns.append([v-values[0] for v in values])
    p = len(columns)
    offsets = [0]
    for count in lengths:
        offsets.append(offsets[-1]+count)
    sums = [[sum(col[a:b]) for a, b in zip(offsets, offsets[1:])] for col in columns]
    total = [sum(part) for part in sums]
    e, h = [[0]*p for _ in columns], [[0]*p for _ in columns]
    for i in range(p):
        for j in range(i+1):
            center = sum(x*y*(common//m) for x, y, m in zip(sums[i], sums[j], lengths, strict=True))
            cross = sum(x*y for x, y in zip(columns[i], columns[j], strict=True))
            e[j][i] = e[i][j] = common*cross-center
            h[j][i] = h[i][j] = center-total[i]*total[j]*(common//n)
    return e, h


def _factor(matrix, change=None):
    # Differentiate the fraction-free determinant recurrence at t=0
    # for matrix + t*change. Its logarithmic derivative is tr(matrix^-1 change).
    a = [row[:] for row in matrix]
    b = [row[:] for row in change] if change is not None else None
    last, diff = 1, 0
    for k in range(len(a)):
        pivot = a[k][k]
        if pivot <= 0:
            if b is None:
                return False
            raise ValueError("Singular within-group covariance")
        for i in range(k+1, len(a)):
            for j in range(i, len(a)):
                value = (pivot*a[i][j]-a[i][k]*a[k][j])//last
                if b is not None:
                    delta = b[k][k]*a[i][j]+pivot*b[i][j]-b[i][k]*a[k][j]-a[i][k]*b[k][j]
                    b[i][j] = b[j][i] = (delta-value*diff)//last
                a[i][j] = a[j][i] = value
        last = pivot
        if b is not None:
            diff = b[k][k]
    if b is None:
        return True
    return last, Fraction(diff, last)


def _largest(e, h, trace):
    # A strict positive definite upper bound is equivalent to x E - H > 0.
    # Bisection also works with coincident leading roots.
    if not trace:
        return trace
    lo, hi = Fraction(), trace
    for _ in range(80):
        mid = (lo+hi)/2
        trial = [[a*mid.numerator-b*mid.denominator for a, b in zip(x, y, strict=True)]
                 for x, y in zip(e, h, strict=True)]
        if _factor(trial):
            hi = mid
        else:
            lo = mid
    return (lo+hi)/2


def _decimal(value):
    return Decimal(value.numerator)/value.denominator


def _statistics(e, h, q, df, test):
    p = len(e)
    s, m = min(p, q), max(p, q)
    de, trace = _factor(e, h)
    if test == "hotelling_lawley":
        num, den = s*m, s*(df-p-1)+2
        if den <= 0:
            raise ValueError("Nonpositive denominator degrees of freedom")
        return trace, trace*den/(s*num), num, den
    if test == "roy":
        value = trace if s == 1 else _largest(e, h, trace)
        den = df-m+q
        return value, value*den/m, m, den
    total = [[x+y for x, y in zip(a, b, strict=True)] for a, b in zip(e, h, strict=True)]
    dt, pillai = _factor(total, h)
    if test == "pillai":
        num, den = s*m, s*(df-p+s)
        return pillai, pillai*den/((s-pillai)*num), num, den
    num = p*q
    c = p*p+q*q-5
    power = (Decimal(num*num-4)/c).sqrt() if c > 0 else Decimal(1)
    den = (Decimal(2*df-p+q-1)*power-(num-2))/2
    if den <= 0:
        raise ValueError("Nonpositive denominator degrees of freedom")
    # Avoid loss in exp(log(1+d)/power)-1 for very small effects.
    d = Decimal(dt-de)/de
    ratio = d/power if d < Decimal("1e-28") else ((1+d).ln()/power).exp()-1
    return Fraction(de, dt), ratio*den/num, num, den


def _rounded(x):
    x = Fraction(x)
    if x > 1.7976931348623157e308:
        raise ValueError("Statistic exceeds binary64 range")
    z = float(x)
    if abs(Fraction(z)-x)*10**14 > x:
        raise ValueError("Statistic below reliable binary64 precision")
    return z


def _probability(f, p, df):
    if not f:
        return 1.
    with localcontext() as ctx:
        ctx.prec = 42
        a, b = Decimal(p)/2, Decimal(df)/2
        r = _decimal(Fraction(f))*a/b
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
    blocks, used, features, test = _groups(inputs, params)
    n, k = sum(map(len, blocks.values())), len(blocks)
    e, h = _scatter(list(blocks.values()))
    with localcontext() as ctx:
        ctx.prec = 60
        stat, f, num, den = _statistics(e, h, k-1, n-k, test)
        p = _probability(f, num, den)
        result = [_rounded(stat), _rounded(f), num, _rounded(den), p]
    names = ["statistic", "approx_f", "num_df", "den_df", "p_value"]
    form = dict(dims=["statistic", "value"], labels={"statistic": dict(zip(names, range(5), strict=True)),
                "value": {"value": 0}}, data=[[x] for x in result], info={"missing_code": None}, axis_info={})
    log = dict(zip(names, result, strict=True))
    log.update(test=test, n_samples=n, n_groups=k, n_responses=len(features), groups=sorted(used),
               samples=used, responses=features, probability_underflow=p == 0)
    return {"form": form, "summary": log}

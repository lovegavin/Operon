"""Pooled two-sample Hotelling statistic under docs/protocol/operator.md."""

from fractions import Fraction
from math import isfinite

INPUTS = {"measurements": "form", "groups": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "group_dim": {"type": "string", "required": False},
    "group_label": {"type": "string", "required": True},
    "group_a": {"type": "string", "required": True},
    "group_b": {"type": "string", "required": True},
    "group_source": {"type": "string", "required": False},
    "sample_id": {"type": "string", "required": False},
}
_GLOBAL = {"missing_code", "representation", "transform", "encoders", "method", "normal_score",
           "lower", "upper", "ploidy", "alphabet"}


def _text(x):
    return type(x) is str and x.strip() and "\0" not in x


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
            or sample not in dims or field not in dims or not grouping and sample == field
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
            or not params.keys() <= PARAMETERS.keys() or not {"group_a", "group_b", "group_label"} <= params.keys()
            or not all(map(_text, params.values()))):
        raise ValueError("Supply both Forms and named groups in the declared parameters")
    a, b, key = params["group_a"], params["group_b"], params["group_label"]
    sample, feature = params.get("sample_dim", "sample"), params.get("feature_dim", "feature")
    ident = params.get("sample_id")
    source = params.get("group_source", "column")
    if source not in ("column", "annotation") or a == b or (source == "annotation" and ident == key):
        raise ValueError("Check distinct groups, grouping source and ID annotation")
    ids, data, _, features = _matrix(inputs["measurements"], sample, feature, ident, False)
    f = inputs["groups"]
    keys, rows, other, columns = _matrix(f, sample, params.get("group_dim", sample), ident, True)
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
    blocks, used, excluded = {a: [], b: []}, {a: [], b: []}, []
    for name, row in zip(ids, data, strict=True):
        tag = by_id[name]
        if tag in blocks:
            blocks[tag].append(row)
            used[tag].append(name)
        else:
            excluded.append(name)
    x, y = blocks[a], blocks[b]
    if min(len(x), len(y)) < 2 or len(x)+len(y) <= len(features)+1:
        raise ValueError("Insufficient observations for the selected groups and dimension")
    return x, y, used, excluded, features


def _moments(data):
    n = len(data)
    centered, means, scales = [], [], []
    for col in zip(*data, strict=True):
        scale = max(x.as_integer_ratio()[1] for x in col)
        vals = [num*(scale//den) for num, den in (x.as_integer_ratio() for x in col)]
        total = sum(vals)
        centered.append([n*x-total for x in vals])
        means.append(Fraction(total, n*scale))
        scales.append(n*scale)
    scatter = [[Fraction(sum(x*y for x, y in zip(a, b, strict=True)), scales[i]*scales[j])
                for j, b in enumerate(centered)] for i, a in enumerate(centered)]
    return means, scatter


def _quadratic(x, y):
    # Eliminate on the pooled scatter, accumulating each squared contrast.
    u, s = _moments(x)
    v, t = _moments(y)
    h = [a-b for a, b in zip(u, v, strict=True)]
    mat = [[a+b for a, b in zip(one, two, strict=True)] for one, two in zip(s, t, strict=True)]
    value = Fraction(0)
    for i, row in enumerate(mat):
        pivot = row[i]
        if pivot <= 0:
            raise ValueError("Pooled covariance is singular")
        value += h[i]*h[i]/pivot
        for j in range(i+1, len(h)):
            ratio = mat[j][i]/pivot
            h[j] -= ratio*h[i]
            for k in range(i+1, len(h)):
                mat[j][k] -= ratio*row[k]
    return value


def _rounded(x):
    if x > 1.7976931348623157e308:
        raise ValueError("Statistic exceeds binary64 range")
    z = float(x)
    if abs(Fraction(z)-x)*10**14 > x:
        raise ValueError("Statistic below reliable binary64 precision")
    return z


def _probability(t2, p, df, residual):
    if not t2:
        return 1.
    with localcontext() as ctx:
        ctx.prec = 42
        a, b = Decimal(p)/2, Decimal(df)/2
        r = Decimal(t2.numerator)/Decimal(t2.denominator)/residual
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
    x, y, used, excluded, features = _groups(inputs, params)
    m, n, p = len(x), len(y), len(features)
    df, residual = m+n-p-1, m+n-2
    t2 = _quadratic(x, y)*Fraction(m*n*residual, m+n)
    statistic = t2*Fraction(df, residual*p)
    rounded_t2, rounded_f = _rounded(t2), _rounded(statistic)
    probability = _probability(t2, p, df, residual)
    fields = ["T2", "F", "df1", "df2", "p", "n_a", "n_b", "n_features"]
    values = [rounded_t2, rounded_f, p, df, probability, m, n, p]
    form = dict(dims=["statistic", "value"], labels={"statistic": dict(zip(fields, range(8), strict=True)),
                "value": {"value": 0}}, data=[[x] for x in values], info={"missing_code": None}, axis_info={})
    summary = dict(zip(fields, values, strict=True))
    summary.update(group_a=params["group_a"], group_b=params["group_b"], samples=used, excluded=excluded,
                   features=features, probability_underflow=probability == 0)
    return {"form": form, "summary": summary}

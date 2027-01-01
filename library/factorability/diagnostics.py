"""Factorability diagnostics on complete cases under docs/protocol/form-info.md."""

from decimal import Decimal, localcontext
from fractions import Fraction
import math

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
}
_GLOBAL = {"missing_code", "representation", "transform", "encoders", "method",
           "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _name(x):
    return type(x) is str and x.strip() and "\0" not in x


def _labels(form, sizes):
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(labels, dict) or labels.keys() != sizes.keys()
            or not isinstance(axes, dict) or not axes.keys() <= sizes.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None):
        raise ValueError("Expected labeled axes and a null missing marker")
    if info.keys() & {"ploidy", "alphabet"}:
        raise ValueError("Expected numeric scores without allele or sequence semantics")
    enc = info.get("encoders", {})
    if not isinstance(enc, dict) or not enc.keys() <= sizes.keys():
        raise ValueError("Invalid encoder axes")
    if "representation" in info and not _name(info["representation"]):
        raise ValueError("Invalid value representation")
    transform = info.get("transform")
    if "transform" in info and not _name(transform):
        raise ValueError("Invalid transformation")
    if transform == "rank":
        if (info.get("method") not in ("min", "max", "average", "dense", "ordinal")
                or type(info.get("normal_score")) is not bool):
            raise ValueError("Incomplete rank metadata")
    elif info.keys() & {"method", "normal_score"}:
        raise ValueError("Unexpected rank properties")
    if transform == "winsorize":
        low, high = info.get("lower"), info.get("upper")
        if type(low) not in (int, float) or type(high) not in (int, float) or not 0 <= low < high <= 100:
            raise ValueError("Invalid winsorization percentiles")
    elif info.keys() & {"lower", "upper"}:
        raise ValueError("Unexpected winsorization properties")
    ordered, bound = {}, set()
    for dim, n in sizes.items():
        pos = labels[dim]
        if (not isinstance(pos, dict) or len(pos) != n
                or any(not _name(k) or type(i) is not int for k, i in pos.items())
                or set(pos.values()) != set(range(n))):
            raise ValueError("Each variable and sample needs one distinct label")
        ordered[dim] = sorted(pos, key=pos.get)
        keys = axes.get(dim, [])
        if not isinstance(keys, list):
            raise ValueError("Missing axis annotation names")
        for key in keys:
            if (not _name(key) or key in bound or key in _GLOBAL or not isinstance(info.get(key), list)
                    or len(info[key]) != n or any(isinstance(v, (list, dict)) for v in info[key])):
                raise ValueError("Misaligned, conflicting or missing annotation")
            bound.add(key)
        targets = enc.get(dim, {})
        if (not isinstance(targets, dict) or not targets.keys() <= set(keys)
                or targets.keys() & pos.keys()):
            raise ValueError("Use numeric scores without variable or sample coding")
        for codec in targets.values():
            if (not isinstance(codec, dict) or not codec
                    or any(not _name(k) or type(i) is not int for k, i in codec.items())
                    or len(set(codec.values())) != len(codec)):
                raise ValueError("Invalid encoding of annotations")
    return ordered


def _complete(form, params):
    if not isinstance(form, dict) or form.keys() != {"dims", "labels", "data", "axis_info", "info"}:
        raise ValueError("Expected one numeric matrix Form")
    samples, variables = params.get("sample_dim", "sample"), params.get("feature_dim", "feature")
    dims, data = form["dims"], form["data"]
    if (not _name(samples) or not _name(variables) or samples == variables
            or dims not in ([samples, variables], [variables, samples])):
        raise ValueError("Select separate sample and variable dimensions")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(r, list) or len(r) != len(data[0]) for r in data)):
        raise ValueError("Expected a nonempty rectangular matrix")
    ordered = _labels(form, {dims[0]: len(data), dims[1]: len(data[0])})
    names, ids = ordered[variables], ordered[samples]
    if len(names) < 2:
        raise ValueError("At least two variables are required")
    rows = data if dims[0] == samples else zip(*data, strict=True)
    kept, matrix = [], []
    for label, row in zip(ids, rows, strict=True):
        if any(x is not None and (type(x) not in (int, float) or not -1.7976931348623157e308 <= x <= 1.7976931348623157e308)
               for x in row):
            raise ValueError("Only finite numeric measurements or null are supported")
        if None not in row:
            kept.append(label)
            matrix.append(row)
    if len(kept) <= len(names):
        raise ValueError("Need more complete observations than variables")
    return names, kept, matrix, len(ids) - len(kept)


def _cross_products(matrix):
    # Center integer and binary64 measurements exactly in each column's own units.
    n = len(matrix)
    columns = []
    for col in zip(*matrix, strict=True):
        pairs = [x.as_integer_ratio() for x in col]
        scale = max(q for _, q in pairs)
        integers = [p * (scale // q) for p, q in pairs]
        total = sum(integers)
        values = [n * x - total for x in integers]
        if not any(values):
            raise ValueError("Constant variable after excluding incomplete observations")
        columns.append(values)
    return [[sum(x*y for x, y in zip(a, b, strict=True)) for b in columns] for a in columns]


def _eliminate(gram, inverse):
    # The Gram matrix is positive semidefinite. Its pivots and inverse are rational.
    p = len(gram)
    work = [[Fraction(x) for x in row] for row in gram]
    if inverse:
        for i, row in enumerate(work):
            row.extend(Fraction(int(i == j)) for j in range(p))
    determinant = Fraction(1)
    for i in range(p):
        pivot = work[i][i]
        if pivot <= 0:
            raise ValueError("Singular correlation matrix")
        determinant *= pivot / gram[i][i]
        work[i] = [x / pivot for x in work[i]]
        for j in range(0 if inverse else i + 1, p):
            if j != i and work[j][i]:
                factor = work[j][i]
                work[j] = [a - factor*b for a, b in zip(work[j], work[i], strict=True)]
    return determinant, [row[p:] for row in work] if inverse else None


def _squares(a):
    # The squared correlations do not require a square root.
    return [sum(Fraction(a[i][j]**2, a[i][i]*a[j][j]) for j in range(len(a)) if i != j)
            for i in range(len(a))]


def _adequacy(gram):
    _, inverse = _eliminate(gram, True)
    raw, partial = _squares(gram), _squares(inverse)
    denom = [u+v for u, v in zip(raw, partial, strict=True)]
    if not all(denom):
        raise ValueError("Undefined KMO for an uncorrelated variable")
    return [float(sum(raw)/sum(denom))] + [float(a/b) for a, b in zip(raw, denom, strict=True)]


def _sphericity(gram, n):
    det, _ = _eliminate(gram, False)
    p = len(gram)
    df = p * (p-1) // 2
    with localcontext() as ctx:
        ctx.prec = 50
        # Keep the small departure from the identity when division rounds the determinant to one.
        distance = Decimal(det.denominator - det.numerator) / Decimal(det.denominator)
        if distance < Decimal("1e-25"):
            logdet = -(distance + distance*distance/2)
        else:
            logdet = (Decimal(det.numerator) / Decimal(det.denominator)).ln()
        chisq = float(-logdet * (Decimal(n-1) - Decimal(2*p+5)/6)) if det != 1 else 0.0
    if det != 1 and (chisq == 0 or float(logdet) == 0):
        raise ValueError("Nonzero statistic below the finite output range")
    probability = _chi_tail(chisq, df)
    if not (math.isfinite(chisq) and chisq >= 0 and 0 <= probability <= 1):
        raise ValueError("Invalid Bartlett statistic or upper tail")
    return [chisq, df, probability, n, p], float(logdet)


def _diagnose(inputs, params, method):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys():
        raise ValueError("Expected one Form input")
    if not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unexpected factorability parameter")
    names, retained, matrix, dropped = _complete(inputs["form"], params)
    gram = _cross_products(matrix)
    summary = dict(method=method, variables=names, retained_ids=retained, dropped=dropped,
                   n_subjects=len(matrix), n_variables=len(names))
    if method == "kmo_test":
        fields = ["MSA_overall", *["MSA:" + s for s in names]]
        values = _adequacy(gram)
        summary.update(msa_overall=values[0], msa=dict(zip(names, values[1:], strict=True)))
    else:
        fields = ["chisq", "df", "p", "n", "n_variables"]
        values, logdet = _sphericity(gram, len(matrix))
        summary.update(zip(fields, values, strict=True))
        summary["log_determinant"] = logdet
    result = dict(dims=["statistic", "value"], axis_info={}, info={"missing_code": None},
                  labels={"statistic": {v: i for i, v in enumerate(fields)}, "value": {"value": 0}},
                  data=[[x] for x in values])
    return {"form": result, "summary": summary}

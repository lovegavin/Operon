"""Controlled linear association for three aligned matrices under docs/protocol/operator.md."""

from math import gcd, isfinite, isqrt, sqrt


INPUTS = {"left": "form", "right": "form", "controls": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "id_column": {"type": "string", "required": False},
    "pairing": {"type": "string", "required": False},
    "samples": {"type": "string", "required": False},
    "missing": {"type": "string", "required": False},
    "left_label": {"type": "string", "required": True},
    "right_label": {"type": "string", "required": True},
}
_FIELDS = ("r", "t", "p", "df")
_PROPERTIES = {"transform", "representation", "method", "normal_score", "upper", "lower", "ploidy", "alphabet"}
_RESERVED = _PROPERTIES | {"missing_code", "encoders", "spot", "row", "col", "x", "y", "total"}


def _text(v):
    return isinstance(v, str) and bool(v.strip())


def _table(form, key):
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "info", "axis_info", "labels"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Require sample and feature axes in each Form")
    data, info, axes, labels = (form[k] for k in ("data", "info", "axis_info", "labels"))
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require missing_code=null")
    if info.keys() & _PROPERTIES:
        raise ValueError("Conflicting value properties for quantitative regression")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)):
        raise ValueError("Expected a nonempty rectangular matrix")
    if any(v is not None and not (type(v) is int and abs(v) < 2**53 or type(v) is float and isfinite(v))
           for row in data for v in row):
        raise ValueError("Expected finite measurements, integer magnitudes below 2^53 or null")
    encoders = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(encoders, dict) or not encoders.keys() <= labels.keys()):
        raise ValueError("Invalid axis mappings")
    bound = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
        index, names = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(names, list)
                or any(not _text(k) or type(v) is not int for k, v in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid labels or positions")
        for field in names:
            if (not _text(field) or field in bound or field in ("missing_code", "encoders")
                    or not isinstance(info.get(field), list) or len(info[field]) != size
                    or any(v is not None and type(v) not in (float, int, str) for v in info[field])):
                raise ValueError("Invalid axis annotation")
            bound.add(field)
        codes = encoders.get(dim, {})
        if not isinstance(codes, dict) or not codes.keys() <= set(names) or codes.keys() & index.keys():
            raise ValueError("Require unencoded measurements and unambiguous annotation encoders")
    if key is None:
        ids = sorted(labels["sample"], key=labels["sample"].get)
    else:
        if key not in axes.get("sample", []) or key in encoders.get("sample", {}):
            raise ValueError("Choose an unencoded sample annotation for id_column")
        ids = info[key]
        if not all(map(_text, ids)) or len(set(ids)) != len(ids):
            raise ValueError("Expected distinct nonempty text sample IDs")
    rows = data if form["dims"][0] == "sample" else zip(*data, strict=True)
    return dict(zip(ids, rows, strict=True)), sorted(labels["feature"], key=labels["feature"].get)


def _center(table, ids, index):
    # A common power of two represents the measurements exactly. When requested,
    # mean imputation precedes matching and uses the original column's denominator.
    pairs = {k: row[index].as_integer_ratio() for k, row in table.items() if row[index] is not None}
    if not pairs:
        raise ValueError("Cannot impute an entirely missing column")
    scale = max(d for _, d in pairs.values())
    values = {k: a * (scale // d) for k, (a, d) in pairs.items()}
    total = sum(values.values())
    kept = [values[k] * len(values) if k in values else total for k in ids]
    center = sum(kept)
    return _reduce([x * len(ids) - center for x in kept])


def _reduce(v):
    factor = gcd(*v)
    return [x // factor for x in v] if factor > 1 else v


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b, strict=True))


def _residual(original, basis):
    # Integer projections remove exactly dependent columns. Positive rescaling
    # preserves the direction, including the sign of the partial correlation.
    vector = original
    for q, norm2 in basis:
        projection = _dot(vector, q)
        if projection:
            vector = _reduce([norm2*x - projection*y for x, y in zip(vector, q, strict=True)])
    size = _dot(vector, vector)
    if size and _dot(vector, original)**2 * 10**20 <= size * _dot(original, original):
        raise ValueError("Nearly dependent columns leave uncertain residual variation")
    return vector, size


def _test(left, right, df):
    x, xx = left
    y, yy = right
    if not xx or not yy:
        raise ValueError("No residual variation after controlling for covariates")
    xy = _dot(x, y)
    product = xx*yy
    gap = product - xy*xy
    if gap * 10**12 <= 2*product:
        raise ValueError("Perfect or near-perfect residual correlation")
    r = (xy << 64) / isqrt(product << 128)
    t = sqrt(df) * ((xy << 64) / isqrt(gap << 128))
    _, p = _f_tails(t*t, 1, df)
    return [r, t, p, df]


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or not params.keys() <= PARAMETERS.keys() or not all(map(_text, params.values()))):
        raise ValueError("Expected left, right and controls Forms and named text parameters")
    fields = [params.get(k) for k in ("left_label", "right_label")]
    if (not all(map(_text, fields)) or len(set(fields)) != 2
            or set(fields) & (_RESERVED | set(_FIELDS))):
        raise ValueError("Choose two distinct non-reserved output label column names")
    pairing = params.get("pairing", "label")
    samples = params.get("samples", "strict")
    missing = params.get("missing", "reject")
    if (pairing not in ("label", "position") or samples not in ("strict", "shared")
            or missing not in ("reject", "complete", "mean")):
        raise ValueError("Invalid pairing, samples or missing option")
    tables = {k: _table(inputs[k], params.get("id_column")) for k in INPUTS}
    (left, xnames), (right, ynames), (controls, cnames) = tables.values()
    if len(xnames) != len(ynames) or (pairing == "label" and set(xnames) != set(ynames)):
        raise ValueError("Feature mismatch between the two paired matrices")
    if samples == "strict" and not left.keys() == right.keys() == controls.keys():
        raise ValueError("Sample ID sets do not match")
    shared = [k for k in left if k in right and k in controls]
    matrices = [left, right, controls]
    incomplete = {k for k in shared if any(None in table[k] for table in matrices)}
    if missing == "reject" and incomplete:
        raise ValueError("Missing measurements among matched samples")
    ids = [k for k in shared if missing != "complete" or k not in incomplete]
    if len(ids) < 3:
        raise ValueError("Not enough matched samples")
    basis = []
    for j in range(len(cnames)):
        residual = _residual(_center(controls, ids, j), basis)
        if residual[1]:
            basis.append(residual)
    rank = len(basis) + 1
    df = len(ids) - rank - 1
    if df <= 0:
        raise ValueError("Require positive residual degrees of freedom")
    order = xnames if pairing == "label" else ynames
    positions = {k: j for j, k in enumerate(ynames)}
    rows = [_test(_residual(_center(left, ids, i), basis),
                  _residual(_center(right, ids, positions[name]), basis), df)
            for i, name in enumerate(order)]
    labels = {"sample": {k: i for i, k in enumerate(xnames)}, "feature": {k: i for i, k in enumerate(_FIELDS)}}
    info = {fields[0]: xnames, fields[1]: order, "missing_code": None, "representation": "partial.pearson"}
    result = dict(data=rows, dims=["sample", "feature"], labels=labels, axis_info={"sample": fields}, info=info)
    used = set(ids)
    log = dict(n=len(ids), features=len(xnames), covariates=len(cnames), design_rank=rank, df=df,
               imputed=sum(row.count(None) for table in matrices for k, row in table.items() if k in used),
               sample_ids=ids, excluded={k: [s for s in table if s not in used] for k, (table, _) in tables.items()},
               control_names=cnames, pairing=pairing, samples=samples, missing=missing)
    return {"form": result, "summary": log}

"""Sample standardization, with missing scores set to zero."""

from math import isqrt, ldexp
from sys import float_info


PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "dim": {"type": "string", "required": False},
}
OUTPUTS = {"form": "form", "summary": "json"}


def _number(value):
    return type(value) in (int, float) and -float_info.max <= value <= float_info.max


def _matrix(form):
    if not isinstance(form, dict):
        raise ValueError("Expected a numeric matrix Form")
    dims, labels, rows = form.get("dims"), form.get("labels"), form.get("data")
    info, axes = form.get("info", {}), form.get("axis_info", {})
    if (not isinstance(dims, list) or len(dims) != 2 or not all(isinstance(d, str) and d for d in dims)
            or dims[0] == dims[1] or not isinstance(labels, dict) or labels.keys() != set(dims)):
        raise ValueError("Expected two distinct labeled dimensions")
    if (not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]
            or any(not isinstance(row, list) or len(row) != len(rows[0]) for row in rows)):
        raise ValueError("Expected a non-empty rectangular matrix")
    if not isinstance(info, dict) or not isinstance(axes, dict) or not axes.keys() <= set(dims):
        raise ValueError("Invalid Form metadata")
    if info.get("missing_code") is not None or any(x is not None and not _number(x) for row in rows for x in row):
        raise ValueError("Use finite numbers and null for missing values")
    bound = set()
    for dim, size in zip(dims, (len(rows), len(rows[0]))):
        mapping = labels[dim]
        if (not isinstance(mapping, dict) or len(mapping) != size
                or any(type(i) is not int for i in mapping.values()) or set(mapping.values()) != set(range(size))):
            raise ValueError(f"Invalid labels for {dim}")
        fields = axes.get(dim, [])
        if not isinstance(fields, list):
            raise ValueError(f"Invalid axis metadata for {dim}")
        for field in fields:
            if (not isinstance(field, str) or field in bound or not isinstance(info.get(field), list)
                    or len(info[field]) != size or any(isinstance(x, list) for x in info[field])):
                raise ValueError(f"Invalid axis field for {dim}")
            bound.add(field)
    return dims, rows


def _sqrt32(square, denominator):
    # Round sqrt(square / denominator) once. A binary64 step can land
    # exactly on a binary32 midpoint, even when the true score lies to one side.
    if not square:
        return 0.0
    shift = 23 - (square.bit_length() - denominator.bit_length()) // 2
    if shift < 0:
        denominator <<= -2 * shift
    else:
        shift = min(149, shift)
        square <<= 2 * shift
    # The bit lengths can overestimate the exponent by one. For a normal
    # result we need at least 2**23 units, hence 2**46 in squared units.
    if shift < 149 and square < denominator << 46:
        square <<= 2
        shift += 1
    units = isqrt(square // denominator)
    delta = 4 * square - (2 * units + 1) ** 2 * denominator
    if delta > 0 or (delta == 0 and units % 2):
        units += 1
    return ldexp(units, -shift)


def _derived(form, data, **updates):
    axes = form.get("axis_info", {})
    info = dict(form.get("info", {}))
    bound = {field for fields in axes.values() for field in fields}
    reserved = {"ploidy", "alphabet", "representation", "missing_code", "encoders"}
    conflicts = bound & (reserved | updates.keys())
    if conflicts:
        raise ValueError(f"Reserved axis annotations: {sorted(conflicts)}")
    for field in ("representation", "ploidy", "alphabet", "transform", "lower", "upper", "method", "normal_score"):
        if field not in bound:
            info.pop(field, None)
    retained = {}
    encoders = info.pop("encoders", {})
    if not isinstance(encoders, dict):
        raise ValueError("Invalid encoders")
    for dim, fields in encoders.items():
        if not isinstance(fields, dict):
            raise ValueError("Invalid encoders")
        keep = {name: value for name, value in fields.items() if name in axes.get(dim, [])}
        if keep:
            retained[dim] = keep
    if retained:
        info["encoders"] = retained
    info.update(missing_code=None, **updates)
    return dict(form, info=info, data=data)


def _standardized(vector):
    # A rounded sample mean can coincide with either of two adjacent values.
    # Use an exact common binary unit for centering and the squared spread.
    ratios = [x.as_integer_ratio() for x in vector if x is not None]
    n = len(ratios)
    unit = max((d for _, d in ratios), default=1)
    values = [a * (unit // d) for a, d in ratios]
    total = sum(values)
    # n times the sum of squared deviations; sample variance divides by n*(n-1).
    scatter = n * sum(x * x for x in values) - total * total
    if scatter > n * (n - 1) * (unit * int(float_info.max)) ** 2:
        raise ValueError("Sample deviation exceeds the finite range")
    for x in values:
        residual = n * x - total
        score = _sqrt32(residual * residual * (n - 1), n * scatter)
        yield -score if residual < 0 else score


def run(inputs, params):
    dims, rows = _matrix(inputs["form"])
    sample = params.get("sample_dim", "sample")
    feature = params.get("feature_dim", "feature")
    if sample == feature or sample not in dims or feature not in dims:
        raise ValueError("Expected distinct sample and feature dimensions")
    sizes = dict(zip(dims, (len(rows), len(rows[0]))))
    summary = {"n_samples": sizes[sample], "n_features": sizes[feature]}
    dim = params.get("dim", feature)
    if dim not in dims or sizes[dim] < 2:
        raise ValueError("Expected a scaling dimension with at least two positions")
    scores = []
    for vector in (zip(*rows) if dim == dims[0] else rows):
        observed = _standardized(vector)
        scores.append([next(observed) if x is not None else 0.0 for x in vector])
    data = [list(row) for row in zip(*scores)] if dim == dims[0] else scores
    return {"form": _derived(inputs["form"], data, transform="zscore"), "summary": dict(summary, dim=dim)}

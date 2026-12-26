"""Mean-impute, then clip each feature at inclusive percentiles."""

from fractions import Fraction
from math import ldexp
from statistics import mean
from struct import pack, unpack
from sys import float_info


PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "lower": {"type": "number", "required": False},
    "upper": {"type": "number", "required": False},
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


def _float32(value):
    # Rounding an exact integer or interpolated fraction to binary64 first
    # can put it on the wrong side of a binary32 midpoint.
    if type(value) is not float and value and (type(value) is not int or abs(value) >= 2**53):
        n, d = abs(value).as_integer_ratio()
        exponent = n.bit_length() - d.bit_length()
        if n << max(-exponent, 0) < d << max(exponent, 0):
            exponent -= 1
        if exponent > 127:
            raise ValueError("Result exceeds the finite float32 range")
        shift = max(-149, exponent - 23)
        ticks = round(Fraction(n << max(-shift, 0), d << max(shift, 0)))
        magnitude = ldexp(ticks, shift)
        value = -magnitude if value < 0 else magnitude
    try:
        result, = unpack("!f", pack("!f", value))
    except OverflowError as error:
        raise ValueError("Result exceeds the finite float32 range") from error
    if not _number(result):
        raise ValueError("Non-finite result")
    return result


def _percentile(ordered, percentile, exact):
    ratio = Fraction(percentile) / 100 if exact else percentile / 100
    index = (len(ordered) - 1) * ratio
    left = int(index)
    fraction = index - left
    if not fraction:
        return ordered[left]
    if not exact:
        return (1 - fraction) * ordered[left] + fraction * ordered[left + 1]
    bound = (1 - fraction) * Fraction(ordered[left]) + fraction * Fraction(ordered[left + 1])
    return bound.numerator if bound.denominator == 1 else bound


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


def run(inputs, params):
    dims, rows = _matrix(inputs["form"])
    sample = params.get("sample_dim", "sample")
    feature = params.get("feature_dim", "feature")
    if sample == feature or sample not in dims or feature not in dims:
        raise ValueError("Expected distinct sample and feature dimensions")
    sizes = dict(zip(dims, (len(rows), len(rows[0]))))
    summary = {"n_samples": sizes[sample], "n_features": sizes[feature]}
    lower, upper = params.get("lower", 5.0), params.get("upper", 95.0)
    if not _number(lower) or not _number(upper) or not 0 <= lower < upper <= 100:
        raise ValueError("Expected 0 <= lower < upper <= 100")
    if sizes[sample] < 2:
        raise ValueError("Expected at least two samples")
    columns = zip(*rows) if sample == dims[0] else rows
    transformed = []
    for column in columns:
        valid = [x for x in column if x is not None]
        # Include float inputs near the integer spacing boundary. Their
        # interpolated bounds need not be representable as binary64.
        exact = any(abs(x) >= 2**52 for x in valid)
        values = column
        if len(valid) < len(column):
            if exact:
                fill = sum(map(Fraction, valid)) / len(valid)
            else:
                fill = mean(valid) if valid else 0.0
            values = [x if x is not None else fill for x in column]
        ordered = sorted(values)
        low = _percentile(ordered, lower, exact)
        high = _percentile(ordered, upper, exact)
        transformed.append([_float32(min(high, max(low, x))) for x in values])
    data = [list(row) for row in zip(*transformed)] if sample == dims[0] else transformed
    limits = {"lower": float(lower), "upper": float(upper)}
    result = _derived(inputs["form"], data, transform="winsorize", **limits)
    return {"form": result, "summary": {**summary, **limits}}

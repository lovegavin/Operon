"""Center on the median and divide by the interquartile range."""

from struct import pack, unpack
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


def _float32(value):
    try:
        result, = unpack("!f", pack("!f", value))
    except OverflowError as error:
        raise ValueError("Result exceeds the finite float32 range") from error
    if not _number(result):
        raise ValueError("Non-finite result")
    return result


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
    # Work in quarter units so that neither the median nor the inclusive
    # quartiles need rounding before subtracting a large common offset.
    ratios = [x.as_integer_ratio() for x in vector if x is not None]
    if len(ratios) < 2:
        yield from (0.0 for _ in ratios)
        return
    unit = max(d for _, d in ratios)
    values = [a * (unit // d) for a, d in ratios]
    ordered = sorted(values)

    def quartile(k):
        i, r = divmod(k * (len(ordered) - 1), 4)
        return (4 - r) * ordered[i] + r * ordered[i + 1]

    center = quartile(2)
    spread = quartile(3) - quartile(1)
    if spread > 4 * unit * int(float_info.max):
        raise ValueError("Interquartile range exceeds the finite range")
    for x in values:
        try:
            yield (4 * x - center) / (spread or 4 * unit)
        except OverflowError as error:
            raise ValueError("Result exceeds the finite float32 range") from error


def run(inputs, params):
    dims, rows = _matrix(inputs["form"])
    sample = params.get("sample_dim", "sample")
    feature = params.get("feature_dim", "feature")
    if sample == feature or sample not in dims or feature not in dims:
        raise ValueError("Expected distinct sample and feature dimensions")
    sizes = dict(zip(dims, (len(rows), len(rows[0]))))
    summary = {"n_samples": sizes[sample], "n_features": sizes[feature]}
    dim = params.get("dim", "sample")
    if dim not in dims:
        raise ValueError("Unknown scaling dimension")
    scores = []
    for vector in (zip(*rows) if dim == dims[0] else rows):
        observed = _standardized(vector)
        scores.append([_float32(next(observed)) if x is not None else 0.0 for x in vector])
    data = [list(row) for row in zip(*scores)] if dim == dims[0] else scores
    result = _derived(inputs["form"], data, transform="robust_scale")
    return {"form": result, "summary": dict(summary, dim=dim)}

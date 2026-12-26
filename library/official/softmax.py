"""Softmax along a named matrix dimension, treating a missing input as zero."""

from collections import Counter
from decimal import Context, Decimal, localcontext
from math import exp, fsum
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
                or any(not isinstance(k, str) or type(i) is not int for k, i in mapping.items())
                or set(mapping.values()) != set(range(size))):
            raise ValueError(f"Invalid labels for {dim}")
        fields = axes.get(dim, [])
        if not isinstance(fields, list):
            raise ValueError(f"Invalid axis metadata for {dim}")
        for field in fields:
            if (not isinstance(field, str) or field in bound or not isinstance(info.get(field), list)
                    or len(info[field]) != size or any(isinstance(x, (list, dict)) for x in info[field])):
                raise ValueError(f"Invalid axis field for {dim}")
            bound.add(field)
    return dims, rows


def _derived(form, data):
    axes = form.get("axis_info", {})
    info = dict(form.get("info", {}))
    bound = {field for fields in axes.values() for field in fields}
    reserved = {"ploidy", "alphabet", "representation", "missing_code", "encoders", "transform"}
    conflicts = bound & reserved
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
    info.update(missing_code=None, transform="softmax")
    return dict(form, info=info, data=data)


def _weight(x, peak):
    # Avoid rounding a large integer before subtraction in a mixed numeric vector.
    if isinstance(x, float) and isinstance(peak, float):
        return exp(x - peak)
    a, b = x.as_integer_ratio()
    c, d = peak.as_integer_ratio()
    try:
        shift = (a * d - b * c) / (b * d)
    except OverflowError:
        return 0.0  # A negative difference beyond binary64 has negligible weight.
    return exp(shift)


def _resolve(filled, peak, scores, pending):
    # Only vectors near a binary32 rounding boundary need this fallback.
    counts = Counter(filled)
    peak = Decimal(peak)
    for digits in (32, 64, 128, 256, 512, 1024):
        with localcontext(Context(prec=digits)):
            # Smaller weights affect only the denominator, by less than
            # len(filled) * 10**-digits. Include that in the error margin.
            cutoff = -max(106, 3 * digits)
            weights = {}
            total = Decimal(0)
            for x, count in counts.items():
                shift = Decimal(x) - peak
                if shift >= cutoff:
                    weights[x] = shift.exp()
                    total += count * weights[x]
            margin = Decimal(len(filled) + 1000).scaleb(2 - digits)
            for i, low, high in pending:
                midpoint = Decimal((low + high) / 2)
                weight = weights[filled[i]]
                delta = weight - total * midpoint
                if abs(delta) <= margin * weight:
                    break
                scores[i] = high if delta > 0 else low
            else:
                return
    raise ValueError("Cannot resolve softmax rounding at float32 precision")


def _scale(vector):
    filled = [0.0 if x is None else x for x in vector]
    peak = max(filled)
    weights = [_weight(x, peak) for x in filled]
    total = fsum(weights)
    scores, pending = [], []
    for i, weight in enumerate(weights):
        probability = weight / total
        # Only shifts down to about -104 can affect a float32 output.
        # Bracket the binary64 error of subtraction, exp and normalization.
        lower = pack("!f", probability * (1 - 2**-45))
        upper = pack("!f", probability * (1 + 2**-45))
        low, = unpack("!f", lower)
        scores.append(low)
        if lower != upper:
            pending.append((i, low, unpack("!f", upper)[0]))
    if pending:
        _resolve(filled, peak, scores, pending)
    return scores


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
    vectors = zip(*rows) if dim == dims[0] else rows
    scores = [_scale(vector) for vector in vectors]
    data = [list(row) for row in zip(*scores)] if dim == dims[0] else scores
    return {"form": _derived(inputs["form"], data), "summary": dict(summary, dim=dim)}

"""Fill missing matrix cells by global minimum or per-label mean or median."""

from fractions import Fraction
from sys import float_info


PARAMETERS = {
    "method": {"type": "string", "required": True},
    "dim": {"type": "string", "required": True},
    "min_scale": {"type": "number", "required": False},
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
    reserved = {"ploidy", "alphabet", "representation", "missing_code", "encoders"}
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
    info.update(missing_code=None, representation="impute")
    return dict(form, info=info, data=data)


def _fill_number(value):
    if not -float_info.max <= value <= float_info.max:
        raise ValueError("Fill value exceeds the finite range")
    result = float(value)
    if value and not result:
        raise ValueError("Fill value is below the finite nonzero range")
    if value.denominator == 1 and result != value.numerator:
        return value.numerator
    return result


def _statistic(method, values):
    if method == "median":
        ordered = sorted(values)
        mid = len(ordered) // 2
        if len(ordered) % 2:
            return ordered[mid]
        values = ordered[mid - 1:mid + 1]
    # Sum the original binary values before rounding, including mixed int/float pairs.
    return _fill_number(sum(map(Fraction, values)) / len(values))


def run(inputs, params):
    form = inputs["form"]
    dims, rows = _matrix(form)
    dim, method = params.get("dim"), params.get("method")
    if dim not in dims:
        raise ValueError("Choose the dimension whose labels need separate fill values")
    if method not in ("min", "mean", "median"):
        raise ValueError("Choose min, mean or median")
    scale = params.get("min_scale", 1.0)
    if not _number(scale) or scale <= 0:
        raise ValueError("min_scale must be finite and positive")
    total = len(rows) * len(rows[0])
    observed = [x for row in rows for x in row if x is not None]
    if not observed:
        raise ValueError("Cannot impute a matrix without observations")
    missing = total - len(observed)
    summary = dict(method=method, dim=dim, min_scale=scale if method == "min" else None,
                   n_total=total, n_missing_before=missing, n_imputed=missing,
                   fill_value=None, per_feature_fill=None, all_missing_features=[])
    # Keep observed cells at their original precision, including integer values.
    data = [row[:] for row in rows]
    if missing and method == "min":
        minimum = min(observed)
        fill = minimum if scale == 1 else _fill_number(Fraction(minimum) * Fraction(scale))
        summary["fill_value"] = fill
        for row in data:
            for j, value in enumerate(row):
                if value is None:
                    row[j] = fill
    elif missing:
        by_row = dim == dims[0]
        labels = form["labels"][dim]
        names = sorted(labels, key=labels.get)
        vectors = rows if by_row else zip(*rows)
        fills = {}
        fallback = None
        for i, vector in enumerate(vectors):
            present = [value for value in vector if value is not None]
            if present:
                fill = _statistic(method, present)
            else:
                if fallback is None:
                    fallback = _statistic(method, observed)
                fill = fallback
                summary["all_missing_features"].append(names[i])
            fills[names[i]] = fill
            for j, value in enumerate(vector):
                if value is None:
                    r, c = (i, j) if by_row else (j, i)
                    data[r][c] = fill
        summary["per_feature_fill"] = fills
    return {"form": _derived(form, data), "summary": summary}

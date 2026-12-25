"""Subset an axis by its inclusive missing-rate threshold."""

from sys import float_info


PARAMETERS = {
    "dim": {"type": "string", "required": True},
    "threshold": {"type": "number", "required": False},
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


def run(inputs, params):
    form = inputs["form"]
    dims, rows = _matrix(form)
    dim = params.get("dim")
    threshold = params.get("threshold", 0.1)
    if dim not in dims:
        raise ValueError("Expected a dimension to filter")
    if not _number(threshold) or not 0 <= threshold <= 1:
        raise ValueError("threshold must be between 0 and 1")
    info = dict(form.get("info", {}))
    if "missing_code" not in info:
        raise ValueError("Expected info.missing_code")
    vectors = rows if dim == dims[0] else zip(*rows)
    rates = [vector.count(None) / len(vector) for vector in vectors]
    names = sorted(form["labels"][dim], key=form["labels"][dim].get)
    keep = [i for i, rate in enumerate(rates) if rate <= threshold]
    if not keep:
        raise ValueError(f"Threshold removed every position along {dim}")
    kept = [names[i] for i in keep]
    labels = dict(form["labels"])
    labels[dim] = {name: i for i, name in enumerate(kept)}
    fields = form.get("axis_info", {}).get(dim, [])
    for field in fields:
        info[field] = [info[field][i] for i in keep]
    encoders = info.pop("encoders", {})
    if not isinstance(encoders, dict) or not all(isinstance(v, dict) for v in encoders.values()):
        raise ValueError("Invalid encoders")
    if dim in encoders:
        retained = {k: v for k, v in encoders[dim].items() if k in labels[dim] or k in fields}
        encoders = dict(encoders)
        if retained:
            encoders[dim] = retained
        else:
            del encoders[dim]
    if encoders:
        info["encoders"] = encoders
    if dim == dims[0]:
        data = [rows[i][:] for i in keep]
    else:
        data = [[row[i] for i in keep] for row in rows]
    summary = {"dim": dim, "threshold": float(threshold), "n_before": len(names), "n_after": len(kept),
               "n_removed": len(names) - len(kept), "missing_rate_by_label": dict(zip(names, rates)),
               "kept_labels": kept}
    return {"form": dict(form, labels=labels, data=data, info=info), "summary": summary}

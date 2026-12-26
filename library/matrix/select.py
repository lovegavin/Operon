"""Select labeled numeric rows and columns per docs/protocol/form-info.md."""

import json
from sys import float_info


def _matrix(form, sample_key):
    if not isinstance(form, dict) or form.get("dims") != ["sample", "feature"]:
        raise ValueError("Expected a sample by feature matrix")
    data, labels = form.get("data"), form.get("labels")
    info, axes = form.get("info"), form.get("axis_info")
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()):
        raise ValueError("Invalid matrix metadata or missing marker")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)
            or any(v is not None and (type(v) not in (int, float) or not -float_info.max <= v <= float_info.max)
                   for row in data for v in row)):
        raise ValueError("Expected rectangular numeric data with finite values or null")
    reserved = {"missing_code", "encoders", "representation", "transform", "ploidy", "alphabet",
                "method", "normal_score", "lower", "upper"}
    seen = set()
    for dim, size in (("sample", len(data)), ("feature", len(data[0]))):
        mapping, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(mapping, dict) or len(mapping) != size or not isinstance(fields, list)
                or any(not isinstance(k, str) or not k.strip() or type(i) is not int for k, i in mapping.items())
                or set(mapping.values()) != set(range(size))):
            raise ValueError(f"Invalid {dim} labels or annotations")
        for name in fields:
            if (not isinstance(name, str) or name in seen or name in reserved or not isinstance(info.get(name), list)
                    or len(info[name]) != size or any(isinstance(v, (dict, list)) for v in info[name])):
                raise ValueError(f"Invalid {dim} annotation")
            seen.add(name)
    encoders = info.get("encoders", {})
    if (not isinstance(encoders, dict) or not encoders.keys() <= labels.keys()
            or any(not isinstance(mapping, dict) or not mapping.keys() <= labels[dim].keys() | set(axes.get(dim, []))
                   for dim, mapping in encoders.items())):
        raise ValueError("Invalid encoder targets")
    if not isinstance(sample_key, str) or not sample_key.strip() or sample_key not in axes.get("sample", []):
        raise ValueError("Bind the selected ID column to the sample axis")
    ids = info[sample_key]
    if not all(isinstance(key, str) and key.strip() for key in ids) or len(set(ids)) != len(ids):
        raise ValueError("Expected unique nonempty text sample IDs")
    return ids, sorted(labels["feature"], key=labels["feature"].get)


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "samples": {"type": "string", "required": False},
    "features": {"type": "string", "required": False},
}


def _positions(params, key, ids):
    if key not in params:
        return list(range(len(ids)))
    try:
        names = json.loads(params[key])
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError(f"Use a JSON list of text IDs for {key}") from exc
    if (not isinstance(names, list) or not names or not all(isinstance(v, str) and v.strip() for v in names)
            or len(set(names)) != len(names)):
        raise ValueError(f"Expected distinct, nonempty text IDs for {key}")
    positions = {name: i for i, name in enumerate(ids)}
    if not positions.keys() >= set(names):
        raise ValueError(f"Unknown IDs in {key}")
    return [positions[name] for name in names]


def run(inputs, params):
    form = inputs["form"]
    samples, features = _matrix(form, params.get("sample_key"))
    rows = _positions(params, "samples", samples)
    columns = _positions(params, "features", features)
    labels, info, axes = {}, dict(form["info"]), form["axis_info"]
    for dim, indices in (("sample", rows), ("feature", columns)):
        ordered = sorted(form["labels"][dim], key=form["labels"][dim].get)
        labels[dim] = {ordered[index]: i for i, index in enumerate(indices)}
        for name in axes.get(dim, []):
            info[name] = [info[name][index] for index in indices]
    kept = {}
    for dim, mapping in info.pop("encoders", {}).items():
        subset = {k: v for k, v in mapping.items() if k in labels[dim] or k in axes.get(dim, [])}
        if subset:
            kept[dim] = subset
    if kept:
        info["encoders"] = kept
    data = [[form["data"][i][j] for j in columns] for i in rows]
    summary = dict(input_shape=[len(samples), len(features)], output_shape=[len(rows), len(columns)])
    return {"form": dict(form, labels=labels, info=info, data=data), "summary": summary}

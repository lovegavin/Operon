"""Pair standardized scores using exact text IDs per docs/protocol/form-info.md."""

from fractions import Fraction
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


INPUTS = {"left": "form", "right": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "left_state": {"type": "string", "required": True},
    "right_state": {"type": "string", "required": True},
}


def _check_state(form, expected, side):
    info = form["info"]
    if expected not in ("scaled", "zscore"):
        raise ValueError(f"Select scaled or zscore for {side}_state")
    if expected == "scaled":
        valid = info.get("representation") == "scaled" and "transform" not in info
    else:
        valid = info.get("transform") == "zscore" and "representation" not in info
    if not valid or info.keys() & {"method", "normal_score", "lower", "upper"}:
        raise ValueError(f"Missing or conflicting {side} score state, expected {expected}")


def _subtract(a, b):
    if a is None or b is None:
        return None
    if type(a) is type(b):
        result = a - b
    else:
        try:
            result = float(Fraction(a) - Fraction(b))
        except OverflowError as exc:
            raise ValueError("Score difference outside the finite range") from exc
    if not -float_info.max <= result <= float_info.max:
        raise ValueError("Score difference outside the finite range")
    return result


def run(inputs, params):
    left, right = inputs["left"], inputs["right"]
    key = params.get("sample_key")
    samples, features = _matrix(left, key)
    other_samples, other_features = _matrix(right, key)
    _check_state(left, params.get("left_state"), "left")
    _check_state(right, params.get("right_state"), "right")
    if set(samples) != set(other_samples):
        raise ValueError("Sample ID sets differ between the two branches")
    if set(features) != set(other_features):
        raise ValueError("Feature sets differ between the two branches")
    positions = {s: i for i, s in enumerate(other_samples)}
    columns = [right["labels"]["feature"][name] for name in features]
    data = []
    for name, row in zip(samples, left["data"]):
        other = right["data"][positions[name]]
        data.append([_subtract(a, other[j]) for a, j in zip(row, columns)])
    axes = left["axis_info"]
    info = {field: left["info"][field] for fields in axes.values() for field in fields}
    info.update(missing_code=None, transform="score_difference")
    encoders = {}
    for dim, mapping in left["info"].get("encoders", {}).items():
        retained = {name: v for name, v in mapping.items() if name in axes.get(dim, [])}
        if retained:
            encoders[dim] = retained
    if encoders:
        info["encoders"] = encoders
    summary = dict(samples=len(samples), features=len(features), samples_reordered=samples != other_samples,
                   features_reordered=features != other_features, missing=sum(row.count(None) for row in data))
    return {"form": dict(left, data=data, info=info), "summary": summary}

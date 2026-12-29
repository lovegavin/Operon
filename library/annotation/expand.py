"""Expand one text annotation under docs/protocol/{operator,form-info}.md."""

import json
from sys import float_info


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "axis": {"type": "string", "required": True},
    "field": {"type": "string", "required": True},
    "separator": {"type": "string", "required": True},
    "empty": {"type": "string", "required": True},
}
_PARAMS = {"method", "normal_score", "lower", "upper"}
_PROPERTIES = _PARAMS | {"missing_code", "encoders", "representation", "transform", "ploidy", "alphabet"}
_SAMPLE_KEYS = {"spot", "row", "col", "x", "y", "total"}
_LIMIT = 200000


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) in (int, float) and -float_info.max <= value <= float_info.max


def _properties(info, data):
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require missing_code=null")
    if any(not _text(info[k]) for k in ("representation", "transform", "alphabet") if k in info):
        raise ValueError("Invalid text property")
    if "ploidy" in info and (type(info["ploidy"]) is not int or info["ploidy"] <= 0):
        raise ValueError("Invalid ploidy")
    if info.get("representation") == "counts" and ("transform" in info or any(
            v is not None and (v < 0 or int(v) != v) for row in data for v in row)):
        raise ValueError("Invalid source counts")
    transform = info.get("transform")
    required = {"rank": {"method", "normal_score"}, "winsorize": {"lower", "upper"}}
    if info.keys() & _PARAMS != required.get(transform, set()):
        raise ValueError("Inconsistent transform parameters")
    if transform == "rank" and (type(info["normal_score"]) is not bool
                                or info["method"] not in ("average", "min", "max", "dense", "ordinal")):
        raise ValueError("Invalid rank parameters")
    if transform == "winsorize":
        low, high = info["lower"], info["upper"]
        if not _number(low) or not _number(high) or not 0 <= low < high <= 100:
            raise ValueError("Invalid percentiles")


def _check(form, axis, field):
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "axis_info", "info"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Expected sample and feature axes")
    data, labels, axes, info = (form[k] for k in ("data", "labels", "axis_info", "info"))
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)):
        raise ValueError("Expected a nonempty rectangular matrix")
    if any(v is not None and not _number(v) for row in data for v in row):
        raise ValueError("Expected finite numbers or null")
    _properties(info, data)
    codes = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(codes, dict) or not codes.keys() <= labels.keys()):
        raise ValueError("Invalid axis mappings")
    bound = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
        index, fields, mapping = labels[dim], axes.get(dim, []), codes.get(dim, {})
        if (not isinstance(index, dict) or len(index) != size or not isinstance(fields, list)
                or any(not _text(k) or type(v) is not int for k, v in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid label positions")
        for key in fields:
            if (not _text(key) or key in bound or key in _PROPERTIES or not isinstance(info.get(key), list)
                    or len(info[key]) != size or any(
                        v is not None and not isinstance(v, str) and not _number(v) for v in info[key])):
                raise ValueError("Invalid axis annotation")
            bound.add(key)
        if not isinstance(mapping, dict) or mapping.keys() & index.keys() & set(fields):
            raise ValueError("Ambiguous encoder targets")
        if dim != axis and len(fields) * size > _LIMIT:
            raise ValueError("Annotation size limit exceeded")
    if field not in axes.get(axis, []):
        raise ValueError("Bind the selected field to the selected axis")
    if axis == "sample" and field in _SAMPLE_KEYS:
        raise ValueError("Choose an ordinary sample annotation")
    if field in codes.get(axis, {}) or any(v is not None and not isinstance(v, str) for v in info[field]):
        raise ValueError("Select an unencoded text annotation")
    if "spot" in axes.get("sample", []):
        ids = info["spot"]
        if not all(map(_text, ids)) or len(set(ids)) != len(ids):
            raise ValueError("Expected unique nonempty spot identifiers")


def _parts(value, separator):
    # Stream even an all-separator cell. Never allocate all pieces before checking the limit.
    if value is None:
        yield None
        return
    start = 0
    while (end := value.find(separator, start)) >= 0:
        yield value[start:end]
        start = end + len(separator)
    yield value[start:]


def _positions(form, axis, field, separator, empty):
    labels, axes, info = form["labels"], form["axis_info"], form["info"]
    other = "feature" if axis == "sample" else "sample"
    limit = _LIMIT // max(len(labels[other]), len(axes[axis]))
    original = sorted(labels[axis], key=labels[axis].get)
    reserved = set(original).union(*axes.values())
    names, sources, parts, tokens = [], [], [], []
    codes = info.get("encoders", {}).get(axis, {})
    budget = 8000000
    for i, name in enumerate(original):
        copies = 0
        suffix = 1
        for j, token in enumerate(_parts(info[field][i], separator)):
            if empty == "drop" and token in (None, ""):
                continue
            if len(names) >= limit:
                raise ValueError("Expansion size limit exceeded")
            label = name
            if copies:
                if axis == "sample" and "spot" in axes[axis]:
                    raise ValueError("Cannot duplicate a spatial observation")
                if copies == 1:
                    repeated = [name, codes.get(name), *(info[k][i] for k in axes[axis] if k != field)]
                    cost = len(json.dumps(repeated, ensure_ascii=True))
                budget -= cost
                if budget < 0:
                    raise ValueError("Repeated metadata size limit exceeded")
                while label in reserved:
                    suffix += 1
                    label = f"{name}#{suffix}"
                reserved.add(label)
            copies += 1
            names.append(label)
            sources.append(i)
            parts.append(j)
            tokens.append(token)
    if not names:
        raise ValueError("No items remain after dropping empty values")
    return original, names, sources, parts, tokens


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or params.keys() != PARAMETERS.keys() or not _text(params["field"])
            or not isinstance(params["separator"], str) or not params["separator"]):
        raise ValueError("Supply one Form, a field and a nonempty literal separator")
    form = inputs["form"]
    axis, field, empty = params["axis"], params["field"], params["empty"]
    if axis not in ("sample", "feature") or empty not in ("keep", "drop"):
        raise ValueError("Choose sample or feature and keep or drop")
    _check(form, axis, field)
    original, names, ids, parts, tokens = _positions(form, axis, field, params["separator"], empty)
    labels = dict(form["labels"])
    labels[axis] = {name: i for i, name in enumerate(names)}
    axes, info = form["axis_info"], dict(form["info"])
    for key in axes[axis]:
        info[key] = tokens if key == field else [info[key][i] for i in ids]
    encoders = {}
    for dim, mapping in info.pop("encoders", {}).items():
        keep = set(axes.get(dim, []))
        if dim != axis:
            keep.update(labels[dim])
        retained = {k: v for k, v in mapping.items() if k in keep}
        if dim == axis:
            for label, i in zip(names, ids, strict=True):
                if original[i] in mapping:
                    retained[label] = mapping[original[i]]
        if retained:
            encoders[dim] = retained
    if encoders:
        info["encoders"] = encoders
    data = form["data"]
    if form["dims"][0] == axis:
        values = [list(data[i]) for i in ids]
    else:
        values = [[row[i] for i in ids] for row in data]
    summary = dict(axis=axis, input_size=len(original), output_size=len(names),
                   source_index=ids, item_index=parts)
    return dict(form=dict(form, data=values, labels=labels, info=info), summary=summary)

"""Test-family input and axis handling under docs/protocol/{operator,form-info}.md."""

from math import isfinite


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
_CONFLICTS = {"transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _table(inputs, params, confirmation):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or not params.keys() <= PARAMETERS.keys()
            or any(item["required"] and name not in params for name, item in PARAMETERS.items())
            or any(PARAMETERS[name]["type"] == "string" and not _text(v) for name, v in params.items())):
        raise ValueError("Supply the declared inputs and parameters")
    if params[confirmation] is not True:
        raise ValueError("Require explicit confirmation of the test design")
    f = inputs["form"]
    if (not isinstance(f, dict) or f.keys() != {"dims", "data", "labels", "axis_info", "info"}
            or f["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Expected sample and feature axes")
    data, info, axes, labels = (f[k] for k in ("data", "info", "axis_info", "labels"))
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require missing_code=null")
    if info.keys() & _CONFLICTS:
        raise ValueError("Conflicting value properties for unadjusted p-values")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)):
        raise ValueError("Expected a nonempty rectangular matrix")
    if any(x is not None and not (type(x) is int and abs(x) < 2**53 or type(x) is float and isfinite(x))
           for row in data for x in row):
        raise ValueError("Expected finite numbers, integer magnitudes below 2^53 or null")
    encoders = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(encoders, dict) or not encoders.keys() <= labels.keys()):
        raise ValueError("Invalid axis mappings")
    bound = set()
    for dim, size in zip(f["dims"], (len(data), len(data[0])), strict=True):
        names, index = axes.get(dim, []), labels[dim]
        if (not isinstance(index, dict) or len(index) != size or not isinstance(names, list)
                or any(not _text(k) or type(v) is not int for k, v in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid label positions")
        for field in names:
            if (not _text(field) or field in bound or field in ("missing_code", "encoders", "representation")
                    or not isinstance(info.get(field), list) or len(info[field]) != size
                    or any(v is not None and type(v) not in (int, float, str) for v in info[field])):
                raise ValueError("Invalid axis annotation")
            bound.add(field)
        codes = encoders.get(dim, {})
        if not isinstance(codes, dict) or not codes.keys() <= set(names) or codes.keys() & index.keys():
            raise ValueError("Expected unencoded measurements and unambiguous annotation encoders")
    key = params["sample_key"]
    if key not in axes.get("sample", []) or key in encoders.get("sample", {}):
        raise ValueError("Bind an unencoded test ID annotation to the sample axis")
    if not all(map(_text, info[key])) or len(set(info[key])) != len(info[key]):
        raise ValueError("Require distinct nonempty text test IDs")
    rows = data if f["dims"][0] == "sample" else list(zip(*data, strict=True))
    return f, rows, labels["feature"]


def _result(f, names, data, representation, *, append):
    axes, info = f["axis_info"], f["info"]
    cols = dict(f["labels"]["feature"]) if append else {}
    if set(names) & cols.keys() or (cols.keys() | set(names)) & set(axes.get("sample", [])):
        raise ValueError("Output column conflicts with a feature or sample annotation")
    if append and set(names) & info.get("encoders", {}).get("feature", {}).keys():
        raise ValueError("New column conflicts with a retained feature annotation encoder")
    cols.update({name: len(cols) + j for j, name in enumerate(names)})
    labels = {"sample": f["labels"]["sample"], "feature": cols}
    keep = {dim: fields for dim, fields in axes.items() if dim == "sample" or append}
    updated = {k: info[k] for k in keep.get("sample", [])}
    for k in keep.get("feature", []):
        updated[k] = info[k] + [None]*len(names)
    codes = {d: v for d, v in info.get("encoders", {}).items() if d in keep and v}
    if codes:
        updated["encoders"] = codes
    updated.update(missing_code=None, representation=representation)
    return dict(data=data, dims=["sample", "feature"], axis_info=keep, labels=labels, info=updated)

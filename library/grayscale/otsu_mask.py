"""One grayscale plane in a numeric Form under docs/protocol/operator.md and form-info.md."""

from collections import Counter
from math import isfinite


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {"foreground": {"type": "string", "required": True}}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _mask_info(form):
    if (not isinstance(form, dict) or form.keys() != {"data", "dims", "labels", "axis_info", "info"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Expected one grayscale plane with sample and feature axes")
    data, labels, axes, info = (form[k] for k in ("data", "labels", "axis_info", "info"))
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)):
        raise ValueError("Expected a nonempty rectangular image")
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require missing_code=null")
    if info.keys() & _CONFLICTS:
        raise ValueError("Conflicting value properties for grayscale intensities")
    encoders = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(encoders, dict) or not encoders.keys() <= labels.keys()):
        raise ValueError("Invalid image axes or encoder dimensions")
    result = {"missing_code": None, "transform": "grayscale.otsu_mask"}
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
        index, names = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(names, list)
                or any(not _text(k) or type(v) is not int for k, v in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid image labels or positions")
        for name in names:
            if (not _text(name) or name in result or name == "encoders" or not isinstance(info.get(name), list)
                    or len(info[name]) != size or any(isinstance(v, (dict, list)) for v in info[name])):
                raise ValueError("Invalid image axis annotation")
            result[name] = info[name]
        mapping = encoders.get(dim, {})
        if not isinstance(mapping, dict) or not mapping.keys() <= set(names) or mapping.keys() & index.keys():
            raise ValueError("Only unambiguous annotation encoders are supported")
    if "encoders" in info:
        result["encoders"] = encoders
    return result


def _cutoff(counts):
    # All finite binary floats have power-of-two denominators. Compare the between-class
    # scores exactly on a common integer scale, without squaring floats or using an epsilon.
    levels = sorted(counts)
    if len(levels) == 1:
        return levels[0]
    scale = max(v.as_integer_ratio()[1] for v in levels)
    n = sum(counts.values())
    sums = []
    for value in levels:
        numerator, denominator = value.as_integer_ratio()
        sums.append(numerator * (scale // denominator) * counts[value])
    total = sum(sums)
    lower_n = lower_sum = 0
    best, weight, threshold = -1, 1, levels[0]
    for value, subtotal in zip(levels, sums, strict=True):
        lower_n += counts[value]
        if lower_n == n:
            break
        lower_sum += subtotal
        score = (n * lower_sum - lower_n * total) ** 2
        size = lower_n * (n - lower_n)
        if score * weight > best * size:
            best, weight, threshold = score, size, value
    return threshold


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys()
            or not isinstance(params, dict) or params.keys() != PARAMETERS.keys()
            or params["foreground"] not in ("bright", "dark")):
        raise ValueError("Supply one Form and choose bright or dark foreground")
    image = inputs["form"]
    info = _mask_info(image)
    counts = Counter()
    for row in image["data"]:
        for v in row:
            if v is None:
                raise ValueError("Missing grayscale pixel. Supply a complete image")
            if not ((type(v) is int and abs(v) < 2**53) or (type(v) is float and isfinite(v))):
                raise ValueError("Expected finite pixels and integers of magnitude below 2**53")
            counts[float(v) if v else 0.0] += 1
    cutoff = _cutoff(counts)
    bright = params["foreground"] == "bright"
    varying = len(counts) > 1
    mask = [[int(varying and ((v > cutoff) == bright)) for v in row] for row in image["data"]]
    n = sum(counts.values())
    selected = sum(map(sum, mask))
    summary = dict(foreground=params["foreground"], threshold=cutoff, pixels=n, foreground_pixels=selected,
                   foreground_fraction=selected / n, constant=not varying)
    return {"form": dict(image, data=mask, info=info), "summary": summary}

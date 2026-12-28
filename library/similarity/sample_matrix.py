"""Sample similarities for numeric matrices under docs/protocol/operator.md and form-info.md."""

from itertools import combinations_with_replacement
from math import isfinite, isqrt


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "metric": {"type": "string", "required": True},
    "id_column": {"type": "string", "required": False},
    "min_valid": {"type": "integer", "required": False},
}
_VALUE_KEYS = {"transform", "representation", "method", "normal_score", "upper", "lower", "ploidy", "alphabet"}


def _text(v):
    return isinstance(v, str) and bool(v.strip())


def _matrix(form, column):
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "axis_info", "info"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Require sample and feature axes")
    data, labels, axes, info = (form[k] for k in ("data", "labels", "axis_info", "info"))
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)):
        raise ValueError("Expected a nonempty rectangular matrix")
    if any(v is not None and not (type(v) is int and abs(v) < 2**53 or type(v) is float and isfinite(v))
           for row in data for v in row):
        raise ValueError("Expected finite measurements, integer magnitudes below 2^53 or null")
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require missing_code=null")
    encoders = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(encoders, dict) or not encoders.keys() <= labels.keys()):
        raise ValueError("Expected labels and annotation mappings on the declared axes")
    bound = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
        index, names = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(names, list)
                or any(not _text(k) or type(v) is not int for k, v in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid labels or positions")
        for key in names:
            if (not _text(key) or key in bound or key in _VALUE_KEYS or key in ("encoders", "missing_code")
                    or not isinstance(info.get(key), list) or len(info[key]) != size
                    or any(v is not None and type(v) not in (float, int, str) for v in info[key])):
                raise ValueError("Invalid axis annotation")
            bound.add(key)
        mapping = encoders.get(dim, {})
        if (not isinstance(mapping, dict) or not mapping.keys() <= set(names)
                or mapping.keys() & index.keys()):
            raise ValueError("Only unambiguous annotation encoders are supported")
    rows = data if form["dims"][0] == "sample" else list(zip(*data, strict=True))
    if len(rows) < 2:
        raise ValueError("Need at least two samples")
    names = axes.get("sample", [])
    if column is None:
        ids = sorted(labels["sample"], key=labels["sample"].get)
    else:
        if column not in names or column in encoders.get("sample", {}):
            raise ValueError("Select an unencoded sample annotation for the ID column")
        ids = info[column]
        if not all(_text(k) for k in ids) or len(set(ids)) != len(ids):
            raise ValueError("Expected distinct nonempty text sample IDs")
    if set(ids) & set(names):
        raise ValueError("Sample IDs would collide with annotation headers")
    kept = {key: info[key] for key in names}
    if encoders.get("sample"):
        kept["encoders"] = {"sample": encoders["sample"]}
    index = {label: i for i, label in enumerate(ids)}
    return rows, dict(dims=["sample", "feature"], labels={"sample": index, "feature": index.copy()},
                      axis_info={"sample": list(names)} if names else {}, info=kept)


def _vector(values, metric):
    if metric == "spearman":
        # Twice the midrank keeps tied ranks integral.
        order = sorted(range(len(values)), key=values.__getitem__)
        ranks = [0] * len(values)
        start = 0
        while start < len(order):
            end = start + 1
            while end < len(order) and values[order[end]] == values[order[start]]:
                end += 1
            for j in order[start:end]:
                ranks[j] = start + end + 1
            start = end
        scaled = ranks
    else:
        # Lift binary64 observations to a common power-of-two denominator before centering.
        ratios = [v.as_integer_ratio() for v in values]
        scale = max(d for _, d in ratios)
        scaled = [a * (scale // d) for a, d in ratios]
    if metric != "cosine":
        total = sum(scaled)
        scaled = [v * len(scaled) - total for v in scaled]
    return scaled, sum(v*v for v in scaled)


def _similarity(left, right):
    x, xx = left
    y, yy = right
    if not xx or not yy:
        return None
    dot = sum(a*b for a, b in zip(x, y, strict=True))
    # Keep 64 fractional bits for the root, even for very small nonzero integer norms.
    # Integer arithmetic avoids overflow in the squares and loss of subnormal inputs.
    return (dot << 64) / isqrt((xx * yy) << 128)


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys()
            or not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys()
            or params.get("metric") not in ("pearson", "spearman", "cosine")):
        raise ValueError("Supply one Form and select pearson, spearman or cosine")
    metric, minimum = params["metric"], params.get("min_valid", 3)
    if "id_column" in params and not _text(params["id_column"]):
        raise ValueError("Expected a nonempty ID column name")
    rows, result = _matrix(inputs["form"], params.get("id_column"))
    size, features = len(rows), len(rows[0])
    if type(minimum) is not int or not 2 <= minimum <= features:
        raise ValueError("min_valid must be between 2 and the number of features")
    ready = [_vector(row, metric) if None not in row else None for row in rows]
    output = [[None] * size for _ in rows]
    valid_pairs = 0
    for i, j in combinations_with_replacement(range(size), 2):
        left, right = ready[i], ready[j]
        if left is None or right is None:
            pairs = [(x, y) for x, y in zip(rows[i], rows[j], strict=True) if x is not None and y is not None]
            if len(pairs) < minimum:
                continue
            left, right = (_vector(values, metric) for values in zip(*pairs, strict=True))
        value = _similarity(left, right)
        output[i][j] = output[j][i] = value
        if i != j and value is not None:
            valid_pairs += 1
    result["data"] = output
    result["info"].update(missing_code=None, representation="similarity." + metric)
    summary = dict(metric=metric, min_valid=minimum, samples=size, features=features,
                   valid_pairs=valid_pairs, undefined_pairs=size*(size-1)//2 - valid_pairs)
    return {"form": result, "summary": summary}

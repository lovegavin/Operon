"""Feature-wise tests and output bindings per docs/protocol/{operator,form-info}.md."""

from math import fsum, isfinite, sqrt
from statistics import median


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}


def _number(x):
    return ((type(x) is int and abs(x) <= 2**53 - 1)
            or (type(x) is float and isfinite(x)))


def _inputs(form, params):
    if (not isinstance(form, dict) or form.get("dims") != ["sample", "feature"]
            or not isinstance(form.get("data"), list) or not form["data"]
            or not isinstance(form["data"][0], list) or not form["data"][0]):
        raise ValueError("Expected nonempty sample rows and measurement columns")
    info, axes, labels = form.get("info"), form.get("axis_info"), form.get("labels")
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(axes, dict) or not isinstance(labels, dict)
            or labels.keys() != {"sample", "feature"} or not axes.keys() <= labels.keys()):
        raise ValueError("Invalid missing marker or dimensions")
    if info.keys() & {"representation", "transform", "method", "normal_score",
                      "lower", "upper", "ploidy", "alphabet"}:
        raise ValueError("Select quantitative measurements without conflicting value properties")
    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict) or not encoders.keys() <= labels.keys():
        raise ValueError("Invalid encoder dimensions")
    data = form["data"]
    width = len(data[0])
    bound = set()
    for dim, length in (("sample", len(data)), ("feature", width)):
        names, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(names, dict) or len(names) != length or not isinstance(fields, list)
                or any(not isinstance(k, str) or not k.strip() or type(i) is not int for k, i in names.items())
                or set(names.values()) != set(range(length))):
            raise ValueError("Invalid label positions")
        for field in fields:
            if (not isinstance(field, str) or not field.strip() or field in bound
                    or not isinstance(info.get(field), list) or len(info[field]) != length
                    or any(isinstance(v, (list, dict)) for v in info[field])):
                raise ValueError("Invalid annotation or axis binding")
            bound.add(field)
        mapping = encoders.get(dim, {})
        if not isinstance(mapping, dict) or not mapping.keys() <= names.keys() | set(fields):
            raise ValueError("Unexpected encoder target")
    if labels["feature"].keys() & encoders.get("feature", {}).keys():
        raise ValueError("Encoded categories are not measurements")
    for row in data:
        if not isinstance(row, list) or len(row) != width or not all(_number(v) for v in row):
            raise ValueError("Require complete finite measurements, with integers in the exact range")
    keys = [params[k] for k in ("sample_key", "group_key", "pair_key") if k in PARAMETERS]
    if (not all(isinstance(k, str) and k in axes.get("sample", []) for k in keys)
            or len(set(keys)) != len(keys) or set(keys) & encoders.get("sample", {}).keys()
            or any(not isinstance(x, str) or not x.strip() for k in keys for x in info[k])):
        raise ValueError("Use distinct sample annotations with nonempty text IDs and group names")
    if len(set(info[keys[0]])) != len(data):
        raise ValueError("Duplicate observation ID")
    features = sorted(labels["feature"], key=labels["feature"].get)
    return data, features, [info[k] for k in keys]


def _groups(params, columns):
    ids, *rest = columns
    if not rest:
        return [], [list(range(len(ids)))]
    labels = rest[0]
    names = sorted(set(labels))
    if "first" in PARAMETERS:
        first = params["first"]
        if len(names) != 2 or first not in names:
            raise ValueError("Select the first group by name from exactly two groups")
        names.remove(first)
        names.insert(0, first)
    if not MIN_GROUPS <= len(names) <= 100:
        raise ValueError("Invalid number of groups")
    blocks = rest[1] if len(rest) == 2 else ids
    grouped = {k: {} for k in names}
    for i, (group, block) in enumerate(zip(labels, blocks, strict=True)):
        if block in grouped[group]:
            raise ValueError("Duplicate observation in block and group")
        grouped[group][block] = i
    if len(rest) == 2 and any(g.keys() != grouped[names[0]].keys() for g in grouped.values()):
        raise ValueError("Every block must contain one observation from each group")
    indices = [[grouped[k][b] for b in sorted(grouped[k])] for k in names]
    return names, indices


def _variance(values):
    centered = [v - values[0] for v in values]
    center = fsum(centered) / len(values)
    value = fsum((v - center)**2 for v in centered) / (len(values) - 1)
    if not isfinite(value) or value <= 0 or max(values) == min(values):
        raise ValueError("A positive finite sample variance is required")
    return value


def _tail(lower, upper, side):
    if side == "two-sided":
        return min(1.0, 2 * min(lower, upper))
    return lower if side == "less" else upper


def run(inputs, params):
    if params.keys() != PARAMETERS.keys() or params["design"] != DESIGN:
        raise ValueError("Supply all parameters and confirm design=" + DESIGN)
    if "alternative" in params and params["alternative"] not in ("two-sided", "less", "greater"):
        raise ValueError("Choose two-sided, less or greater")
    data, features, columns = _inputs(inputs["form"], params)
    names, indices = _groups(params, columns)
    if min(map(len, indices)) < 2:
        raise ValueError("Each group needs at least two observations")
    key = params["output_key"]
    reserved = {"missing_code", "encoders", "representation", "transform", "method", "normal_score",
                "lower", "upper", "ploidy", "alphabet", "spot", "row", "col", "x", "y", "total"}
    if (not isinstance(key, str) or not key or key.strip() != key
            or key in reserved or key == METHOD + "_p" or any(c in key for c in "\r\n\0")):
        raise ValueError("Choose a non-reserved output annotation for the original feature names")
    probabilities, statistics = [], []
    for feature, column in zip(features, zip(*data, strict=True), strict=True):
        samples = [[column[i] for i in group] for group in indices]
        try:
            value, p = calculate(samples, params)
            if not (isfinite(value) and 0 < p <= 1):
                raise ValueError("Statistic or tail probability outside the supported range")
        except (ArithmeticError, ValueError) as exc:
            raise ValueError(f"Cannot test {feature!r}: {exc}") from exc
        probabilities.append([float(p)])
        statistics.append(float(value))
    label = METHOD + "_p"
    out = dict(dims=["sample", "feature"], data=probabilities,
               labels={"sample": {str(i): i for i in range(len(features))}, "feature": {label: 0}},
               info={key: features, "missing_code": None, "representation": "pvalue"},
               axis_info={"sample": [key]})
    summary = dict(test=METHOD, parameters=params, groups=names, sizes=list(map(len, indices)),
                   features=features, statistic=STATISTIC, values=statistics, p_value_column=label)
    return dict(form=out, summary=summary)

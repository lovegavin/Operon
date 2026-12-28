"""Independent samples and labeled pairwise results under docs/protocol/{operator,form-info}.md."""

import csv
from itertools import combinations
from math import fsum, isfinite, sqrt


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "group_order": {"type": "string", "required": True},
    "confirm_independent": {"type": "boolean", "required": True},
    "alternative": {"type": "string", "required": True},
    "adjustment": {"type": "string", "required": True},
    "output_labels": {"type": "string", "required": True},
}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}
_RESERVED = _CONFLICTS | {"missing_code", "encoders", "spot", "row", "col", "x", "y", "total"}


def _text(s):
    return isinstance(s, str) and bool(s.strip()) and not any(c in s for c in "\r\n\0")


def _names(value):
    try:
        names = next(csv.reader([value], skipinitialspace=True, strict=True))
    except csv.Error as error:
        raise ValueError("Expected a CSV list of names") from error
    if not all(map(_text, names)) or len(set(names)) != len(names):
        raise ValueError("Use distinct nonempty names in each list")
    return names


def _table(form, params, order):
    if (not isinstance(form, dict) or form.keys() != {"data", "dims", "info", "labels", "axis_info"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Expected sample and feature axes")
    data, info, axes, labels = (form[k] for k in ("data", "info", "axis_info", "labels"))
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require missing_code=null")
    if info.keys() & _CONFLICTS:
        raise ValueError("Conflicting measurement properties")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)):
        raise ValueError("Expected a nonempty rectangular matrix")
    if any(not (type(x) is int and abs(x) < 2**53 or type(x) is float and isfinite(x))
           for row in data for x in row):
        raise ValueError("Require complete finite measurements and integer magnitudes below 2^53")
    codes = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(codes, dict) or not codes.keys() <= labels.keys()):
        raise ValueError("Invalid axis mappings")
    bound = set()
    for dim, size in zip(form["dims"], (len(data), len(data[0])), strict=True):
        fields, index = axes.get(dim, []), labels[dim]
        if (not isinstance(index, dict) or len(index) != size or not isinstance(fields, list)
                or any(not _text(k) or type(v) is not int for k, v in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid label positions")
        for key in fields:
            if (not _text(key) or key in bound or key in ("missing_code", "encoders")
                    or not isinstance(info.get(key), list) or len(info[key]) != size
                    or any(isinstance(v, (list, dict)) for v in info[key])):
                raise ValueError("Invalid axis annotation")
            bound.add(key)
        mapping = codes.get(dim, {})
        if not isinstance(mapping, dict) or not mapping.keys() <= set(fields) or mapping.keys() & index.keys():
            raise ValueError("Expected unencoded measurements and valid annotation encoders")
    sid, group = params["sample_key"], params["group_key"]
    keys = {sid, group}
    if (len(keys) != 2 or not keys <= set(axes.get("sample", [])) or keys & codes.get("sample", {}).keys()
            or not all(_text(v) for k in keys for v in info[k])):
        raise ValueError("Select two unencoded sample annotations with nonempty text IDs and group names")
    if len(set(info[sid])) != len(info[sid]):
        raise ValueError("Duplicate sample ID")
    if set(order) != set(info[group]) or not 2 <= len(order) <= 100:
        raise ValueError("List every observed group exactly once, with 2 to 100 groups")
    members = {g: [] for g in order}
    for i, g in enumerate(info[group]):
        members[g].append(i)
    indices = list(members.values())
    if min(map(len, indices)) < 2:
        raise ValueError("Each group needs at least two observations")
    columns = zip(*data, strict=True) if form["dims"][0] == "sample" else data
    return sorted(labels["feature"], key=labels["feature"].get), columns, indices


def _tail(lower, upper, side):
    if side == "two-sided":
        return min(1.0, 2 * min(lower, upper))
    return lower if side == "less" else upper


def _adjust(values, method):
    if method == "none":
        return values
    n = len(values)
    if method == "bonferroni":
        return [min(1.0, n*v) for v in values]
    adjusted = [0.0]*n
    lower = 0.0
    for j, i in enumerate(sorted(range(n), key=values.__getitem__)):
        lower = max(lower, values[i]*(n-j))
        adjusted[i] = min(lower, 1.0)
    return adjusted


def _contrasts(column, indices, sizes, pairs, side, method):
    ranks, ties = _ranks(column)
    # Twice each midrank is integral. Subtract before rounding, even for equal group means.
    blocks = [[int(2*ranks[i]) for i in group] for group in indices]
    totals = list(map(sum, blocks))
    df = len(column) - len(indices)
    variance = _variance(blocks, totals, sizes, ties, len(column), df)
    if not isfinite(variance) or variance <= 0:
        raise ValueError("No rank variation for the selected test")
    rows = []
    for a, b in pairs:
        na, nb = sizes[a], sizes[b]
        diff = (totals[a]*nb - totals[b]*na) / (2*na*nb)
        value = diff / sqrt(variance * ((na+nb)/(na*nb)))
        p = _probability(value, side, df)
        if not isfinite(value) or not 0 < p <= 1:
            raise ValueError("Statistic or probability outside the supported range")
        rows.append([na, nb, totals[a]/(2*na), totals[b]/(2*nb), diff, value, p])
    for row, adjusted in zip(rows, _adjust([r[-1] for r in rows], method), strict=True):
        row.append(adjusted)
    return rows


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or params.keys() != PARAMETERS.keys()
            or any(not _text(v) for k, v in params.items() if PARAMETERS[k]["type"] == "string")):
        raise ValueError("Supply all declared inputs and parameters")
    if params["confirm_independent"] is not True:
        raise ValueError("Confirm independent observations before comparison")
    side, method = params["alternative"], params["adjustment"]
    if side not in ("less", "greater", "two-sided") or method not in ("holm", "bonferroni", "none"):
        raise ValueError("Invalid alternative or adjustment")
    order, fields = map(_names, (params["group_order"], params["output_labels"]))
    names = ["n_a", "n_b", "mean_rank_a", "mean_rank_b", "rank_diff", STATISTIC, "p", "adjusted_p"]
    if len(fields) != 3 or any(k != k.strip() or k in _RESERVED or k in names for k in fields):
        raise ValueError("Choose three non-reserved output labels")
    features, columns, indices = _table(inputs["form"], params, order)
    sizes = list(map(len, indices))
    pairs = list(combinations(range(len(order)), 2))
    records = []
    info = {k: [] for k in fields}
    for name, column in zip(features, columns, strict=True):
        try:
            records.extend(_contrasts(column, indices, sizes, pairs, side, method))
        except (ArithmeticError, ValueError) as exc:
            raise ValueError(f"Cannot compare {name!r}: {exc}") from exc
        for a, b in pairs:
            info[fields[0]].append(name)
            info[fields[1]].append(order[a])
            info[fields[2]].append(order[b])
    info.update(missing_code=None, representation="posthoc." + METHOD)
    labels = dict(sample={str(i): i for i in range(len(records))}, feature={k: i for i, k in enumerate(names)})
    result = dict(dims=["sample", "feature"], labels=labels, data=records, info=info, axis_info={"sample": fields})
    summary = dict(test=METHOD, groups=order, sizes=sizes, features=features, alternative=side,
                   adjustment=method, pairs_per_feature=len(pairs), statistic=STATISTIC)
    if STATISTIC == "t":
        summary["df"] = sum(sizes) - len(sizes)
    return dict(form=result, summary=summary)

"""Nominal ratings on the matrix Forms in docs/protocol/form-info.md."""

from collections import Counter
from fractions import Fraction


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "subject_dim": {"type": "string", "required": False},
    "rater_dim": {"type": "string", "required": False},
}
_FORM_FIELDS = {"missing_code", "encoders", "representation", "transform", "ploidy",
                "alphabet", "method", "normal_score", "lower", "upper"}


def _name(value):
    return type(value) is str and bool(value.strip()) and "\x00" not in value


def _axis_labels(labels, dim, size):
    positions = labels.get(dim)
    if (not isinstance(positions, dict) or len(positions) != size
            or any(not _name(k) or type(i) is not int for k, i in positions.items())
            or set(positions.values()) != set(range(size))):
        raise ValueError("Expected distinct labels and a position for each axis member")
    return positions


def _metadata(form, sizes):
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(labels, dict) or labels.keys() != sizes.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(axes, dict) or not axes.keys() <= sizes.keys()):
        raise ValueError("Expected labeled axes and a null missing marker")
    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict) or not encoders.keys() <= sizes.keys():
        raise ValueError("Unexpected encoder axes")
    if info.keys() & {"transform", "method", "normal_score", "lower", "upper"}:
        raise ValueError("Use comparable category codes without a value transformation")
    if "representation" in info and not _name(info["representation"]):
        raise ValueError("Expected a nonempty representation")
    if info.get("representation", "").strip().casefold() in {
        "scaled", "impute", "log_transform", "rank", "winsorize", "robust_scale",
        "min_max_scale", "softmax", "zscore", "spatial.normalize", "spatial.smooth",
    }:
        raise ValueError("Use nominal category codes without a value transformation")
    bound = set()
    for dim, size in sizes.items():
        positions = _axis_labels(labels, dim, size)
        names = axes.get(dim, [])
        if not isinstance(names, list):
            raise ValueError("Expected axis annotation names")
        for name in names:
            if (not _name(name) or name in bound or name in _FORM_FIELDS
                    or not isinstance(info.get(name), list) or len(info[name]) != size
                    or any(isinstance(v, (dict, list)) for v in info[name])):
                raise ValueError("Missing, repeated or misaligned axis annotation")
            bound.add(name)
        targets = encoders.get(dim, {})
        if (not isinstance(targets, dict) or not targets.keys() <= set(names)
                or targets.keys() & positions.keys()):
            raise ValueError("Use a common category scale across raters, without value encoders")
        for mapping in targets.values():
            if (not isinstance(mapping, dict) or not mapping
                    or any(not _name(k) or type(v) is not int for k, v in mapping.items())
                    or len(set(mapping.values())) != len(mapping)):
                raise ValueError("Invalid annotation encoding")


def _ratings(inputs, params):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys():
        raise ValueError("Expected one input Form")
    if not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unexpected rating parameter")
    subject = params.get("subject_dim", "subject")
    rater = params.get("rater_dim", "rater")
    form = inputs["form"]
    if not isinstance(form, dict) or form.keys() != {"dims", "labels", "data", "axis_info", "info"}:
        raise ValueError("Expected a complete matrix Form")
    dims, rows = form["dims"], form["data"]
    if (not _name(subject) or not _name(rater) or subject == rater
            or dims not in ([subject, rater], [rater, subject])):
        raise ValueError("Select two distinct subject and rater axes")
    if (not isinstance(rows, list) or len(rows) < 2 or not isinstance(rows[0], list) or len(rows[0]) < 2
            or any(not isinstance(row, list) or len(row) != len(rows[0]) for row in rows)):
        raise ValueError("Expected a rectangle with at least two subjects and two raters")
    sizes = {dims[0]: len(rows), dims[1]: len(rows[0])}
    _metadata(form, sizes)
    matrix = rows if dims[0] == subject else zip(*rows, strict=True)
    return sizes[subject], sizes[rater], matrix


def _agreement(inputs, params, method):
    n, r, matrix = _ratings(inputs, params)
    observed = Fraction()
    frequencies = {}
    for row in matrix:
        counts = Counter()
        for value in row:
            if value is None:
                continue
            if type(value) not in (float, int) or not -1.7976931348623157e308 <= value <= 1.7976931348623157e308:
                raise ValueError("Expected finite numeric categories or null")
            counts[value] += 1
        m = counts.total()
        if m < 2:
            raise ValueError("Each subject needs at least two observed ratings")
        # Each subject contributes equally, even with different numbers of valid pairs.
        observed += Fraction(sum(c * (c - 1) for c in counts.values()), m * (m - 1))
        for label, count in counts.items():
            frequencies[label] = frequencies.get(label, 0) + Fraction(count, m)
    k = len(frequencies)
    if k < 2:
        raise ValueError("Expected at least two observed categories")
    pa = observed / n
    if method == "gwet_ac1":
        pe = sum(p * (n - p) for p in frequencies.values()) / (n * n * (k - 1))
        column = "ac1"
    else:
        pe = Fraction(1, k)
        column = "brennan_prediger"
    score = (pa - pe) / (1 - pe)
    names = (column, "pa", "pe", "n_subjects", "n_raters", "n_categories")
    values = [float(score), float(pa), float(pe), n, r, k]
    result = {
        "dims": ["metric", "statistic"],
        "labels": {"metric": {method: 0}, "statistic": {name: i for i, name in enumerate(names)}},
        "data": [values],
        "axis_info": {},
        "info": {"missing_code": None},
    }
    summary = dict(zip((method, *names[1:]), values, strict=True))
    summary["weights"] = "unweighted"
    return {"form": result, "summary": summary}

"""Compare a partition with independent labels under docs/protocol/operator.md."""

from functools import lru_cache


INPUTS = {"assignments": "form", "reference": "form"}
PARAMETERS = {}
OUTPUTS = {"summary": "json", "comparison": "form"}


def _name(text):
    return isinstance(text, str) and text and text == text.strip() and text.isprintable()


def _samples(form, feature):
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "info", "axis_info"}
            or form["dims"] != ["sample", "feature"]):
        raise ValueError("Expected a sample by feature Form")
    rows, labels, info, axes = form["data"], form["labels"], form["info"], form["axis_info"]
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 10_000
            or any(not isinstance(row, list) or len(row) != 1 for row in rows)):
        raise ValueError("Expected up to 10000 single-feature samples")
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or labels["feature"] != {feature: 0} or type(labels["feature"][feature]) is not int
            or not isinstance(labels["sample"], dict) or len(labels["sample"]) != len(rows)
            or any(not _name(name) or type(i) is not int for name, i in labels["sample"].items())
            or set(labels["sample"].values()) != set(range(len(rows)))):
        raise ValueError("Invalid sample or feature labels")
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(axes, dict) or not axes.keys() <= {"sample", "feature"}):
        raise ValueError("Invalid Form metadata")
    bound = set()
    for key, length in (("sample", len(rows)), ("feature", 1)):
        fields = axes.get(key, [])
        if not isinstance(fields, list):
            raise ValueError("Invalid Form axis fields")
        for name in fields:
            if (not _name(name) or name in bound or not isinstance(info.get(name), list)
                    or len(info[name]) != length or any(isinstance(v, (dict, list)) for v in info[name])):
                raise ValueError("Invalid Form annotation")
            bound.add(name)
    if "spot" not in axes.get("sample", []):
        raise ValueError("Expected spot on the sample axis")
    ids = info["spot"]
    if not all(map(_name, ids)) or len(set(ids)) != len(ids):
        raise ValueError("Expected distinct nonempty spot IDs")
    return [row[0] for row in rows], info


def _assignments(form):
    clusters, info = _samples(form, "cluster")
    if any(type(value) is not int or not 0 <= value < 10 for value in clusters):
        raise ValueError("Expected integer cluster IDs in 0..9")
    if set(clusters) != set(range(max(clusters) + 1)):
        raise ValueError("Expected consecutive cluster IDs starting at zero")
    if not {"x", "y"} <= set(form["axis_info"]["sample"]):
        raise ValueError("Expected x and y on the sample axis")
    if any(type(v) is not int or not 0 <= v <= 10_000_000 for axis in ("x", "y") for v in info[axis]):
        raise ValueError("Expected integer pixel coordinates in 0..10000000")
    if len(set(zip(info["x"], info["y"]))) != len(clusters):
        raise ValueError("Duplicate pixel position")
    return clusters, info


def _reference(form, expected):
    values, info = _samples(form, "label")
    if set(info["spot"]) != expected:
        raise ValueError("Reference IDs must match assignment IDs exactly")
    encoders = info.get("encoders")
    if not isinstance(encoders, dict) or not isinstance(encoders.get("feature"), dict):
        raise ValueError("Expected reference encoding in info.encoders.feature")
    codes = encoders["feature"].get("label")
    if (not isinstance(codes, dict) or not 1 <= len(codes) <= 10
            or any(not _name(name) or type(code) is not int for name, code in codes.items())
            or set(codes.values()) != set(range(len(codes)))):
        raise ValueError("Expected 1 to 10 distinct reference label codes")
    if (any(value is not None and (type(value) is not int or not 0 <= value < len(codes)) for value in values)
            or set(values) - {None} != set(codes.values())):
        raise ValueError("Reference values must match the label encoding")
    return dict(zip(info["spot"], values, strict=True)), codes


def _ari(counts, n):
    # Count unordered pairs; keep the chance correction integral until division.
    def pairs(size):
        return size * (size - 1) // 2

    total = pairs(n)
    both = sum(pairs(cell) for row in counts for cell in row)
    same_cluster = sum(pairs(sum(row)) for row in counts)
    same_label = sum(pairs(sum(column)) for column in zip(*counts))
    chance = same_cluster * same_label
    denominator = total * (same_cluster + same_label) - 2 * chance
    if not denominator:  # Both partitions are trivial, including a single labeled point.
        return 1.0
    return 2 * (total * both - chance) / denominator


def _colors(counts):
    # One-to-one display colors only; the score is computed on the original IDs.
    k, m = len(counts), len(counts[0])
    width = max(k, m)

    @lru_cache(None)
    def best(mask):
        row = mask.bit_count()
        if row == k:
            return 0, ()
        score, mapping = -1, ()
        for col in range(width):
            if mask & (1 << col):
                continue
            value, rest = best(mask | (1 << col))
            value += counts[row][col] if col < m else 0
            if value > score:
                score, mapping = value, (col if col < m else None, *rest)
        return score, mapping

    score, mapping = best(0)
    return score, list(mapping)


def run(inputs, params):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or params != {}:
        raise ValueError("Expected assignments and reference, without parameters")
    clusters, info = _assignments(inputs["assignments"])
    by_id, codes = _reference(inputs["reference"], set(info["spot"]))
    labels = sorted(codes, key=codes.get)
    counts = [[0] * len(labels) for _ in range(max(clusters) + 1)]
    rows = []
    evaluated = 0
    for spot, cluster in zip(info["spot"], clusters, strict=True):
        column = by_id[spot]
        if column is not None:
            counts[cluster][column] += 1
            evaluated += 1
        rows.append([cluster, column])
    matched, mapping = _colors(counts)
    summary = dict(total=len(rows), evaluated=evaluated, unlabeled=len(rows) - evaluated,
                   ari=_ari(counts, evaluated), labels=labels, contingency=counts, matched=matched,
                   mapping=mapping)
    comparison = {"dims": ["sample", "feature"], "data": rows,
                  "labels": {"sample": inputs["assignments"]["labels"]["sample"], "feature": {"cluster": 0, "label": 1}},
                  "info": {"spot": info["spot"], "x": info["x"], "y": info["y"], "missing_code": None,
                           "encoders": {"feature": {"label": codes}}},
                  "axis_info": {"sample": ["spot", "x", "y"]}}
    return {"summary": summary, "comparison": comparison}

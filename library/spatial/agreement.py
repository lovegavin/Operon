"""Compare a partition with independent labels under docs/protocol/operator.md."""

import csv
from functools import lru_cache
from io import StringIO


INPUTS = {"assignments": "form", "reference": "text"}
PARAMETERS = {}
OUTPUTS = {"summary": "json", "comparison": "json"}


def _name(text):
    return isinstance(text, str) and text and text == text.strip() and text.isprintable()


def _assignments(form):
    if (not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "info", "axis_info"}
            or form["dims"] != ["sample", "feature"]):
        raise ValueError("Expected a sample by feature Form")
    rows, labels, info, axes = form["data"], form["labels"], form["info"], form["axis_info"]
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 10_000
            or any(not isinstance(row, list) or len(row) != 1 or type(row[0]) is not int
                   or not 0 <= row[0] < 10 for row in rows)):
        raise ValueError("Expected 1 to 10000 assignments with integer cluster IDs in 0..9")
    clusters = [row[0] for row in rows]
    if set(clusters) != set(range(max(clusters) + 1)):
        raise ValueError("Expected consecutive cluster IDs starting at zero")
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or labels["feature"] != {"cluster": 0} or type(labels["feature"]["cluster"]) is not int
            or not isinstance(labels["sample"], dict) or len(labels["sample"]) != len(rows)
            or any(not _name(name) or type(i) is not int for name, i in labels["sample"].items())
            or set(labels["sample"].values()) != set(range(len(rows)))):
        raise ValueError("Invalid sample or cluster feature labels")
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
    if not {"spot", "x", "y"} <= set(axes.get("sample", [])):
        raise ValueError("Expected spot, x and y on the sample axis")
    ids = info["spot"]
    if not all(map(_name, ids)) or len(set(ids)) != len(ids):
        raise ValueError("Expected distinct nonempty spot IDs")
    if any(type(v) is not int or not 0 <= v <= 10_000_000 for axis in ("x", "y") for v in info[axis]):
        raise ValueError("Expected integer pixel coordinates in 0..10000000")
    if len(set(zip(info["x"], info["y"]))) != len(rows):
        raise ValueError("Duplicate pixel position")
    return clusters, info


def _reference(text, expected):
    if not isinstance(text, str):
        raise ValueError("Expected a reference CSV")
    by_id = {}
    try:
        records = csv.reader(StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
        if next(records, None) != ["spot", "label"]:
            raise ValueError("Expected reference header spot,label")
        for row in records:
            if len(row) != 2:
                raise ValueError("Expected two fields per reference record")
            spot, label = row
            if spot not in expected or spot in by_id:
                raise ValueError("Unknown or duplicate reference ID")
            if label and not _name(label):
                raise ValueError("Invalid reference label")
            by_id[spot] = label
    except csv.Error as exc:
        raise ValueError("Invalid reference CSV") from exc
    if by_id.keys() != expected:
        raise ValueError("Missing reference IDs")
    labels = sorted(set(by_id.values()) - {""})
    if not 1 <= len(labels) <= 10:
        raise ValueError("Expected 1 to 10 nonempty reference labels")
    return by_id, labels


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
    by_id, labels = _reference(inputs["reference"], set(info["spot"]))
    index = {label: i for i, label in enumerate(labels)}
    counts = [[0] * len(labels) for _ in range(max(clusters) + 1)]
    points = []
    evaluated = 0
    for spot, x, y, cluster in zip(info["spot"], info["x"], info["y"], clusters, strict=True):
        column = index.get(by_id[spot])
        if column is not None:
            counts[cluster][column] += 1
            evaluated += 1
        points.append([spot, x, y, cluster, column])
    matched, mapping = _colors(counts)
    summary = dict(total=len(points), evaluated=evaluated, unlabeled=len(points) - evaluated,
                   ari=_ari(counts, evaluated), labels=labels, contingency=counts, matched=matched,
                   mapping=mapping)
    return {"summary": summary, "comparison": {**summary, "points": points}}

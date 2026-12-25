"""Seeded k-means++ and Lloyd iteration on numeric features. Positions are not features."""

from math import dist, fsum
from random import Random


INPUTS = {"form": "form"}
PARAMETERS = {"clusters": {"type": "integer", "required": True},
              "seed": {"type": "integer", "required": True},
              "iterations": {"type": "integer", "required": True}}
OUTPUTS = {"assignments": "form", "summary": "json"}


def _pixels(values):
    result = []
    for value in values:
        if isinstance(value, str) and len(value) <= 8 and value.isascii() and value.isdecimal():
            value = int(value)
        if type(value) is not int or not 0 <= value <= 10_000_000:
            raise ValueError("Invalid pixel coordinate")
        result.append(value)
    return result


def _init(rows, k, seed):
    rng = Random(seed)
    indices = [rng.randrange(len(rows))]
    nearest = [float("inf")] * len(rows)
    while len(indices) < k:
        center = rows[indices[-1]]
        nearest = [min(d, dist(row, center) ** 2) for d, row in zip(nearest, rows)]
        if not any(nearest):
            raise ValueError("Fewer distinct feature vectors than requested clusters")
        indices.append(rng.choices(range(len(rows)), weights=nearest)[0])
    return indices


def run(inputs, params):
    form = inputs["form"]
    rows = form["data"]
    k, seed, limit = (params[name] for name in ("clusters", "seed", "iterations"))
    if (type(k) is not int or not 2 <= k <= min(len(rows), 10)
            or type(seed) is not int or not 0 <= seed <= 2**32 - 1
            or type(limit) is not int or not 1 <= limit <= 100):
        raise ValueError("Expected 2–10 clusters, an unsigned 32-bit seed and 1–100 iterations")
    if (form["dims"] != ["sample", "feature"] or len(rows) > 10000
            or len(rows) * len(rows[0]) > 200000
            or any(type(x) not in (float, int) or not -1e50 <= x <= 1e50 for r in rows for x in r)):
        raise ValueError("Expected finite sample by feature measurements")
    if not {"spot", "x", "y"} <= set(form["axis_info"].get("sample", [])):
        raise ValueError("Attach spot IDs and pixel coordinates to samples")
    source = form["info"]
    ids, x, y = source["spot"], _pixels(source["x"]), _pixels(source["y"])
    if (any(not isinstance(s, str) or not s.strip() or s != s.strip() or not s.isprintable() for s in ids)
            or len(set(ids)) != len(rows) or len(set(zip(x, y, strict=True))) != len(rows)):
        raise ValueError("Duplicate or invalid spot IDs or positions")
    initial = _init(rows, k, seed)
    centers = [rows[i] for i in initial]
    labels = None
    for iteration in range(1, limit + 1):
        assigned = [min(range(k), key=lambda j: dist(row, centers[j])) for row in rows]
        groups = [[] for _ in centers]
        for index, group in enumerate(assigned):
            groups[group].append(rows[index])
        if not all(groups):
            raise ValueError("Empty cluster; use fewer clusters or a different seed")
        if assigned == labels:
            break
        labels = assigned
        updated = [[fsum(col) / len(group) for col in zip(*group, strict=True)] for group in groups]
        if updated == centers:
            break
        centers = updated
    else:
        raise ValueError("Partition did not converge within the iteration limit")
    summary = {"initial_indices": initial, "sizes": list(map(len, groups)), "iterations": iteration,
               "inertia": round(fsum(dist(row, centers[i]) ** 2 for row, i in zip(rows, labels)), 6)}
    return {"assignments": {"dims": ["sample", "feature"], "data": [[i] for i in labels],
                            "labels": {"sample": form["labels"]["sample"], "feature": {"cluster": 0}},
                            "info": {"missing_code": None, "spot": ids, "x": x, "y": y},
                            "axis_info": {"sample": ["spot", "x", "y"]}},
            "summary": summary}

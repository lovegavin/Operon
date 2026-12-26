"""Repeated equal-weight neighborhood means, including the central observation."""

from math import fsum, isfinite


INPUTS = {"form": "form", "graph": "form"}
PARAMETERS = {"rounds": {"type": "integer", "required": True}}
OUTPUTS = {"form": "form", "summary": "json"}


def _index(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 8:
        value = int(value)
    if type(value) is not int or not 0 <= value <= 10_000_000:
        raise ValueError("Expected nonnegative integer lattice coordinates")
    return value


def _positions(matrix, count):
    coords = []
    for axis in ("row", "col"):
        values = matrix["info"].get(axis)
        if (axis not in matrix["axis_info"]["sample"] or not isinstance(values, list)
                or len(values) != count):
            raise ValueError("Expected one pair of lattice coordinates per sample")
        coords.append([_index(value) for value in values])
    points = list(zip(*coords, strict=True))
    if len(set(points)) != count or len({(r + c) % 2 for r, c in points}) != 1:
        raise ValueError("Expected distinct lattice coordinates on one hexagonal grid")
    return points


def run(inputs, params):
    form, graph, rounds = inputs["form"], inputs["graph"], params["rounds"]
    if type(rounds) is not int or not 1 <= rounds <= 12:
        raise ValueError("Expected 1 to 12 smoothing rounds")
    rows = form["data"]
    ids = form["info"].get("spot")
    if (not isinstance(graph, dict) or graph.get("dims") != ["sample", "feature"]
            or not isinstance(graph.get("info"), dict) or graph["info"].get("missing_code", False) is not None
            or not isinstance(graph.get("axis_info"), dict)
            or not isinstance(graph["axis_info"].get("sample"), list)
            or not {"spot", "row", "col"} <= set(graph["axis_info"]["sample"])
            or not isinstance(graph.get("labels"), dict)
            or graph["labels"].get("feature") != {f"neighbor_{i+1}": i for i in range(6)}
            or any(type(i) is not int for i in graph["labels"]["feature"].values())):
        raise ValueError("Expected a six-column neighbor Form with sample coordinates")
    if (form["dims"] != ["sample", "feature"] or "spot" not in form["axis_info"].get("sample", [])
            or not isinstance(ids, list) or len(ids) != len(rows)
            or any(not isinstance(v, str) or not v.strip() for v in ids) or len(set(ids)) != len(ids)
            or graph["info"].get("spot") != ids):
        raise ValueError("Neighbor Form and feature matrix must have the same ordered spot IDs")
    if (not rows or len(rows) > 10000 or len(rows) * len(rows[0]) > 200000
            or any(type(x) not in (float, int) or not -1e100 <= x <= 1e100
                   or not isfinite(x) for row in rows for x in row)):
        raise ValueError("Expected at most 200000 finite measurements on up to 10000 spots")
    if _positions(form, len(rows)) != _positions(graph, len(rows)):
        raise ValueError("Neighbor Form and feature matrix must have the same lattice coordinates")
    table = graph.get("data")
    if not isinstance(table, list) or len(table) != len(rows):
        raise ValueError("Expected one neighbor row per spot")
    edges = []
    for i, row in enumerate(table):
        if not isinstance(row, list) or len(row) != 6:
            raise ValueError("Expected six neighbor columns")
        indices = [j for j in row if j is not None]
        if (any(type(j) is not int or j == i or not 0 <= j < len(rows) for j in indices)
                or row != sorted(set(indices)) + [None] * (6 - len(indices))):
            raise ValueError("Expected unique ascending neighbor indices followed by nulls")
        edges.append(indices)
    if any(i not in edges[j] for i, row in enumerate(edges) for j in row):
        raise ValueError("Expected symmetric neighbor relationships")
    for _ in range(rounds):
        update = []
        for i, neighbors in enumerate(edges):
            vectors = [rows[i], *(rows[j] for j in neighbors)]
            update.append([round(fsum(values) / len(vectors), 8) for values in zip(*vectors, strict=True)])
        rows = update
    # Local to this independent operator (docs/protocol/form-info.md).
    info = dict(form["info"])
    encoders = {}
    mappings = info.pop("encoders", {})
    if not isinstance(mappings, dict) or any(not isinstance(v, dict) for v in mappings.values()):
        raise ValueError("Invalid info.encoders")
    for dim, entries in mappings.items():
        names = set(form["axis_info"].get(dim, ()))
        retained = {key: value for key, value in entries.items() if key in names}
        if retained:
            encoders[dim] = retained
    if encoders:
        info["encoders"] = encoders
    for key in ("representation", "alphabet", "ploidy", "method", "normal_score", "lower", "upper"):
        info.pop(key, None)
    info["transform"] = "spatial.smooth"
    return {"form": dict(form, data=rows, info=info),
            "summary": {"rounds": rounds, "include_self": True, "spots": len(rows)}}

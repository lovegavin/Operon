"""Repeated equal-weight neighborhood means, including the central observation."""

from math import fsum, isfinite


INPUTS = {"form": "form", "graph": "json"}
PARAMETERS = {"rounds": {"type": "integer", "required": True}}
OUTPUTS = {"form": "form", "summary": "json"}


def run(inputs, params):
    form, graph, rounds = inputs["form"], inputs["graph"], params["rounds"]
    if type(rounds) is not int or not 1 <= rounds <= 12:
        raise ValueError("Expected 1 to 12 smoothing rounds")
    rows = form["data"]
    ids = form["info"].get("spot")
    if (form["dims"] != ["sample", "feature"] or "spot" not in form["axis_info"].get("sample", [])
            or not isinstance(ids, list) or len(ids) != len(rows)
            or any(not isinstance(v, str) or not v.strip() for v in ids) or len(set(ids)) != len(ids)
            or not isinstance(graph, dict) or graph.get("spots") != ids):
        raise ValueError("Neighbor graph and feature matrix must have the same ordered spot IDs")
    if any(axis not in form["axis_info"]["sample"] or graph.get(axis) != form["info"][axis]
           for axis in ("row", "col")):
        raise ValueError("Neighbor graph and feature matrix must have the same lattice coordinates")
    if (not rows or len(rows) > 10000 or len(rows) * len(rows[0]) > 200000
            or any(type(x) not in (float, int) or not -1e100 <= x <= 1e100
                   or not isfinite(x) for row in rows for x in row)):
        raise ValueError("Expected at most 200000 finite measurements on up to 10000 spots")
    edges = graph.get("neighbors")
    if (not isinstance(edges, list) or len(edges) != len(rows)
            or any(not isinstance(row, list) or len(row) > 6
                   or any(type(j) is not int or j == i or not 0 <= j < len(rows) for j in row)
                   or len(set(row)) != len(row) for i, row in enumerate(edges))
            or any(i not in edges[j] for i, row in enumerate(edges) for j in row)):
        raise ValueError("Expected a symmetric adjacency list with at most six neighbors per spot")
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

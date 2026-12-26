"""Six-adjacency on a staggered lattice in doubled-column coordinates."""


INPUTS = {"form": "form"}
PARAMETERS = {}
OUTPUTS = {"graph": "form", "summary": "json"}


def _index(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 8:
        value = int(value)
    if type(value) is not int or not 0 <= value <= 10_000_000:
        raise ValueError("Expected nonnegative integer lattice coordinates")
    return value


def run(inputs, params):
    form = inputs["form"]
    if (form["dims"] != ["sample", "feature"]
            or not {"spot", "row", "col"} <= set(form["axis_info"].get("sample", []))):
        raise ValueError("Annotate samples with spot, row and col")
    info = form["info"]
    ids = info["spot"]
    if (len(ids) != len(form["data"]) or not 1 <= len(ids) <= 10000
            or any(not isinstance(s, str) or not s.strip() for s in ids) or len(set(ids)) != len(ids)):
        raise ValueError("Expected up to 10000 distinct, nonempty spot IDs")
    positions = [(_index(r), _index(c)) for r, c in zip(info["row"], info["col"], strict=True)]
    index = {pos: i for i, pos in enumerate(positions)}
    if (len(positions) != len(ids) or len(index) != len(ids)
            or len({(r + c) % 2 for r, c in positions}) != 1):
        raise ValueError("Each spot needs one distinct position on the same hexagonal grid")
    offsets = ((0, -2), (0, 2), (-1, -1), (-1, 1), (1, -1), (1, 1))
    adjacency = [sorted(index[p] for dr, dc in offsets if (p := (r + dr, c + dc)) in index)
                 for r, c in positions]
    degree = [len(row) for row in adjacency]
    graph = {"dims": ["sample", "feature"],
             "labels": {"sample": form["labels"]["sample"], "feature": {f"neighbor_{i+1}": i for i in range(6)}},
             "data": [row + [None] * (6 - len(row)) for row in adjacency],
             "info": {"spot": ids, "row": info["row"], "col": info["col"], "missing_code": None},
             "axis_info": {"sample": ["spot", "row", "col"]}}
    return {"graph": graph,
            "summary": {"spots": len(ids), "edges": sum(degree) // 2,
                        "isolated": degree.count(0), "degree_counts": [degree.count(i) for i in range(7)]}}

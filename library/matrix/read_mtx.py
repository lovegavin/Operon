"""Read an integer Matrix Market coordinate file with two explicit label tables."""

INPUTS = {"matrix": "text", "features": "text", "barcodes": "text"}
OUTPUTS = {"form": "form"}
PARAMETERS = {"representation": {"type": "string", "required": False},
              "complete_counts": {"type": "boolean", "required": False}}
_MAX = 2**53 - 1


def _lines(text):
    return text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n").split("\n")


def _table(text, size, name):
    rows = [line.split("\t") for line in _lines(text)]
    if len(rows) != size or any(len(r) != len(rows[0]) for r in rows):
        raise ValueError(f"Unexpected number of {name} rows or columns")
    if any("\x00" in v or "\ufeff" in v for r in rows for v in r):
        raise ValueError(f"Invalid {name} field")
    ids = [r[0] for r in rows]
    if any(not v or v.strip() != v for v in ids):
        raise ValueError(f"Expected nonempty unpadded {name} ID")
    if len(set(ids)) != len(ids):
        raise ValueError(f"Duplicate {name} ID")
    return [list(col) for col in zip(*rows)]


def _triple(line):
    parts = line.split()
    if len(parts) != 3 or not all(v.isascii() and v.isdecimal() and len(v) <= 16 for v in parts):
        raise ValueError("Expected three nonnegative decimal integers")
    return tuple(int(v) for v in parts)


def run(inputs, params):
    if "representation" in params and params["representation"] not in ("counts", "copy_number"):
        raise ValueError("Confirm counts or copy_number, or omit representation when unknown")
    complete = params.get("complete_counts", False)
    if type(complete) is not bool or (complete and params.get("representation") != "counts"):
        raise ValueError("Only confirm complete_counts for a full source counts matrix")
    lines = iter(_lines(inputs["matrix"]))
    if next(lines).lower().split() != ["%%matrixmarket", "matrix", "coordinate", "integer", "general"]:
        raise ValueError("Expected Matrix Market coordinate integer general")
    rows = (line for line in lines if line.strip() and not line.startswith("%"))
    genes, samples, entries = _triple(next(rows, ""))
    if min(genes, samples) < 1 or max(genes, samples) > 50_000 or genes * samples > 200_000:
        raise ValueError("Matrix dimensions outside supported range")
    if entries > genes * samples:
        raise ValueError("Too many coordinates")
    features, *columns = _table(inputs["features"], genes, "feature")
    barcodes, *annotations = _table(inputs["barcodes"], samples, "barcode")
    # A matrix file is feature by sample. Omitted coordinates denote exact zeros.
    data = [[0] * genes for _ in barcodes]
    seen = set()
    for line in rows:
        i, j, value = _triple(line)
        if not (1 <= i <= genes and 1 <= j <= samples and value <= _MAX):
            raise ValueError("Coordinate or value outside supported range")
        if (i, j) in seen:
            raise ValueError("Duplicate coordinate")
        seen.add((i, j))
        data[j - 1][i - 1] = value
    if len(seen) != entries:
        raise ValueError("Coordinate count does not match the header")
    info = {"missing_code": None, "barcode": barcodes}
    axes = {"sample": ["barcode"]}
    if columns:
        axes["feature"] = ["feature_name", "feature_type"][:len(columns)]
        axes["feature"].extend(f"feature_column_{i}" for i in range(4, len(columns) + 2))
        info.update(zip(axes["feature"], columns, strict=True))
    for i, column in enumerate(annotations, 2):
        key = f"barcode_column_{i}"
        axes["sample"].append(key)
        info[key] = column
    if "representation" in params:
        info["representation"] = params["representation"]
    if complete:
        totals = [sum(row) for row in data]
        if not all(0 < t <= _MAX for t in totals):
            raise ValueError("Complete counts require positive sample totals up to 2^53 - 1")
        axes["sample"].append("total")
        info["total"] = totals
    return {"form": dict(dims=["sample", "feature"], data=data,
                         labels=dict(sample={k: i for i, k in enumerate(barcodes)},
                                     feature={k: i for i, k in enumerate(features)}),
                         info=info, axis_info=axes)}

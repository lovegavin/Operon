"""Write an integer Matrix Market coordinate file and literal TSV label tables."""

INPUTS = {"form": "form"}
OUTPUTS = {"matrix": "text", "features": "text", "barcodes": "text"}
PARAMETERS = {"sample_key": {"type": "string", "required": True}}
_MAX = 2**53 - 1


def _field(value):
    return (isinstance(value, str) and value and value == value.strip()
            and not any(c in value for c in "\t\r\n\x00\ufeff"))


def _table(ids, fields, info, axes, prefix):
    # Numbered annotations retain the original TSV column positions, even after axis reordering.
    extras = [name for name in axes if name.startswith(prefix) and name[len(prefix):].isascii()
              and name[len(prefix):].isdecimal()]
    first = len(fields) + 2
    expected = [f"{prefix}{i}" for i in range(first, first + len(extras))]
    if set(extras) != set(expected):
        raise ValueError("Incomplete TSV annotations")
    columns = [info[name] for name in fields + expected]
    if any(not isinstance(v, str) or any(c in v for c in "\t\r\n\x00\ufeff") for col in columns for v in col):
        raise ValueError("Invalid TSV annotation")
    return "".join("\t".join(row) + "\n" for row in zip(ids, *columns, strict=True))


def run(inputs, params):
    form = inputs["form"]
    if not isinstance(form, dict) or form.get("dims") != ["sample", "feature"]:
        raise ValueError("Expected sample rows and feature columns")
    info, axes = form.get("info"), form.get("axis_info")
    data, labels = form.get("data"), form.get("labels")
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or info.get("representation") not in ("counts", "copy_number")
            or info.keys() & {"transform", "method", "normal_score", "lower", "upper"}):
        raise ValueError("Expected original counts or copy_number, null missing marker and no transform")
    if (not isinstance(axes, dict) or not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not axes.keys() <= labels.keys() or not isinstance(data, list) or not data
            or not isinstance(data[0], list) or not data[0]):
        raise ValueError("Invalid input matrix")
    samples, genes = len(data), len(data[0])
    if max(samples, genes) > 50_000 or samples * genes > 200_000:
        raise ValueError("Matrix dimensions outside supported range")
    bound = set()
    for dim, size in (("sample", samples), ("feature", genes)):
        names, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(names, dict) or len(names) != size or not isinstance(fields, list)
                or any(not isinstance(k, str) or type(v) is not int for k, v in names.items())
                or set(names.values()) != set(range(size))):
            raise ValueError(f"Invalid {dim} axis")
        for field in fields:
            if (not isinstance(field, str) or field in bound or not isinstance(info.get(field), list)
                    or len(info[field]) != size or any(isinstance(v, (list, dict)) for v in info[field])):
                raise ValueError(f"Invalid {dim} annotation")
            bound.add(field)
    key = params.get("sample_key")
    if not isinstance(key, str) or not key.strip() or key not in axes.get("sample", []) or key == "total":
        raise ValueError("Bind a separate sample ID column")
    codes = info[key]
    if not all(_field(v) for v in codes) or len(set(codes)) != samples:
        raise ValueError("Expected distinct nonempty text barcodes without tabs or newlines")
    ids = sorted(labels["feature"], key=labels["feature"].get)
    fields = [k for k in ("feature_name", "feature_type") if k in axes.get("feature", [])]
    if fields == ["feature_type"]:
        raise ValueError("A feature type requires a feature name")
    if not all(_field(v) for v in ids):
        raise ValueError("Expected nonempty text feature IDs without tabs or newlines")
    features = _table(ids, fields, info, axes.get("feature", []), "feature_column_")
    barcodes = _table(codes, [], info, axes["sample"] if key == "barcode" else [], "barcode_column_")
    entries = []
    for j, row in enumerate(data, 1):
        if not isinstance(row, list) or len(row) != genes:
            raise ValueError("Expected rectangular matrix")
        for i, value in enumerate(row, 1):
            if type(value) not in (int, float) or not 0 <= value <= _MAX or int(value) != value:
                raise ValueError("Expected complete nonnegative integers up to 2^53 - 1")
            if value:
                entries.append(f"{i} {j} {int(value)}\n")
    header = f"%%MatrixMarket matrix coordinate integer general\n{genes} {samples} {len(entries)}\n"
    return {"matrix": header + "".join(entries),
            "features": features, "barcodes": barcodes}

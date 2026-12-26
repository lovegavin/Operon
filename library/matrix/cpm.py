"""Scale selected counts by original sample totals per docs/protocol/form-info.md."""


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {"sample_key": {"type": "string", "required": True}}
_MAXIMUM = 2**53 - 1


def _total(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        digits = value.lstrip("0")
        if 1 <= len(digits) <= 16:
            value = int(digits)
    if type(value) is not int or not 0 < value <= _MAXIMUM:
        raise ValueError("Expected a positive full sample total up to 2^53 - 1")
    return value


def run(inputs, params):
    form = inputs["form"]
    if not isinstance(form, dict) or form.get("dims") != ["sample", "feature"]:
        raise ValueError("Expected sample rows and feature columns")
    info, axes = form.get("info"), form.get("axis_info")
    labels, data = form.get("labels"), form.get("data")
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Expected info.missing_code=null")
    if info.get("representation") != "counts":
        raise ValueError("Confirm source counts with info.representation=counts")
    if info.keys() & {"transform", "method", "normal_score", "lower", "upper"}:
        raise ValueError("Source counts conflict with a transformation or its parameters")
    if (not isinstance(axes, dict) or not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not axes.keys() <= labels.keys() or not isinstance(data, list) or not data
            or not isinstance(data[0], list) or not data[0]):
        raise ValueError("Invalid count matrix")
    names = set()
    for dim, size in (("sample", len(data)), ("feature", len(data[0]))):
        mapping, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(mapping, dict) or len(mapping) != size or not isinstance(fields, list)
                or any(not isinstance(k, str) or not k.strip() or type(i) is not int for k, i in mapping.items())
                or set(mapping.values()) != set(range(size))):
            raise ValueError(f"Invalid {dim} labels")
        for name in fields:
            if (not isinstance(name, str) or name in names or name in {"alphabet", "ploidy", "encoders"}
                    or not isinstance(info.get(name), list) or len(info[name]) != size
                    or any(isinstance(v, (dict, list)) for v in info[name])):
                raise ValueError(f"Invalid {dim} annotation")
            names.add(name)
    samples = axes.get("sample", [])
    if "total" not in samples:
        raise ValueError("Bind full source totals to the sample axis as info.total")
    key = params.get("sample_key")
    if not isinstance(key, str) or not key.strip() or key == "total" or key not in samples:
        raise ValueError("Bind a separate text ID column to the sample axis")
    if not all(isinstance(v, str) and v.strip() for v in info[key]) or len(set(info[key])) != len(data):
        raise ValueError("Expected unique nonempty text sample IDs")
    totals = [_total(value) for value in info["total"]]
    for row, total in zip(data, totals):
        if not isinstance(row, list) or len(row) != len(data[0]):
            raise ValueError("Expected rectangular count data")
        if (any(type(x) not in (int, float) or not 0 <= x <= total or int(x) != x for x in row)
                or sum(map(int, row)) > total):
            raise ValueError("Expected complete nonnegative integer counts within the full sample total")
    encoders = info.get("encoders", {})
    if (not isinstance(encoders, dict) or not encoders.keys() <= labels.keys()
            or any(not isinstance(mapping, dict) or not mapping.keys() <= labels[dim].keys() | set(axes.get(dim, []))
                   for dim, mapping in encoders.items())):
        raise ValueError("Invalid encoder targets")
    retained = {}
    for dim, mapping in encoders.items():
        annotations = {k: v for k, v in mapping.items() if k in axes.get(dim, [])}
        if annotations:
            retained[dim] = annotations
    result = dict(info, transform="cpm")
    for name in ("representation", "encoders", "alphabet", "ploidy"):
        result.pop(name, None)
    if retained:
        result["encoders"] = retained
    scaled = [[int(x) * 1_000_000 / total for x in row] for row, total in zip(data, totals)]
    return {"form": dict(form, data=scaled, info=result),
            "summary": dict(samples=len(data), features=len(data[0]), min_total=min(totals), max_total=max(totals))}

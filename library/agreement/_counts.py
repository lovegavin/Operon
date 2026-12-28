"""Label-preserving count matrices per docs/protocol/{operator,form-info}.md."""

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _read(form, key):
    if (not isinstance(form, dict) or form.keys() != {"dims", "labels", "info", "axis_info", "data"}
            or form["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Require a sample and feature matrix")
    data, labels, info, axes = (form[k] for k in ("data", "labels", "info", "axis_info"))
    if (not isinstance(info, dict) or info.get("missing_code", False) is not None
            or info.get("representation") != "counts"):
        raise ValueError("Require info.missing_code=null and info.representation=counts")
    if info.keys() & {"transform", "ploidy", "alphabet", "method", "normal_score", "lower", "upper"}:
        raise ValueError("Conflicting count properties")
    if (not isinstance(data, list) or len(data) < 2 or not isinstance(data[0], list) or len(data[0]) < 2
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)
            or any(type(x) not in (int, float) or not 0 <= x < 2**53 or int(x) != x for row in data for x in row)):
        raise ValueError("Require at least two rows and columns of complete rectangular nonnegative integer counts")
    encoders = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(encoders, dict) or not encoders.keys() <= labels.keys()):
        raise ValueError("Invalid axes or encoders")
    seen = set()
    for dim, length in zip(form["dims"], (len(data), len(data[0])), strict=True):
        index, codes, fields = labels[dim], encoders.get(dim, {}), axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != length or not isinstance(fields, list)
                or any(not _text(k) or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(length))):
            raise ValueError("Invalid labels or positions")
        for field in fields:
            if (not _text(field) or field in seen or not isinstance(info.get(field), list)
                    or len(info[field]) != length or any(isinstance(v, (list, dict)) for v in info[field])):
                raise ValueError("Invalid axis annotations")
            seen.add(field)
        if not isinstance(codes, dict) or not codes.keys() <= index.keys() | set(fields):
            raise ValueError("Invalid encoder targets")
    if (key not in axes.get("sample", []) or key in encoders.get("sample", {})
            or encoders.get("feature", {}).keys() & labels["feature"].keys()):
        raise ValueError("Require an unencoded row key and counts")
    ids = info[key]
    if not all(_text(v) for v in ids) or len(set(ids)) != len(ids):
        raise ValueError("Require unique nonempty text row identifiers")
    rows = data if form["dims"][0] == "sample" else zip(*data, strict=True)
    table = [[int(x) for x in row] for row in rows]
    if sum(map(sum, table)) >= 2**53:
        raise ValueError("Table total must be below 2**53")
    return table, ids, sorted(labels["feature"], key=labels["feature"].get)


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or params.keys() != PARAMETERS.keys() or not all(map(_text, params.values()))):
        raise ValueError("Require one Form and the declared text parameters")
    table, ids, columns = _read(inputs["form"], params["row_key"])
    if PAIRED:
        if set(ids) != set(columns):
            raise ValueError("Row and column category names must match exactly")
        lookup = dict(zip(ids, table, strict=True))
        table = [lookup[k] for k in columns]
    values = calculate(table, params)
    labels = {"sample": {"summary": 0}, "feature": {k: i for i, k in enumerate(values)}}
    result = dict(data=[list(values.values())], dims=["sample", "feature"], labels=labels,
                  info={"missing_code": None}, axis_info={})
    log = dict(parameters=params, input_rows=ids, rows=columns if PAIRED else ids, columns=columns,
               row_totals=list(map(sum, table)), column_totals=list(map(sum, zip(*table, strict=True))))
    return {"form": result, "summary": log}

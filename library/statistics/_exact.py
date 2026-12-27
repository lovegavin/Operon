"""Count inputs and raw p-values under docs/protocol/{operator,form-info}.md."""

from math import comb


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}


def _validated(form, key, names, output):
    if not isinstance(form, dict) or form.get("dims") != ["sample", "feature"]:
        raise ValueError("Each sample row must describe one test")
    data, labels = form.get("data"), form.get("labels")
    info, axes = form.get("info"), form.get("axis_info")
    if (not isinstance(data, list) or not data or not isinstance(labels, dict)
            or labels.keys() != {"sample", "feature"} or not isinstance(axes, dict) or not axes.keys() <= labels.keys()):
        raise ValueError("Invalid count matrix")
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require info.missing_code=null")
    if info.get("representation") != "counts":
        raise ValueError("Confirm untransformed frequencies with info.representation=counts")
    if info.keys() & {"transform", "method", "normal_score", "lower", "upper", "alphabet", "ploidy"}:
        raise ValueError("Conflicting value properties for a frequency table")
    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict) or not encoders.keys() <= labels.keys():
        raise ValueError("Invalid encoder dimensions")
    bound = set()
    for dim, size in (("sample", len(data)), ("feature", len(names))):
        index, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(fields, list)
                or any(not isinstance(k, str) or not k.strip() or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError(f"Invalid {dim} labels")
        for field in fields:
            if (not isinstance(field, str) or not field.strip() or field in bound
                    or not isinstance(info.get(field), list) or len(info[field]) != size
                    or any(isinstance(v, (dict, list)) for v in info[field])):
                raise ValueError(f"Invalid {dim} annotation")
            bound.add(field)
        mapping = encoders.get(dim, {})
        if not isinstance(mapping, dict) or not mapping.keys() <= index.keys() | set(fields):
            raise ValueError("Invalid encoder target")
    fields = axes.get("sample", [])
    if (not isinstance(key, str) or key not in fields or output in fields
            or not all(isinstance(v, str) and v.strip() for v in info[key]) or len(set(info[key])) != len(data)):
        raise ValueError("Require unique text test IDs and an unused output column")
    index = labels["feature"]
    if index.keys() != set(names) or index.keys() & encoders.get("feature", {}).keys():
        raise ValueError("Expected unencoded count columns " + ", ".join(names))
    rows = []
    for row in data:
        if (not isinstance(row, list) or len(row) != len(names)
                or any(type(x) not in (int, float) or not 0 <= x <= 1000 or int(x) != x for x in row)
                or sum(row) > 1000):
            raise ValueError("Each test needs complete nonnegative integer counts with a total of at most 1000")
        rows.append(tuple(int(row[index[k]]) for k in names))
    metadata = {field: info[field] for field in fields}
    metadata.update(missing_code=None, representation="pvalue")
    retained = {k: v for k, v in encoders.get("sample", {}).items() if k in fields}
    if retained:
        metadata["encoders"] = {"sample": retained}
    return rows, metadata, fields


def run(inputs, params):
    if params.get("design") != DESIGN:
        raise ValueError("Confirm the study design with design=" + DESIGN)
    side = params.get("alternative") if "alternative" in PARAMETERS else "two-sided"
    if side not in ("two-sided", "less", "greater"):
        raise ValueError("Choose two-sided, less or greater")
    form = inputs["form"]
    column = METHOD + "_p"
    rows, info, fields = _validated(form, params.get("sample_key"), COLUMNS, column)
    values = [[probability(row, side)] for row in rows]
    result = dict(dims=["sample", "feature"], labels={"sample": form["labels"]["sample"], "feature": {column: 0}},
                  data=values, info=info, axis_info={"sample": fields})
    summary = dict(test=METHOD, design=DESIGN, alternative=side, tests=len(rows),
                   count_columns=list(COLUMNS), p_value_column=column)
    return dict(form=result, summary=summary)

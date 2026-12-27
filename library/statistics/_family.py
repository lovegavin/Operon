"""Shared input and output handling under docs/protocol/{operator,form-info}.md."""

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {"sample_key": {"type": "string", "required": True},
              "confirm_raw": {"type": "boolean", "required": True}}


def _family(inputs, params, method, adjust):
    if params.get("confirm_raw") is not True:
        raise ValueError("Confirm that the column contains one complete family of unadjusted p-values")
    form = inputs["form"]
    if not isinstance(form, dict) or form.get("dims") != ["sample", "feature"]:
        raise ValueError("Expected one sample row per test and one p-value column")
    info, axes = form.get("info"), form.get("axis_info")
    labels, data = form.get("labels"), form.get("data")
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Expected info.missing_code=null")
    if (("representation" in info and info["representation"] != "pvalue") or
            info.keys() & {"transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}):
        raise ValueError("Value properties conflict with unadjusted p-values")
    if (not isinstance(data, list) or not data or not isinstance(labels, dict)
            or labels.keys() != {"sample", "feature"} or not isinstance(axes, dict) or not axes.keys() <= labels.keys()):
        raise ValueError("Invalid test matrix")
    bound = set()
    for dim, size in (("sample", len(data)), ("feature", 1)):
        index, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(fields, list)
                or any(not isinstance(k, str) or not k.strip() or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError(f"Expected distinct {dim} labels for a single p-value column")
        for field in fields:
            if (not isinstance(field, str) or not field.strip() or field in bound
                    or not isinstance(info.get(field), list) or len(info[field]) != size
                    or any(isinstance(v, (dict, list)) for v in info[field])):
                raise ValueError(f"Invalid {dim} annotation")
            bound.add(field)
    fields = axes.get("sample", [])
    key = params.get("sample_key")
    if (not isinstance(key, str) or key not in fields
            or not all(isinstance(v, str) and v.strip() for v in info[key]) or len(set(info[key])) != len(data)):
        raise ValueError("Bind one unique nonempty text test ID to each sample row")
    encoders = info.get("encoders", {})
    if (not isinstance(encoders, dict) or not encoders.keys() <= labels.keys()
            or any(not isinstance(mapping, dict) or not mapping.keys() <= set(axes.get(dim, [])) | labels[dim].keys()
                   for dim, mapping in encoders.items())):
        raise ValueError("Invalid encoder targets")
    if labels["feature"].keys() & encoders.get("feature", {}).keys():
        raise ValueError("Cannot adjust an encoded category column")
    column = method + "_p"
    if column in fields:
        raise ValueError("Adjusted column conflicts with a sample annotation")
    values = []
    for row in data:
        if (not isinstance(row, list) or len(row) != 1 or type(row[0]) not in (int, float)
                or not 0 <= row[0] <= 1):
            raise ValueError("Supply one finite unadjusted p-value in [0, 1] for every test")
        values.append(float(row[0]))
    adjusted = adjust(values)
    result = {name: info[name] for name in fields}
    result.update(missing_code=None, transform=method)
    keep = {k: v for k, v in encoders.get("sample", {}).items() if k in fields}
    if keep:
        result["encoders"] = {"sample": keep}
    output = dict(dims=["sample", "feature"], data=[[v] for v in adjusted],
                  labels={"sample": labels["sample"], "feature": {column: 0}},
                  info=result, axis_info={"sample": fields})
    return dict(form=output, summary=dict(tests=len(values), adjustment=method,
                                         source_column=next(iter(labels["feature"])), adjusted_column=column))

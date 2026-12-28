def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or params.keys() != PARAMETERS.keys() or not all(map(_text, params.values()))):
        raise ValueError("Require one Form, a response and a sample key")
    response, key = params["response"], params["sample_key"]
    columns, predictors, samples, ids, omitted = _table(inputs["form"], key, response)
    try:
        fields, rows, aggregate = calculate(columns, predictors)
        if any(not isfinite(x) for row in rows for x in row):
            raise ValueError("Nonfinite diagnostic")
    except (OverflowError, ZeroDivisionError) as exc:
        raise ValueError("Regression outside the numerical range") from exc
    info, axes = {"missing_code": None}, {}
    if aggregate:
        samples = ["fit"]
    else:
        if key in fields:
            raise ValueError("Sample key conflicts with an output column")
        info[key] = ids
        axes["sample"] = [key]
    labels = {dim: {item: i for i, item in enumerate(items)}
              for dim, items in (("sample", samples), ("feature", fields))}
    result = dict(data=rows, dims=["sample", "feature"], labels=labels, info=info, axis_info=axes)
    summary = dict(n=len(ids), p=len(columns), response=response, predictors=predictors,
                   missing_excluded=len(omitted), excluded_ids=omitted)
    return {"form": result, "summary": summary}

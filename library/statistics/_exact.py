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

"""Independent 2-by-2 count tables under docs/protocol/{operator,form-info}.md."""

COLUMNS = ("n00", "n01", "n10", "n11")


def run(inputs, params):
    if params.keys() != PARAMETERS.keys() or params["design"] != "independent":
        raise ValueError("Supply all parameters and confirm design=independent")
    if "correction" in params and type(params["correction"]) is not bool:
        raise ValueError("Choose a boolean continuity correction")
    form = inputs["form"]
    column = METHOD + "_p"
    rows, info, fields = _validated(form, params["sample_key"], COLUMNS, column)
    if params["sample_key"] in info.get("encoders", {}).get("sample", {}):
        raise ValueError("Choose an unencoded text test ID")
    results, statistics, frequencies, sparse = [], [], [], []
    for i, (a, b, c, d) in enumerate(rows):
        margins = (a + b, c + d, a + c, b + d)
        if min(margins) == 0:
            raise ValueError(f"Require positive row and column margins at row {i + 1}")
        n = sum(margins[:2])
        products = [r * s for r in margins[:2] for s in margins[2:]]
        if min(products) < 5 * n:
            sparse.append(info[params["sample_key"]][i])
        value = statistic(rows[i], products, n, params)
        probability = _chi_tail(value, 1)
        if not (0 <= value and 0 < probability <= 1):
            raise ValueError(f"Invalid statistic or tail probability at row {i + 1}")
        results.append([probability])
        statistics.append(value)
        frequencies.append([x / n for x in products])
    output = dict(dims=["sample", "feature"], labels={"sample": form["labels"]["sample"], "feature": {column: 0}},
                  data=results, info=info, axis_info={"sample": fields})
    summary = dict(test=METHOD, parameters=params, tests=len(rows), count_columns=list(COLUMNS),
                   statistic=STATISTIC, values=statistics, degrees_of_freedom=1, expected=frequencies,
                   expected_below_five=sparse, p_value_column=column)
    return dict(form=output, summary=summary)

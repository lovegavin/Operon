def _family(inputs, params, *, omit=False):
    form, rows, fields = _table(inputs, params, "confirm_raw")
    column = params.get("column")
    if column is None and len(fields) == 1:
        column = next(iter(fields))
    if column not in fields:
        raise ValueError("Select the exact unadjusted p-value column")
    info = form["info"]
    if "representation" in info and not (
            info["representation"] == "pvalue"
            or info["representation"] in ("partial.pearson", "probability.fisher_combined") and column == "p"):
        raise ValueError("Conflicting representation or wrong p-value column")
    values, positions = [], []
    for i, row in enumerate(rows):
        x = row[fields[column]]
        if x is None and omit:
            continue
        if x is None or not 0 <= x <= 1:
            raise ValueError("Require unadjusted p-values in [0, 1]")
        values.append(float(x))
        positions.append(i)
    if not values:
        raise ValueError("No observed p-values")
    return form, rows, column, values, positions


def _step_up(values, scale):
    n = len(values)
    adjusted = [0.0]*n
    upper = 1.0
    # Round the product and quotient together. Even x*43/43 can fall below x at the decision boundary.
    factor, divisor = scale.as_integer_ratio()
    for j, i in enumerate(sorted(range(n), key=values.__getitem__, reverse=True)):
        num, den = values[i].as_integer_ratio()
        upper = min(upper, (num*n*factor) / (den*(n-j)*divisor))
        adjusted[i] = upper
    return adjusted

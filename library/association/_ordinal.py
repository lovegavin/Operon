def _pairs(data, rows, cols, n, params):
    if params["order"] != "as_supplied":
        raise ValueError("Confirm the ordinal order of both axes with as_supplied")
    # Compare each cell with earlier rows only. Ties contribute zero to the numerator.
    above = [0] * len(cols)
    prior = difference = 0
    for row, total in zip(data, rows):
        left = 0
        for j, count in enumerate(row):
            right = prior - left - above[j]
            difference += count * (left - right)
            left += above[j]
            above[j] += count
        prior += total
    row_pairs = (n*n - sum(v*v for v in rows)) // 2
    column_pairs = (n*n - sum(v*v for v in cols)) // 2
    return difference, row_pairs, column_pairs

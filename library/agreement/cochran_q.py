PAIRED = False
PARAMETERS = {"row_key": {"type": "string", "required": True}}


def calculate(table, params):
    k = len(table[0])
    if k < 3 or any(x > 1 for row in table for x in row):
        raise ValueError("Require at least three paired binary 0/1 conditions")
    rows = list(map(sum, table))
    columns = list(map(sum, zip(*table, strict=True)))
    denominator = sum(r * (k-r) for r in rows)
    if not denominator:
        raise ValueError("No within-subject differences")
    statistic = (k-1) * (k * sum(c*c for c in columns) - sum(columns)**2) / denominator
    return dict(statistic=statistic, df=k-1, p=_chi_tail(statistic, k-1), n=len(rows), n_conditions=k)

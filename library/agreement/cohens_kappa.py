PAIRED = True
PARAMETERS = {"row_key": {"type": "string", "required": True}, "weights": {"type": "string", "required": True}}


def calculate(table, params):
    mode = params["weights"]
    if mode not in ("none", "linear", "quadratic"):
        raise ValueError("Choose none, linear or quadratic weights")
    rows = list(map(sum, table))
    cols = list(map(sum, zip(*table, strict=True)))
    n = sum(rows)
    observed = expected = 0
    for i, row in enumerate(table):
        for j, x in enumerate(row):
            distance = abs(i - j)
            weight = int(i != j) if mode == "none" else distance if mode == "linear" else distance**2
            observed += weight * x
            expected += weight * rows[i] * cols[j]
    if not expected:
        raise ValueError("Expected disagreement is zero")
    return dict(kappa=(expected - n * observed) / expected, n=n, n_categories=len(rows))

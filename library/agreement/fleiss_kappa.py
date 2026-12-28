PAIRED = False
PARAMETERS = {"row_key": {"type": "string", "required": True}, "method": {"type": "string", "required": True}}


def calculate(table, params):
    n, k = len(table), len(table[0])
    r = sum(table[0])
    if r < 2 or any(sum(row) != r for row in table):
        raise ValueError("Each subject must have the same number of ratings, at least two")
    # Count ordered pairs of discordant ratings, keeping integer precision until the final ratio.
    observed = n * r**2 - sum(x*x for row in table for x in row)
    if params["method"] == "fleiss":
        scale = (n*r)**2
        expected = scale - sum(sum(column)**2 for column in zip(*table, strict=True))
    elif params["method"] == "randolph":
        expected, scale = k - 1, k
    else:
        raise ValueError("Choose fleiss or randolph")
    if not expected:
        raise ValueError("Expected disagreement is zero")
    denominator = n * r * (r-1) * expected
    return dict(kappa=(denominator - observed * scale) / denominator, n_subjects=n, n_categories=k, n_raters=r)

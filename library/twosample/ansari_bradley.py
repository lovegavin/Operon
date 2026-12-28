PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "first": {"type": "string", "required": True},
    "alternative": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "ansari_bradley"
STATISTIC = "AB"
MIN_GROUPS = 2


def calculate(groups, params):
    a, b = groups
    n, m = len(a), len(b)
    if max(n, m) <= 55:
        raise ValueError("Asymptotic test requires at least one group with more than 55 observations")
    size = n + m
    ranks, _ = _ranks(a + b)
    scores = [min(r, size+1-r) for r in ranks]
    if min(scores) == max(scores):
        raise ValueError("No variation in symmetric ranks")
    # The untied score sum is floor((N+1)^2/4). Use the actual squared
    # symmetric midranks for the tie correction in the normal approximation.
    total = (size + 1)**2 // 4
    statistic = fsum(scores[:n])
    dispersion = size * fsum(v*v for v in scores) - total**2
    if dispersion <= 0:
        raise ValueError("Invalid variance of symmetric ranks")
    z = (n*total - size*statistic) / sqrt(n*m*dispersion/(size-1))
    return statistic, _normal_tail(z, params["alternative"])

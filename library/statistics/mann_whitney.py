PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "first": {"type": "string", "required": True},
    "alternative": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "mann_whitney"
STATISTIC = "U"
MIN_GROUPS = 2


def calculate(groups, params):
    a, b = groups
    n, m = len(a), len(b)
    if min(n, m) < 9:
        raise ValueError("Use at least nine observations per group for the asymptotic test")
    ranks, ties = _ranks(a + b)
    size = n + m
    if ties == size**3 - size:
        raise ValueError("All observations are tied")
    u = fsum(ranks[:n]) - n*(n+1)/2
    diff = u - n*m/2
    scale = sqrt(n*m/12 * (size+1 - ties/(size*(size-1))))
    def survival(z):
        half = _chi_tail(z*z, 1)/2
        return half if z >= 0 else 1-half

    lower, upper = survival((-diff-0.5)/scale), survival((diff-0.5)/scale)
    return u, _tail(lower, upper, params["alternative"])

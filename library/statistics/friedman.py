PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "pair_key": {"type": "string", "required": True},
}
DESIGN = "paired"
METHOD = "friedman"
STATISTIC = "chi2"
MIN_GROUPS = 7


def calculate(groups, params):
    k, n = len(groups), len(groups[0])
    if n < 11 or k < 7:
        raise ValueError("Use at least 11 blocks and 7 groups for the asymptotic test")
    scores = [0.0]*k
    ties = 0
    for block in zip(*groups, strict=True):
        ranks, count = _ranks(block)
        ties += count
        for j, rank in enumerate(ranks):
            scores[j] += rank - (k+1)/2
    if ties == n*(k**3-k):
        raise ValueError("No within-block differences")
    value = 12*fsum(x*x for x in scores)/(n*k*(k+1))/(1 - ties/(n*(k**3-k)))
    return value, _chi_tail(value, k-1)

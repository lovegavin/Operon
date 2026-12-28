METHOD = "dunn"
STATISTIC = "z"


def _variance(blocks, totals, sizes, ties, n, df):
    # Sample variance of the pooled midranks, including tie correction.
    return (n**3 - n - ties) / (12*(n-1))


def _probability(value, side, df):
    return _normal_tail(value, side)

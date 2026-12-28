METHOD = "conover"
STATISTIC = "t"


def _variance(blocks, totals, sizes, ties, n, df):
    # Pooled within-group rank variance. Avoid cancellation for nearly separated groups.
    return fsum((size*sum(v*v for v in block) - total*total) / (4*size)
                for block, total, size in zip(blocks, totals, sizes, strict=True)) / df


def _probability(value, side, df):
    return _student(value, df, side)[1]

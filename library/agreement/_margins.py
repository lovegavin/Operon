from fractions import Fraction


def _quadratic(matrix, delta):
    # Symmetric elimination accumulates d' V^-1 d. Exact pivots distinguish singular tables.
    a = [list(map(Fraction, row)) for row in matrix]
    d = list(map(Fraction, delta))
    value = Fraction(0)
    for i, row in enumerate(a):
        pivot = row[i]
        if pivot <= 0:
            raise ValueError("Singular covariance of paired marginal differences")
        value += d[i]**2 / pivot
        for j in range(i+1, len(a)):
            if not row[j]:
                continue
            factor = row[j] / pivot
            d[j] -= d[i] * factor
            for k in range(j, len(a)):
                a[j][k] -= factor * row[k]
    return float(value)


def _homogeneity(table, *, bhapkar):
    k = len(table)
    if k > 64:
        raise ValueError("Exact covariance calculation supports at most 64 categories")
    n = sum(map(sum, table))
    if not n:
        raise ValueError("Empty count table")
    df = k - 1
    rows = list(map(sum, table))
    cols = list(map(sum, zip(*table, strict=True)))
    delta = [rows[i] - cols[i] for i in range(df)]
    matrix = []
    for i in range(df):
        row = [-(table[i][j] + table[j][i]) for j in range(df)]
        row[i] += rows[i] + cols[i]
        if bhapkar:
            row = [v - Fraction(delta[i] * delta[j], n) for j, v in enumerate(row)]
        matrix.append(row)
    statistic = _quadratic(matrix, delta)
    return dict(statistic=statistic, df=df, p=_chi_tail(statistic, df), n=n, n_categories=k)

"""Mardia statistics with sample covariance. See docs/protocol/operator.md."""

_TEST = "mardia_test"
_FIELDS = ("b1p", "b2p", "skew", "small_skew", "p_skew", "p_small", "kurtosis",
           "p_kurt", "chi_df", "n_samples", "n_features")


def _third(x, y, z):
    return sum(a*b*c for a, b, c in zip(x, y, z, strict=True))


def _moments(columns, n, p):
    det, _, adj = _eliminate(columns, True)
    dual = [[_dot(a, row) for row in zip(*columns, strict=True)] for a in adj]
    # Contract the symmetric third moments. This avoids an n-by-n distance matrix.
    cubic = 0
    for i, j, k in combinations_with_replacement(range(p), 3):
        mult = 1 if i == k else 3 if i == j or j == k else 6
        xyz = _third(columns[i], columns[j], columns[k])
        if xyz:
            cubic += mult * xyz * _third(dual[i], dual[j], dual[k])
    diagonal = sum(_dot(x, y)**2 for x, y in zip(zip(*columns), zip(*dual), strict=True))
    scale = Fraction(n-1, det)
    return cubic * scale**3 / n**2, diagonal * scale**2 / n


def _compute(rows, excluded):
    n, p = len(rows), len(rows[0])
    if n <= p + 1:
        raise ValueError("Mardia requires at least p + 2 complete observations")
    b1, b2 = _moments(_center(rows), n, p)
    if b1 < 0 or b2 < 0:
        raise ValueError("Invalid standardized moments")
    df = p*(p+1)*(p+2)//6
    correction = Fraction((p+1)*(n+1)*(n+3), n*((n+1)*(p+1)-6))
    skew = n*b1/6
    small = float(skew*correction)
    z = float(b2-p*(p+2))*math.sqrt(n/(8*p*(p+2)))
    return [float(b1), float(b2), float(skew), small, _chi_tail(float(skew), df),
            _chi_tail(small, df), z, _chi_tail(z*z, 1), df, n, p]

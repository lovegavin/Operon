def _beta_fraction(a, b, x):
    # Modified Lentz evaluation of the incomplete beta fraction, DLMF 8.17.22.
    def nonzero(z):
        return z if abs(z) >= 1e-300 else 1e-300

    c = 1.0
    d = 1.0 / nonzero(1 - x * (a + b) / (a + 1))
    result = d
    for i in range(1, 10001):
        t = a + 2*i
        for coefficient in (i * (b-i) * x / ((t-1) * t),
                            -(a+i) * (a+b+i) * x / (t * (t+1))):
            c = nonzero(1 + coefficient / c)
            d = 1.0 / nonzero(1 + coefficient * d)
            step = c * d
            result *= step
        if abs(step - 1) <= 2e-15:
            return result
    raise ValueError("Incomplete beta expansion did not converge")


def _f_tails(value, df1, df2):
    if value == 0:
        return 0.0, 1.0
    scaled = value * df1
    total = scaled + df2
    a, b = df1 / 2, df2 / 2
    x, y = scaled / total, df2 / total
    with localcontext() as ctx:
        ctx.prec = 36
        da, db = Decimal(a), Decimal(b)
        ratio = Decimal(scaled) / Decimal(df2)
        normalizer = _log_gamma(da+db) - _log_gamma(da) - _log_gamma(db)
        factor = float((normalizer + da*ratio.ln() - (da+db)*(1+ratio).ln()).exp())
    if x < (a+1) / (a+b+2):
        lower = factor * _beta_fraction(a, b, x) / a
        return lower, 1 - lower
    upper = factor * _beta_fraction(b, a, y) / b
    return 1 - upper, upper

def _chi_tail(value, df):
    # Regularized upper incomplete gamma. Avoid platform-dependent erfc in logged results.
    if value == 0:
        return 1.0
    with localcontext() as ctx:
        ctx.prec = 36
        a, x = Decimal(df)/2, Decimal(value)/2
        factor = (a*x.ln() - x - _log_gamma(a)).exp()
        if x < a + 1:
            term = total = 1/a
            for i in range(1, 10001):
                term *= x/(a+i)
                total += term
                if term < total * Decimal("1e-30"):
                    return float(1 - factor*total)
        else:
            # With x >= a+1 the first denominator is positive.
            b = x + 1 - a
            c, d = Decimal("1e100"), 1/b
            fraction = d
            for i in range(1, 10001):
                coef = i*(a-i)
                b += 2
                c = b + coef/c
                d = 1/(b + coef*d)
                step = c*d
                fraction *= step
                if abs(step-1) < Decimal("1e-30"):
                    return float(factor*fraction)
    raise ValueError("Chi-square tail did not converge")

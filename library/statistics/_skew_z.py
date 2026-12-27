def _skew_z(n, skewness):
    if skewness == 0:
        return 0.0
    # D'Agostino's transform is odd. Evaluate asinh on the positive half only.
    with localcontext() as ctx:
        ctx.prec = 36
        beta = (Decimal(3*(n*n + 27*n - 70)*(n+1)*(n+3))
                / ((n-2)*(n+5)*(n+7)*(n+9)))
        w2 = (2*(beta - 1)).sqrt() - 1
        x = Decimal(abs(skewness)) * ((w2 - 1)*(n+1)*(n+3)/(12*(n-2))).sqrt()
        transformed = x if x < Decimal("1e-12") else (x + (1+x*x).sqrt()).ln()
        z = float(transformed * (2/w2.ln()).sqrt())
    return -z if skewness < 0 else z

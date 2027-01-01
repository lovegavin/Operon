"""Mauchly test with identity contrasts. See docs/protocol/operator.md."""

_TEST = "mauchly_test"
_FIELDS = ("W", "chi2", "df", "p", "n_features", "n")


def _compute(rows, excluded):
    n, p = len(rows), len(rows[0])
    if excluded or p < 3:
        raise ValueError("Mauchly requires complete data and at least three variables")
    determinant, trace, _ = _eliminate(_center(rows), False)
    ratio = Fraction(determinant * p**p, trace**p)
    if not 0 < ratio <= 1:
        raise ValueError("Invalid determinant to trace ratio")
    residual = n - 1
    rho = 1 - Fraction(2*p*p+p+2, 6*p*residual)
    w2 = Fraction((p+2)*(p-1)*(p-2)*(2*p**3+6*p*p+3*p+2), 288) / (residual*p*rho)**2
    with localcontext() as ctx:
        ctx.prec = 60
        # Compute the small difference exactly before taking logs near identity.
        delta = Decimal(ratio.denominator-ratio.numerator)/Decimal(ratio.denominator)
        if delta < Decimal("1e-30"):
            minus_log = delta + delta*delta/2
        else:
            minus_log = -(Decimal(ratio.numerator)/Decimal(ratio.denominator)).ln()
        z = float(minus_log*residual*rho.numerator/rho.denominator)
        if (ratio < 1 and z == 0) or float(ratio) == 0:
            raise ValueError("Statistic below the finite output range")
    df = p*(p+1)//2 - 1
    first, second = _chi_tail(z, df), _chi_tail(z, df+4)
    tail = first + float(w2)*(second-first)
    if not 0 <= tail <= 1:
        raise ValueError("Invalid second-order approximation")
    return [float(ratio), z, df, tail, p, n]

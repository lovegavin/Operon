from decimal import Decimal, localcontext
from functools import lru_cache


@lru_cache(maxsize=128)
def _log_gamma(value):
    # Shift before using the Stirling series. Retain precision through the log-beta subtraction.
    z = Decimal(value)
    shift = Decimal(1)
    while z < 32:
        shift *= z
        z += 1
    correction = Decimal(0)
    for num, den in ((-3617, 122400), (1, 156), (-691, 360360), (1, 1188),
                     (-1, 1680), (1, 1260), (-1, 360), (1, 12)):
        correction = correction/(z*z) + Decimal(num)/den
    return ((z-Decimal("0.5")) * z.ln() - z + Decimal("0.91893853320467274178032973640561764")
            + correction/z - shift.ln())


def _log(x):
    with localcontext() as ctx:
        ctx.prec = 36
        return float(Decimal(x).ln())

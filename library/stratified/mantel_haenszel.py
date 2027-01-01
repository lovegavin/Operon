"""Mantel–Haenszel association without continuity correction under docs/protocol/operator.md."""

from fractions import Fraction


PARAMETERS = {
    "stratum_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "case_exposed": {"type": "string", "required": False},
    "case_unexposed": {"type": "string", "required": False},
    "control_exposed": {"type": "string", "required": False},
    "control_unexposed": {"type": "string", "required": False},
    "confidence": {"type": "number", "required": False},
}
_COLUMNS = tuple((k, k) for k in ("case_exposed", "case_unexposed", "control_exposed", "control_unexposed"))
_TEST = "mantel_haenszel"
_FIELDS = ("mh_statistic", "p", "odds_ratio", "ci_low", "ci_high", "n_strata", "n_total")


def _critical(level):
    # Invert P(-z < Z < z) by integrating the standard normal density with positive terms.
    if type(level) not in (int, float) or not 0 < level < 1:
        raise ValueError("Confidence must be strictly between zero and one")
    goal = Decimal(level)
    scale = Decimal("0.79788456080286535587989211986876373695171726232987")
    lo, hi = Decimal(0), min(Decimal(9), goal*10)
    for _ in range(72):
        mid = (lo+hi)/2
        square = mid*mid
        term = acc = Decimal(1)
        for i in range(1, 300):
            term *= square/(2*i+1)
            acc += term
            if term <= acc*Decimal("1e-46"):
                break
        if scale*mid*(-square/2).exp()*acc < goal:
            lo = mid
        else:
            hi = mid
    return (lo+hi)/2


def _compute(tables, total, params):
    level = params.get("confidence", 0.95)
    z = _critical(level)
    scores = []
    variance = num = den = first = middle = last = Decimal(0)
    for a, b, c, d in tables:
        n = Decimal(a+b+c+d)
        scores.append(Fraction(a*d-b*c, a+b+c+d))
        variance += (a+b)*(c+d)*(a+c)*(b+d)/(n*n*(n-1))
        num += a*d/n
        den += b*c/n
        first += (a+d)*a*d/(n*n)
        middle += ((a+d)*b*c + (b+c)*a*d)/(n*n)
        last += (b+c)*b*c/(n*n)
    if not num or not den:
        raise ValueError("A positive finite common odds ratio is required for the interval")
    ratio = num/den
    se = ((first/(num*num) + middle/(num*den) + last/(den*den))/2).sqrt()
    factor = (z*se).exp()
    # Pairwise rational sums preserve cancellation across unequal stratum sizes.
    while len(scores) > 1:
        pairs = [scores[i] + scores[i+1] for i in range(0, len(scores)-1, 2)]
        if len(scores) % 2:
            pairs.append(scores[-1])
        scores = pairs
    delta = Decimal(scores[0].numerator)/Decimal(scores[0].denominator)
    statistic = float(delta**2/variance)
    values = [statistic, _chi_tail(statistic, 1), float(ratio), float(ratio/factor), float(ratio*factor),
              len(tables), total]
    return values, dict(confidence=level, continuity_correction=False)

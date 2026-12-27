from bisect import bisect_left, bisect_right
from math import sqrt


def _critical(confidence):
    # Invert the same two-sided tail used for P. A binary64 confidence below
    # one has a critical value below 9. Bisection avoids system libm drift.
    low, high = 0., 9.
    for _ in range(64):
        mid = (low + high) / 2
        if mid == low or mid == high:
            break
        if _chi_tail(mid*mid, 1) > 1-confidence:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def _placements(y, scores):
    # Keep twice the number of wins as integers, including half a win per tie.
    pos = [s for v, s in zip(y, scores, strict=True) if v]
    neg = [s for v, s in zip(y, scores, strict=True) if not v]
    p, n = sorted(pos), sorted(neg)
    wins = [bisect_left(n, x) + bisect_right(n, x) for x in pos]
    control_wins = [2 * len(p) - bisect_left(p, x) - bisect_right(p, x) for x in neg]
    return wins, control_wins


def _variance(values, other):
    k = len(values)
    return (k * sum(x*x for x in values) - sum(values)**2) / (k*k * (k-1) * (2*other)**2)


def _delong(y, a, b, confidence):
    if not 0 < confidence < 1:
        raise ValueError("Confidence must be strictly between zero and one")
    m, n = sum(y), len(y) - sum(y)
    if min(m, n) < 2:
        raise ValueError("DeLong requires at least two complete samples in each class")
    pos, neg = _placements(y, a)
    denom = 2 * m * n
    if b is None:
        estimate = sum(pos) / denom
        values = {"AUC": estimate}
        null, lower = 0.5, 0.
    else:
        p2, n2 = _placements(y, b)
        estimate = (sum(pos) - sum(p2)) / denom
        values = dict(AUC_a=sum(pos) / denom, AUC_b=sum(p2) / denom, difference=estimate)
        pos = [u-v for u, v in zip(pos, p2, strict=True)]
        neg = [u-v for u, v in zip(neg, n2, strict=True)]
        null, lower = 0., -1.
    se = sqrt(_variance(pos, n) + _variance(neg, m))
    width = _critical(confidence) * se if se else 0.
    z = (estimate-null) / se if se else None
    prob = _chi_tail(z*z, 1) if se else None
    values.update(SE=se, CI_low=max(lower, estimate-width), CI_high=min(1., estimate+width),
                  z=z, P=prob, n_pos=m, n_neg=n)
    return list(values), [list(values.values())], dict(z_test_defined=bool(se))

"""Two-sided binomial limits on aligned count rows under docs/protocol/operator.md."""

from math import sqrt


PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "successes": {"type": "string", "required": True},
    "trials": {"type": "string", "required": True},
    "confirm_binomial": {"type": "boolean", "required": True},
    "method": {"type": "string", "required": True},
    "confidence": {"type": "number", "required": True},
}
_METHODS = ("wilson", "clopper_pearson", "agresti_coull", "jeffreys", "wald")


def _critical(tail):
    # Half the survival probability of chi-square(1) is the positive normal tail.
    # Invert the small tail itself. At the largest level below 1, 1-tail rounds to 1.
    left, right = 0.0, 9.0
    for _ in range(64):
        z = (left + right)/2
        if z in (left, right):
            break
        if _chi_tail(z*z, 1)/2 > tail:
            left = z
        else:
            right = z
    return (left + right)/2


def _beta_series(a, b, x):
    # DLMF 8.17.22, evaluated on the convergent side of the fraction. Retain
    # extra digits so reflected Jeffreys limits stay ordered near the median.
    c = Decimal(1)
    d = 1 / (1 - (a+b)*x/(a+1))
    value = d
    for i in range(1, 10001):
        t = a+2*i
        for term in (i*(b-i)*x / ((t-1)*t), -(a+i)*(a+b+i)*x / (t*(t+1))):
            c = 1 + term/c
            d = 1 / (1 + term*d)
            step = c*d
            value *= step
        if abs(step-1) < Decimal("1e-26"):
            return value/a
    raise ValueError("Incomplete beta fraction did not converge")


@lru_cache(maxsize=512)
def _quantile(a, b, tail):
    # Safeguarded Newton iteration on I_x(a,b). Keep both x and its complement
    # until conversion so reflection does not lose a small endpoint.
    with localcontext() as ctx:
        ctx.prec = 42
        da, db, target = Decimal(a), Decimal(b), Decimal(tail)
        normalizer = _log_gamma(da+db) - _log_gamma(da) - _log_gamma(db)
        left, right = Decimal(0), Decimal(1)
        x = da/(da+db)
        for _ in range(224):
            y = 1-x
            factor = (normalizer + da*x.ln() + db*y.ln()).exp()
            if x*(da+db+2) < da+1:
                cdf = factor * _beta_series(da, db, x)
            else:
                cdf = 1 - factor * _beta_series(db, da, y)
            diff = cdf - target
            if diff < 0:
                left = x
            else:
                right = x
            if abs(diff) <= target * Decimal("1e-23") or right-left <= min(x, y) * Decimal("1e-23"):
                return x
            # Limit a Newton step to its bracket, including in the extreme tails.
            step = diff*x*y/factor if factor else None
            candidate = x-step if step is not None else left
            x = candidate if left < candidate < right else (left+right)/2
    raise ValueError("Beta quantile did not converge")


def _limits(x, n, method, tail, z):
    p, failures = x/n, n-x
    if method == "clopper_pearson":
        low = float(_quantile(x, failures+1, tail)) if x else 0.0
        high = float(1-_quantile(failures, x+1, tail)) if failures else 1.0
    elif method == "jeffreys":
        low = float(_quantile(x+0.5, failures+0.5, tail))
        high = float(1-_quantile(failures+0.5, x+0.5, tail))
    elif method == "wilson":
        radius = z*sqrt(x*failures/n + z*z/4)
        plus = x + z*z/2 + radius
        # The product of the two score roots is x^2 / (n*(n+z^2)).
        low, high = x*x/(n*plus), plus/(n+z*z)
        if not failures:
            high = 1.0
    elif method == "agresti_coull":
        size = n+z*z
        center = (x+z*z/2)/size
        half = z*sqrt((x+z*z/2)*(failures+z*z/2)/size)/size
        low, high = center-half, center+half
    else:
        half = z*sqrt(x*failures/n)/n
        low, high = p-half, p+half
    if not isfinite(low) or not isfinite(high) or not 0 <= max(0., low) <= min(1., high) <= 1:
        raise ValueError("Invalid binomial interval")
    return [x, n, p, max(0., low), min(1., high)]


def run(inputs, params):
    f = inputs.get("form") if isinstance(inputs, dict) else None
    info = f.get("info") if isinstance(f, dict) else None
    if isinstance(info, dict) and (info.keys() & _CONFLICTS or info.get("representation") != "counts"):
        raise ValueError("Require original counts with representation=counts and no conflicting value properties")
    form, rows, labels = _table(inputs, params, "confirm_binomial")
    x_name, n_name = params["successes"], params["trials"]
    if x_name == n_name or not {x_name, n_name} <= labels.keys():
        raise ValueError("Select distinct success and trial count columns")
    method, level = params["method"], params["confidence"]
    if method not in _METHODS:
        raise ValueError("Unknown binomial interval method")
    if type(level) not in (int, float) or not 0 < level < 1 or 1-level == 1:
        raise ValueError("Require a resolvable confidence level strictly between 0 and 1")
    tail = (1-level)/2
    counts = []
    for i, row in enumerate(rows):
        x, n = row[labels[x_name]], row[labels[n_name]]
        if x is None or n is None or x != int(x) or n != int(n) or not 0 <= x <= n or not 1 <= n <= 1_000_000:
            raise ValueError(f"Row {i+1} requires integer counts, 0 <= successes <= trials and 1 to 1000000 trials")
        counts.append((int(x), int(n)))
    if any(v is not None and (v < 0 or v != int(v)) for row in rows for v in row):
        raise ValueError("All measurements marked as counts must be nonnegative integers")
    z = None if method in ("clopper_pearson", "jeffreys") else _critical(tail)
    values = [_limits(x, n, method, tail, z) for x, n in counts]
    result = _result(form, ["successes", "trials", "p_hat", "ci_low", "ci_high"],
                     values, "binomial.interval", append=False)
    summary = dict(method=method, confidence=level, rows=len(values), successes=x_name, trials=n_name)
    return dict(form=result, summary=summary)

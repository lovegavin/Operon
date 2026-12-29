"""Unweighted log-link fits on complete rows under docs/protocol/{operator,form-info}.md."""

from decimal import Context, Decimal
from math import fsum, isfinite, pi, sqrt


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "response": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "categorical": {"type": "string", "required": False},
    "confidence": {"type": "number", "required": False},
    "max_iter": {"type": "integer", "required": False},
}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}
_FIELDS = ["coef", "se", "z", "p", "log_p", "ci_low", "ci_high", "exp_coef"]


# Use the same correctly rounded transcendental functions on both runtime targets.
_MATH = Context(prec=32)


def exp(x):
    if x < -750.:
        return 0.
    return float(_MATH.exp(Decimal(x)))


def log(x):
    return float(_MATH.ln(Decimal(x)))


def _square(x):
    return x * x


def _design(columns, predictors, category):
    if category and category not in predictors:
        raise ValueError("Choose a predictor as the categorical column")
    y = columns[0]
    terms, x, levels = ["Intercept"], [[1.] * len(y)], []
    for name, col in zip(predictors, columns[1:], strict=True):
        if name != category:
            terms.append(name)
            x.append(col)
            continue
        if any(abs(v) >= 2**53 or v != int(v) for v in col):
            raise ValueError("Require integer category codes below 2^53 in magnitude")
        levels = sorted({int(v) for v in col})
        if len(levels) < 2:
            raise ValueError("Require at least two observed levels after filtering")
        if len(terms) + len(levels) - 1 > 64:
            raise ValueError("Support at most 64 regression terms including the intercept")
        for level in levels[1:]:
            terms.append(f"{name}[{level}]")
            x.append([float(v == level) for v in col])
    if len(terms) > 64:
        raise ValueError("Support at most 64 regression terms including the intercept")
    if len(set(terms)) != len(terms):
        raise ValueError("Conflicting term names")
    if len(y) <= len(terms) + 1:
        raise ValueError("Insufficient residual degrees of freedom")
    # The rows of convert map fitted coefficients and their covariance back to input units.
    convert = [[0.] * len(x) for _ in x]
    convert[0][0] = 1.
    for j in range(1, len(x)):
        mean = fsum(x[j]) / len(y)
        scale = max(abs(v - mean) for v in x[j])
        if not isfinite(scale) or scale <= 1e-12 * abs(mean):
            raise ValueError("Constant or ill-conditioned predictor")
        x[j] = [(v - mean) / scale for v in x[j]]
        convert[0][j], convert[j][j] = -mean / scale, 1. / scale
    return terms, levels, x, convert


def _dot(left, right):
    return fsum(a * b for a, b in zip(left, right, strict=True))


def _factor(matrix):
    # Cholesky of the information matrix. Never continue with an unidentified coefficient.
    lower = []
    for i, row in enumerate(matrix):
        result = []
        for j, previous in enumerate(lower):
            result.append((row[j] - _dot(result, previous[:-1])) / previous[-1])
        pivot = row[i] - _dot(result, result)
        if not isfinite(pivot) or pivot <= 1e-12 * max(row[i], matrix[0][0]):
            raise ValueError("Rank deficient or ill-conditioned information matrix")
        lower.append(result + [sqrt(pivot)])
    return lower


def _forward(lower, vector):
    out = []
    for row, value in zip(lower, vector, strict=True):
        out.append((value - _dot(row[:-1], out)) / row[-1])
    return out


def _solve(lower, vector):
    answer = _forward(lower, vector)
    for j in reversed(range(len(answer))):
        value = fsum(lower[i][j] * answer[i] for i in range(j + 1, len(answer)))
        answer[j] = (answer[j] - value) / lower[j][j]
    return answer


def _fit(x, y, limit):
    center = fsum(y) / len(y)
    if center <= 0 or min(y) == max(y):
        raise ValueError("Require a nonconstant response with positive mean")
    beta = [log(center)] + [0.] * (len(x) - 1)
    log_size = 0.
    for iteration in range(1, limit + 1):
        mu = [exp(_dot(beta, row)) for row in zip(*x, strict=True)]
        if not all(isfinite(m) and m > 0 for m in mu):
            raise ValueError("Fitted mean outside the numerical range")
        scores, weights, extra = _working(y, mu, log_size)
        info = [[fsum(a * b * w for a, b, w in zip(col, other, weights, strict=True))
                 for other in x[:j + 1]] for j, col in enumerate(x)]
        lower = _factor(info)
        change = _solve(lower, [_dot(col, scores) for col in x])
        movement = max(abs(_dot(change, row)) for row in zip(*x, strict=True))
        if not isfinite(movement):
            raise ValueError("Nonfinite update")
        if max(movement, abs(extra)) < 1e-11:
            scale, joint = _inference(y, mu, x, log_size)
            if not isfinite(scale) or scale <= 0:
                raise ValueError("Nonpositive or nonfinite dispersion")
            if joint is not None:
                lower = _factor(info + [joint])
            return beta, lower, scale, iteration
        factor = 1 / max(1., movement)
        beta = [a + factor * b for a, b in zip(beta, change, strict=True)]
        log_size += extra
    raise ValueError("Regression did not converge within max_iter")


def _tails(z):
    a = abs(z)
    if a < 2:
        # Central integral by its positive series after factoring out the normal density.
        terms = [a]
        for odd in range(3, 55, 2):
            terms.append(terms[-1] * a * a / odd)
        p = 1 - sqrt(2 / pi) * exp(-0.5 * a * a) * fsum(terms)
        return p, log(p)
    # Laplace continued fraction for the normal Mills ratio. Keep the log before conversion.
    rest = 0.
    for j in range(160, 0, -1):
        rest = j / (a + rest)
    log_p = -0.5 * a * a + 0.5 * log(2 / pi) - log(a + rest)
    return exp(log_p) or None, log_p


def _cutoff(confidence):
    target = 1 - confidence
    low, high = 0., 10.
    for _ in range(60):
        mid = (low + high) / 2
        if _tails(mid)[0] > target:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def _results(beta, lower, convert, dispersion, confidence):
    cutoff = _cutoff(confidence)
    rows = []
    for contrasts in convert:
        coef = _dot(contrasts, beta)
        vector = _forward(lower, contrasts + [0.] * (len(lower) - len(beta)))
        variance = _dot(vector, vector)
        se = sqrt(variance if FAMILY == "negative_binomial" else variance * dispersion)
        z = coef / se
        p, log_p = _tails(z)
        row = [coef, se, z, p, log_p, coef - cutoff * se, coef + cutoff * se, exp(coef)]
        if row[-1] == 0 or any(v is not None and not isfinite(v) for v in row):
            raise ValueError("Coefficient table outside the numerical range")
        rows.append(row)
    return rows


def run(inputs, params):
    required = {k for k, v in PARAMETERS.items() if v["required"]}
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or not required <= params.keys() <= PARAMETERS.keys() or any(not _text(params[k]) for k in required)):
        raise ValueError("Supply the Form, sample_key, response and output_key")
    key, response = params["output_key"], params["response"]
    reserved = _CONFLICTS | {"missing_code", "encoders", "spot", "row", "col", "x", "y", "total"}
    if key in reserved or key in _FIELDS or key.strip() != key or any(c in key for c in "\r\n\0"):
        raise ValueError("Choose a non-reserved output annotation")
    category = params.get("categorical", "")
    limit = params.get("max_iter", 200)
    confidence = params.get("confidence", 0.95)
    if type(category) is not str or (category and not category.strip()):
        raise ValueError("Use a categorical predictor name or leave it empty")
    if type(limit) is not int or limit <= 0:
        raise ValueError("Require a positive integer max_iter")
    if not _number(confidence) or not 0 < confidence < 1 or not 0.5 < 0.5 + confidence / 2 < 1:
        raise ValueError("Choose confidence strictly between zero and one")
    form = inputs["form"]
    columns, predictors, _, ids, omitted = _table(form, params["sample_key"], response)
    pos = form["labels"]["feature"][response]
    original = form["data"][pos] if form["dims"][0] == "feature" else [r[pos] for r in form["data"]]
    # An invalid observed response cannot disappear behind a missing covariate.
    for value in original:
        if value is None:
            continue
        if FAMILY in ("poisson", "negative_binomial"):
            if not 0 <= value < 2**53 or value != int(value):
                raise ValueError("Require nonnegative integer counts below 2^53")
        elif value <= 0:
            raise ValueError("Require strictly positive responses")
    try:
        terms, levels, x, convert = _design(columns, predictors, category)
        beta, lower, dispersion, iterations = _fit(x, columns[0], limit)
        rows = _results(beta, lower, convert, dispersion, confidence)
    except ArithmeticError as exc:
        raise ValueError("Regression outside the numerical range") from exc
    labels = dict(sample={name: i for i, name in enumerate(terms)},
                  feature={name: i for i, name in enumerate(_FIELDS)})
    result = dict(dims=["sample", "feature"], data=rows, labels=labels,
                  axis_info={"sample": [key]}, info={"missing_code": None, key: terms})
    log_data = dict(family=FAMILY, link="log", parameters=params, terms=terms, levels=levels, predictors=predictors,
                    converged=True, iterations=iterations, max_iter=limit, confidence=confidence,
                    n=len(ids), included_ids=ids, excluded_ids=omitted, dispersion=dispersion,
                    p_underflow=[term for term, row in zip(terms, rows, strict=True) if row[3] is None])
    return dict(form=result, summary=log_data)

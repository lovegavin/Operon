FAMILY = "negative_binomial"


def _psi_pair(x):
    # Digamma and trigamma tails for x >= 16.
    t = 1 / x
    z = t * t
    first = log(x) - t / 2
    second = t + z / 2
    power = z
    for j, number in enumerate((1 / 6, -1 / 30, 1 / 42, -1 / 30, 5 / 66, -691 / 2730, 7 / 6), 1):
        first -= number * power / (2 * j)
        second += number * power * t
        power *= z
    return first, second


def _sums(k, value):
    # Differences of psi and its derivative. Bound the work even for large counts.
    n = int(value)
    length = min(n, 16)
    terms = [1 / (k + i) for i in range(length)]
    first, second = fsum(terms), _dot(terms, terms)
    if n > length:
        a, b = _psi_pair(k + length)
        c, d = _psi_pair(k + n)
        first += c - a
        second += b - d
    return first, second


def _log1p(value):
    return float(_MATH.ln(_MATH.add(1, Decimal(value))))


def _size(y, mu, k):
    sums = {v: _sums(k, v) for v in set(y)}
    score = fsum(sums[v][0] - _log1p(m / k) + (m - v) / (k + m) for v, m in zip(y, mu, strict=True))
    info = fsum(sums[v][1] - m / (k * (k + m)) + (m - v) / _square(k + m)
                for v, m in zip(y, mu, strict=True))
    return k * score, k * (k * info - score)


def _working(y, mu, log_size):
    k = exp(log_size)
    if not 1e-7 < k < 1e6:
        raise ValueError("NB2 dispersion at boundary or not identifiable")
    scores = [(v - m) * k / (k + m) for v, m in zip(y, mu, strict=True)]
    weights = [(v + k) * m * k / _square(k + m) for v, m in zip(y, mu, strict=True)]
    score, info = _size(y, mu, k)
    step = score / info if info > 0 else (1 if score > 0 else -1)
    return scores, weights, max(-1., min(1., step))


def _inference(y, mu, x, log_size):
    # Retain the observed cross-information between coefficients and log(size).
    k = exp(log_size)
    _, info = _size(y, mu, k)
    cross = [(m - v) * m * k / _square(k + m) for v, m in zip(y, mu, strict=True)]
    return 1 / k, [_dot(col, cross) for col in x] + [info]

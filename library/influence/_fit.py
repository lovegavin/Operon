def _dot(a, b):
    return fsum(x * y for x, y in zip(a, b, strict=True))


def _center(vector):
    origin = vector[0]
    offsets = [v - origin for v in vector]
    avg = fsum(offsets) / len(offsets)
    centered = [v - avg for v in offsets]
    scale = max(map(abs, centered))
    if not isfinite(scale) or not isfinite(origin + avg):
        raise ValueError("Regression outside the numerical range")
    return origin + avg, scale, [v / scale for v in centered] if scale else centered


def _decompose(x):
    # Reorthogonalize scaled predictor columns. Keep R for deletion effects on the original coefficients.
    n = len(x[0])
    basis = [[1 / sqrt(n)] * n]
    r = [[0.] * (len(x) + 1) for _ in range(len(x) + 1)]
    r[0][0] = sqrt(n)
    scales = []
    for j, predictor in enumerate(x, start=1):
        mean, scale, vector = _center(predictor)
        scales.append((mean, scale))
        for _ in range(2):
            for k, q in enumerate(basis):
                projection = _dot(vector, q)
                r[k][j] += projection
                vector = [v - projection * z for v, z in zip(vector, q, strict=True)]
        norm = sqrt(_dot(vector, vector))
        if norm <= 1e-10 * sqrt(n):
            raise ValueError("Rank deficient or ill-conditioned design")
        r[j][j] = norm
        basis.append([v / norm for v in vector])
    return basis, r, scales


def _fit(columns, *, design_only=False, predictive=False, internal=False):
    y, *x = columns
    n, p = len(y), len(columns)
    q, r, scales = _decompose(x)
    leverage = [fsum(v * v for v in row) for row in zip(*q, strict=True)]
    if design_only:
        return leverage
    if min(leverage) <= 0 or max(leverage) >= 1 - 1e-12:
        raise ValueError("Cannot delete a point with unit leverage")
    _, size, normalized = _center(y)
    fitted = [_dot(normalized, z) for z in q]
    residual = [v - _dot(fitted, row) for v, row in zip(normalized, zip(*q, strict=True), strict=True)]
    if predictive:
        return [v / (1 - h) * size for v, h in zip(residual, leverage, strict=True)]
    sse = _dot(residual, residual)
    if sse <= 1e-24 * n:
        raise ValueError("Zero or numerically negligible residual variance")
    mse = sse / (n - p)
    if internal:
        return leverage, residual, mse
    external = []
    for e, h in zip(residual, leverage, strict=True):
        deleted = sse - e * e / (1 - h)
        if deleted <= 1e-12 * sse:
            raise ValueError("Insufficient residual variance after deleting one observation")
        external.append(deleted / (n - p - 1))
    return leverage, residual, mse, external, q, r, scales


def _single(label, values):
    return [label], [[v] for v in values], False

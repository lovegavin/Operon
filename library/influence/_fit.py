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

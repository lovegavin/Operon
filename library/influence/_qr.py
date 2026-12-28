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

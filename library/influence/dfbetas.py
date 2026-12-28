def calculate(columns, predictors):
    h, e, _, deleted, q, r, scales = _fit(columns)
    # Row j of the pseudoinverse is the change in beta[j] per unit response.
    p, n = len(r), len(h)
    inverse = [None] * p
    for j in range(p - 1, -1, -1):
        inverse[j] = [(q[j][i] - fsum(r[j][k] * inverse[k][i] for k in range(j + 1, p))) / r[j][j]
                      for i in range(n)]
    intercept = [inverse[0][i] - fsum((mean / scale) * inverse[j][i]
                                     for j, (mean, scale) in enumerate(scales, 1)) for i in range(n)]
    # Positive slope rescalings cancel when standardized by their norm.
    weights = []
    for row in [intercept, *inverse[1:]]:
        norm = sqrt(_dot(row, row))
        if not isfinite(norm) or not norm:
            raise ValueError("Invalid coefficient scale")
        weights.append([v / norm for v in row])
    rows = [[col[i] * e[i] / ((1 - h[i]) * sqrt(deleted[i])) for col in weights] for i in range(n)]
    return ["intercept", *["slope." + v for v in predictors]], rows, False

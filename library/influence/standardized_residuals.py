def calculate(columns, predictors):
    h, e, mse = _fit(columns, internal=True)
    return _single("standardized_residual", (a / sqrt(mse * (1 - b)) for a, b in zip(e, h, strict=True)))

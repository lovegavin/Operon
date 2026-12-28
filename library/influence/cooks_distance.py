def calculate(columns, predictors):
    h, e, mse = _fit(columns, internal=True)
    return _single("cooks_distance", (a * a * b / (len(columns) * mse * (1 - b)**2) for a, b in zip(e, h, strict=True)))

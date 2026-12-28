def calculate(columns, predictors):
    h, e, _, deleted, *_ = _fit(columns)
    return _single("dffits", (a * sqrt(b / s) / (1 - b) for a, b, s in zip(e, h, deleted, strict=True)))

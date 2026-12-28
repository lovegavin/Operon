def calculate(columns, predictors):
    h, _, mse, deleted, *_ = _fit(columns)
    return _single("covratio", ((s / mse)**len(columns) / (1 - v) for v, s in zip(h, deleted, strict=True)))

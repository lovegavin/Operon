def calculate(columns, predictors):
    return _single("leverage", _fit(columns, design_only=True))

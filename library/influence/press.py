def calculate(columns, predictors):
    errors = _fit(columns, predictive=True)
    press = _dot(errors, errors)
    if press == 0 and any(errors):
        raise ValueError("PRESS below the numerical range")
    return ["press", "press_rmse", "n", "p"], [[press, sqrt(press / len(errors)), len(errors), len(columns)]], True

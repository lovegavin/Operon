PARAMETERS = {"response": {"type": "string", "required": True}, "sample_key": {"type": "string", "required": True},
              "power": {"type": "integer", "required": True}}


def calculate(x, target, fitted, residual, params):
    power = params["power"]
    if type(power) is not int or power not in (2, 3):
        raise ValueError("Select RESET power 2 or 3")
    # With an intercept and the original columns, shifting and scaling preserves the nested model.
    _, size, values = _center(fitted)
    if size <= 1e-12:
        raise ValueError("RESET requires nonconstant fitted values")
    squares = [v * v for v in values]
    extra = [squares]
    if power == 3:
        extra.append([v * square for v, square in zip(values, squares, strict=True)])
    return _test(target, x, extra, lm=False)

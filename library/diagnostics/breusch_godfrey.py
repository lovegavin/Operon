PARAMETERS = {"response": {"type": "string", "required": True}, "sample_key": {"type": "string", "required": True},
              "lags": {"type": "integer", "required": True}}


def calculate(x, target, fitted, residual, params):
    lags = params["lags"]
    if type(lags) is not int or not 1 <= lags < len(residual) - len(x) - 1:
        raise ValueError("Require positive integer lags below the residual degrees of freedom")
    shifted = [[0.] * k + residual[:-k] for k in range(1, lags + 1)]
    return _test(residual, x, shifted, lm=True)

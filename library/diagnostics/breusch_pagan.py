PARAMETERS = {"response": {"type": "string", "required": True}, "sample_key": {"type": "string", "required": True}}


def calculate(x, target, fitted, residual, params):
    return _test([e * e for e in residual], [], x, lm=True)

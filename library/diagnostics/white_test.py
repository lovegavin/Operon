PARAMETERS = {"response": {"type": "string", "required": True}, "sample_key": {"type": "string", "required": True}}


def calculate(x, target, fitted, residual, params):
    k = len(x)
    if (k + 1) * (k + 2) // 2 >= len(residual):
        raise ValueError("Insufficient residual degrees of freedom for White's test")
    columns = [_center(col)[2] for col in x]
    products = [[a * b for a, b in zip(left, right, strict=True)]
                for j, left in enumerate(columns) for right in columns[j:]]
    return _test([e * e for e in residual], [], columns + products, lm=True)

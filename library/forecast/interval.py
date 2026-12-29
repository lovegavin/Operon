FIELDS = ["observed", "prediction", "lower_limit", "upper_limit", "width", "covered"]


def _validate(y, prediction):
    if y is not None and not isfinite(prediction - y):
        raise ValueError("Residual outside the numeric range")


def _predict(y, prediction, q):
    covered = None if y is None else int(abs(prediction - y) <= q)
    return [y, prediction, prediction - q, prediction + q, 2 * q, covered]

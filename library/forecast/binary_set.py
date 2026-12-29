FIELDS = ["observed", "probability", "threshold", "include_0", "include_1", "set_size", "covered"]


def _validate(y, prediction):
    if y not in (None, 0, 1) or not 0 <= prediction <= 1:
        raise ValueError("Require binary labels and class 1 probabilities in [0, 1]")


def _predict(y, prediction, q):
    members = [int(prediction <= q), int(1 - prediction <= q)]
    covered = None if y is None else members[int(y)]
    return [y, prediction, 1 - q, *members, sum(members), covered]

from fractions import Fraction
from math import ceil


INPUTS = {"form": "form"}
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "response": {"type": "string", "required": True},
    "prediction": {"type": "string", "required": True},
    "phase": {"type": "string", "required": True},
    "alpha": {"type": "number", "required": True},
}


def _compute(tables, params):
    alpha = params["alpha"]
    if not 0 < alpha < 1:
        raise ValueError("Require 0 < alpha < 1")
    table = tables["form"]
    samples = _select(table, params["response"], params["prediction"], params["phase"])
    calibration, scores, test = [], [], []
    for i, (y, prediction, phase) in enumerate(samples):
        if phase not in (0, 1):
            raise ValueError("Use phase 0 for calibration and 1 for prediction")
        if prediction is None or phase == 0 and y is None:
            raise ValueError("Require all predictions and calibration responses")
        _validate(y, prediction)
        if phase == 1:
            test.append(i)
        else:
            calibration.append(table[2][i])
            scores.append(abs(prediction - y))
    if len(scores) < 2 or not test:
        raise ValueError("Require at least two calibration rows and one test row")
    # Interpret the supplied decimal level exactly at an integer rank boundary.
    rank = ceil((len(scores) + 1) * (1 - Fraction(str(alpha))))
    if rank > len(scores):
        raise ValueError("No finite empirical cutoff at this alpha. Add calibration rows or increase alpha.")
    if not all(isfinite(v) for v in scores):
        raise ValueError("Calibration score outside the numeric range")
    q = sorted(scores)[rank - 1]
    rows = [_predict(samples[i][0], samples[i][1], q) for i in test]
    return test, rows, dict(calibration_ids=calibration, rank=rank, cutoff=q)

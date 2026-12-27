INPUTS = {"labels": "form", "scores": "form"}
SCORE_COLUMNS = (("scores", "score_label"),)
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "target_label": {"type": "string", "required": True},
    "positive_label": {"type": "string", "required": True},
    "score_label": {"type": "string", "required": True},
}


def calculate(y, a, params):
    m = sum(y)
    rows = [[1., 0., None]]
    ap = 0.
    previous = 0
    for threshold, tp, fp in _points(y, a):
        precision = tp / (tp + fp)
        rows.append([precision, tp/m, threshold])
        ap += (tp-previous) * precision / m
        previous = tp
    rows.reverse()
    return ["precision", "recall", "threshold"], rows, dict(average_precision=ap, null_threshold="endpoint")

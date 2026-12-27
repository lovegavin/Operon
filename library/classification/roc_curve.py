INPUTS = {"labels": "form", "scores": "form"}
SCORE_COLUMNS = (("scores", "score_label"),)
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "target_label": {"type": "string", "required": True},
    "positive_label": {"type": "string", "required": True},
    "score_label": {"type": "string", "required": True},
}


def calculate(y, a, params):
    m, n = sum(y), len(y) - sum(y)
    rows = [[0., 0., None]]
    rows.extend([fp/n, tp/m, t] for t, tp, fp in _points(y, a))
    return ["fpr", "tpr", "threshold"], rows, dict(null_threshold="above_all_scores")

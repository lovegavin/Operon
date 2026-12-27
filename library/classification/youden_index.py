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
    best = tp = fp = 0
    threshold = None
    for t, hits, false_alarms in _points(y, a):
        # Compare exact numerators so a tie always keeps the highest threshold.
        numerator = hits*n - false_alarms*m
        if numerator > best:
            best, threshold, tp, fp = numerator, t, hits, false_alarms
    names = ["threshold", "sensitivity", "specificity", "youden_index", "n_pos", "n_neg"]
    row = [threshold, tp/m, (n-fp)/n, best/(m*n), m, n]
    return names, [row], dict(null_threshold="above_all_scores")

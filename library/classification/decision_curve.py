from bisect import bisect_left


INPUTS = {"labels": "form"}
SCORE_COLUMNS = (("labels", "score_label"),)
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "target_label": {"type": "string", "required": True},
    "positive_label": {"type": "string", "required": True},
    "score_label": {"type": "string", "required": True},
    "thresholds": {"type": "string", "required": True},
}


def calculate(y, a, params):
    if params["score_label"] == params["target_label"] or any(not 0 <= v <= 1 for v in a):
        raise ValueError("Select a distinct column of probabilities in [0, 1]")
    thresholds = sorted(float(v) for v in params["thresholds"].split(","))
    if (len(set(thresholds)) != len(thresholds) or len(thresholds) < 2
            or not all(0 < v < 1 for v in thresholds)):
        raise ValueError("Select at least two distinct thresholds strictly between zero and one")
    pos = sorted(s for s, v in zip(a, y, strict=True) if v)
    neg = sorted(s for s, v in zip(a, y, strict=True) if not v)
    rows = []
    for t in thresholds:
        tp, fp = len(pos)-bisect_left(pos, t), len(neg)-bisect_left(neg, t)
        odds = t/(1-t)
        rows.append([t, (tp-fp*odds)/len(y), (len(pos)-len(neg)*odds)/len(y), 0., tp+fp, tp, fp])
    names = ["threshold", "net_benefit", "treat_all", "treat_none", "n_treat", "true_positive", "false_positive"]
    return names, rows, dict(prevalence=len(pos)/len(y))

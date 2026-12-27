from math import fsum, sqrt


INPUTS = {"labels": "form", "scores": "form"}
SCORE_COLUMNS = (("scores", "score_label"),)
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "target_label": {"type": "string", "required": True},
    "positive_label": {"type": "string", "required": True},
    "score_label": {"type": "string", "required": True},
    "threshold": {"type": "number", "required": True},
}


def calculate(y, a, params):
    m, n = sum(y), len(y) - sum(y)
    tp = fp = hits = alarms = area = 0
    terms = []
    for threshold, p, q in _points(y, a):
        if threshold >= params["threshold"]:
            tp, fp = p, q
        area += (hits+p) * (q-alarms)
        terms.append((p-hits) * p / (p+q))
        hits, alarms = p, q
    tn, fn = n-fp, m-tp
    denom = sqrt((tp+fp) * (tn+fn) * m * n)
    names = ["ROCAUC", "average_precision", "accuracy", "F1", "MCC", "n"]
    row = [area / (2*m*n), fsum(terms)/m, (tp+tn)/len(y), 2*tp/(m+tp+fp),
           (tp*tn-fp*fn)/denom if denom else 0., len(y)]
    return names, [row], dict(tp=tp, fp=fp, tn=tn, fn=fn)

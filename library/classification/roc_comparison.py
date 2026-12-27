INPUTS = {"labels": "form", "scores": "form", "scores_b": "form"}
SCORE_COLUMNS = (("scores", "score_label"), ("scores_b", "score_b"))
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "target_label": {"type": "string", "required": True},
    "positive_label": {"type": "string", "required": True},
    "score_label": {"type": "string", "required": True},
    "score_b": {"type": "string", "required": True},
    "confidence": {"type": "number", "required": True},
}


def calculate(y, a, b, params):
    return _delong(y, a, b, params["confidence"])

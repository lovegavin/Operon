INPUTS = {"labels": "form", "scores": "form"}
SCORE_COLUMNS = (("scores", "score_label"),)
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "target_label": {"type": "string", "required": True},
    "positive_label": {"type": "string", "required": True},
    "score_label": {"type": "string", "required": True},
    "confidence": {"type": "number", "required": True},
}


def calculate(y, a, params):
    return _delong(y, a, None, params["confidence"])

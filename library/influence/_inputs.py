"""Single-matrix OLS diagnostics under docs/protocol/{operator,form-info}.md."""

from math import fsum, isfinite, sqrt


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {"response": {"type": "string", "required": True}, "sample_key": {"type": "string", "required": True}}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}

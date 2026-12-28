PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "column": {"type": "string", "required": False},
    "confirm_raw": {"type": "boolean", "required": True},
    "lambda": {"type": "number", "required": False},
}


def run(inputs, params):
    form, rows, column, values, _ = _family(inputs, params)
    threshold = params.get("lambda", 0.5)
    if type(threshold) not in (int, float) or not 0 <= threshold < 1:
        raise ValueError("Require 0 <= lambda < 1")
    tail = sum(v >= threshold for v in values)
    if not tail:
        raise ValueError("No p-value reaches lambda. Cannot estimate a positive null proportion")
    pi0 = min(1.0, (tail/len(values))/(1-threshold))
    q = [pi0*v for v in _step_up(values, 1.0)]
    if any(x and not y for x, y in zip(values, q, strict=True)):
        raise ValueError("Positive q-value underflows binary64")
    out = [list(r) + [v] for r, v in zip(rows, q, strict=True)]
    result = _result(form, ["qvalue"], out, "probability.storey_qvalue", append=True)
    summary = {"column": column, "tests": len(values), "lambda": threshold, "tail": tail, "pi0": pi0}
    return dict(form=result, summary=summary)

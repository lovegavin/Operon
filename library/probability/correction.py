from math import fsum


PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "column": {"type": "string", "required": False},
    "confirm_raw": {"type": "boolean", "required": True},
    "method": {"type": "string", "required": True},
    "alpha": {"type": "number", "required": False},
    "missing": {"type": "string", "required": False},
}


def _adjust(values, method):
    n = len(values)
    if method == "bonferroni":
        return [min(x*n, 1.0) for x in values]
    if method == "holm":
        adjusted = [0.0]*n
        lower = 0.0
        for j, i in enumerate(sorted(range(n), key=values.__getitem__)):
            lower = max(lower, values[i]*(n-j))
            adjusted[i] = min(lower, 1.0)
        return adjusted
    if method in ("bh", "by"):
        return _step_up(values, 1.0 if method == "bh" else fsum(1/i for i in range(1, n+1)))
    raise ValueError("Choose bh, by, holm or bonferroni")


def run(inputs, params):
    missing = params.get("missing", "reject") if isinstance(params, dict) else None
    if missing not in ("reject", "omit"):
        raise ValueError("Choose reject or omit for missing probabilities")
    form, rows, column, values, indices = _family(inputs, params, omit=missing == "omit")
    alpha, method = params.get("alpha", 0.05), params["method"]
    if type(alpha) not in (int, float) or not 0 < alpha < 1:
        raise ValueError("Require 0 < alpha < 1")
    adjusted = _adjust(values, method)
    out = [list(row) + [None, None] for row in rows]
    for i, value in zip(indices, adjusted, strict=True):
        out[i][-2:] = [value, int(value < alpha)]
    result = _result(form, ["adjusted_p", "significant"], out, "probability.correction", append=True)
    return dict(form=result, summary=dict(method=method, column=column, alpha=alpha, tests=len(values),
                                         omitted=len(rows)-len(values), significant=sum(q < alpha for q in adjusted)))

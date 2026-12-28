"""Complete-case OLS regression tests under docs/protocol/{operator,form-info}.md."""

from math import fsum, isfinite, sqrt


INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
_CONFLICTS = {"representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _project(y, predictors):
    basis, _, _ = _decompose(predictors)
    coefficients = [_dot(y, q) for q in basis]
    fitted = [_dot(coefficients, row) for row in zip(*basis, strict=True)]
    residual = [v - z for v, z in zip(y, fitted, strict=True)]
    sse = _dot(residual, residual)
    if not isfinite(sse) or sse <= 1e-24 * len(y):
        raise ValueError("Zero or numerically negligible residual variance")
    return fitted, residual, sse, coefficients


def _test(target, base, added, *, lm):
    n, df1 = len(target), len(added)
    df2 = n - 1 - len(base) - df1
    if df2 <= 0:
        raise ValueError("Insufficient residual degrees of freedom for the auxiliary model")
    _, scale, normalized = _center(target)
    if scale <= 1e-12 * max(map(abs, target)):
        raise ValueError("Constant diagnostic target or negligible variation")
    _, _, sse, coefficients = _project(normalized, base + added)
    # Compare nested regressions using just the extra orthogonal projections.
    explained = _dot(coefficients[-df1:], coefficients[-df1:])
    f = explained * df2 / (df1 * sse)
    fp = _f_tails(f, df1, df2)[1]
    values = dict(f_statistic=f, f_p=fp, df_num=df1, df_denom=df2, n=n)
    if lm:
        statistic = n * (explained / (explained + sse))
        values.update(lm_statistic=statistic, lm_p=_chi_tail(statistic, df1))
    if not all(map(isfinite, values.values())) or not (0 <= fp <= 1 and 0 <= values.get("lm_p", 1) <= 1):
        raise ValueError("Invalid regression statistic or probability")
    return values


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or params.keys() != PARAMETERS.keys() or not _text(params["response"]) or not _text(params["sample_key"])):
        raise ValueError("Require one Form, a response, a sample key and the declared test parameters")
    response = params["response"]
    columns, predictors, _, ids, omitted = _table(inputs["form"], params["sample_key"], response)
    y, *x = columns
    try:
        _, _, target = _center(y)
        fitted, residual, _, _ = _project(target, x)
        values = calculate(x, target, fitted, residual, params)
    except (ZeroDivisionError, OverflowError) as exc:
        raise ValueError("Regression outside the numerical range") from exc
    labels = {"sample": {"fit": 0}, "feature": {key: i for i, key in enumerate(values)}}
    result = dict(data=[list(values.values())], dims=["sample", "feature"], labels=labels,
                  axis_info={}, info={"missing_code": None})
    summary = dict(n=len(ids), predictors=predictors, parameters=params, included_ids=ids, excluded_ids=omitted)
    return {"form": result, "summary": summary}

import csv
from decimal import Decimal, localcontext


PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "columns": {"type": "string", "required": True},
    "confirm_independent": {"type": "boolean", "required": True},
}


def _combine(values):
    if any(v is None or not 0 < v <= 1 for v in values):
        raise ValueError("Fisher requires each selected p-value in (0, 1]")
    # For 2k degrees of freedom the upper tail is a finite Poisson sum.
    with localcontext() as ctx:
        ctx.prec = 42
        half = -sum(Decimal(v).ln() for v in values)
        term = total = Decimal(1)
        for j in range(1, len(values)):
            term *= half/j
            total += term
        p = float((-half).exp()*total)
        if not p:
            raise ValueError("Combined probability underflows binary64")
        return [float(2*half) if half else 0.0, p]


def run(inputs, params):
    form, rows, fields = _table(inputs, params, "confirm_independent")
    if form["info"].get("representation", "pvalue") != "pvalue":
        raise ValueError("Conflicting representation for independent tests")
    try:
        columns = next(csv.reader([params["columns"]], skipinitialspace=True, strict=True))
    except csv.Error as error:
        raise ValueError("Supply a CSV list of p-value columns") from error
    if len(columns) < 2 or len(set(columns)) != len(columns) or not set(columns) <= fields.keys():
        raise ValueError("Select at least two distinct p-value columns by name")
    indices = [fields[k] for k in columns]
    out = [_combine([r[i] for i in indices]) for r in rows]
    result = _result(form, ["chi2", "p"], out, "probability.fisher_combined", append=False)
    return dict(form=result, summary=dict(columns=columns, tests=len(out), df=2*len(columns)))

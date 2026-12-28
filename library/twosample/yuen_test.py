PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "first": {"type": "string", "required": True},
    "alternative": {"type": "string", "required": True},
    "trim": {"type": "number", "required": True},
}
DESIGN = "independent"
METHOD = "yuen_test"
STATISTIC = "t"
MIN_GROUPS = 2


def _trimmed(values, trim):
    ordered = sorted(values)
    cut = int(len(values) * trim)
    kept = ordered[cut:len(values)-cut]
    h = len(kept)
    if h < 2:
        raise ValueError("Retain at least two observations per group after trimming")
    # Winsorize at the retained order statistics, never at interpolated quantiles.
    origin = kept[h // 2]
    residuals = [v - origin for v in kept]
    total = fsum(residuals)
    low, high = residuals[0], residuals[-1]
    center = fsum((total, cut * low, cut * high)) / len(values)
    ss = fsum((x-center)**2 for x in residuals) + cut * ((low-center)**2 + (high-center)**2)
    return origin, total/h, ss/(h*(h-1)), h


def calculate(groups, params):
    trim = params["trim"]
    if not _number(trim) or not 0 <= trim < 0.5:
        raise ValueError("Use a trimming proportion from zero up to but excluding 0.5")
    a, da, va, na = _trimmed(groups[0], trim)
    b, db, vb, nb = _trimmed(groups[1], trim)
    variance = va + vb
    if not isfinite(variance) or variance <= 0:
        raise ValueError("Require a positive finite variance for the trimmed difference")
    df = 1 / ((va/variance)**2/(na-1) + (vb/variance)**2/(nb-1))
    t = fsum((a-b, da, -db)) / sqrt(variance)
    return _student(t, df, params["alternative"])

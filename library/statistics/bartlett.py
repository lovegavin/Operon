PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "bartlett"
STATISTIC = "T"
MIN_GROUPS = 2


def calculate(groups, params):
    degrees = [len(g)-1 for g in groups]
    variances = [_variance(g) for g in groups]
    total, df = sum(degrees), len(groups)-1
    pooled = fsum(d*v for d, v in zip(degrees, variances, strict=True)) / total
    ratio = fsum(d*_log(pooled/v) for d, v in zip(degrees, variances, strict=True))
    correction = 1 + (fsum(1/d for d in degrees) - 1/total)/(3*df)
    value = max(0.0, ratio/correction)
    return value, _chi_tail(value, df)

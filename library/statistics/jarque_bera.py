PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
}
DESIGN = "one_sample"
METHOD = "jarque_bera"
STATISTIC = "JB"


def calculate(groups, params):
    n, skewness, kurtosis = _moments(groups[0], 2001)
    excess = kurtosis - 3
    value = n * (skewness*skewness + excess*excess/4) / 6
    return value, _chi_tail(value, 2)

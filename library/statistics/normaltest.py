PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
}
DESIGN = "one_sample"
METHOD = "normaltest"
STATISTIC = "K2"


def calculate(groups, params):
    n, skewness, kurtosis = _moments(groups[0], 21)
    s, k = _skew_z(n, skewness), _kurtosis_z(n, kurtosis)
    value = s*s + k*k
    return value, _chi_tail(value, 2)

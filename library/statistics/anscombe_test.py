PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "alternative": {"type": "string", "required": True},
}
DESIGN = "one_sample"
METHOD = "anscombe_test"
STATISTIC = "z"


def calculate(groups, params):
    n, _, kurtosis = _moments(groups[0], 21)
    z = _kurtosis_z(n, kurtosis)
    return z, _normal_tail(z, params["alternative"])

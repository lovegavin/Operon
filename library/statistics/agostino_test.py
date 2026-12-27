PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "alternative": {"type": "string", "required": True},
}
DESIGN = "one_sample"
METHOD = "agostino_test"
STATISTIC = "z"


def calculate(groups, params):
    n, skewness, _ = _moments(groups[0], 8)
    z = _skew_z(n, skewness)
    return z, _normal_tail(z, params["alternative"])

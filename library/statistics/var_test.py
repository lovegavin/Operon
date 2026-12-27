PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "first": {"type": "string", "required": True},
    "alternative": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "var_test"
STATISTIC = "F"
MIN_GROUPS = 2


def calculate(groups, params):
    a, b = groups
    ratio = _variance(a)/_variance(b)
    lower, upper = _f_tails(ratio, len(a)-1, len(b)-1)
    return ratio, _tail(lower, upper, params["alternative"])

PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "first": {"type": "string", "required": True},
    "equal_var": {"type": "boolean", "required": True},
    "alternative": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "ttest_independent"
STATISTIC = "t"
MIN_GROUPS = 2


def calculate(groups, params):
    a, b = groups
    n, m = len(a), len(b)
    aa, bb = _variance(a), _variance(b)
    if type(params["equal_var"]) is not bool:
        raise ValueError("Confirm whether variances are pooled")
    if params["equal_var"]:
        df = n + m - 2
        variance = ((n-1)*aa + (m-1)*bb) / df * (1/n + 1/m)
    else:
        variance = aa/n + bb/m
        df = 1 / ((aa/n/variance)**2/(n-1) + (bb/m/variance)**2/(m-1))
    origin = a[0]
    diff = fsum(v-origin for v in a)/n - fsum(v-origin for v in b)/m
    return _student(diff / sqrt(variance), df, params["alternative"])

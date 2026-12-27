PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "pair_key": {"type": "string", "required": True},
    "first": {"type": "string", "required": True},
    "alternative": {"type": "string", "required": True},
}
DESIGN = "paired"
METHOD = "ttest_paired"
STATISTIC = "t"
MIN_GROUPS = 2


def calculate(groups, params):
    differences = [x-y for x, y in zip(*groups, strict=True)]
    n = len(differences)
    t = fsum(differences) / n / sqrt(_variance(differences) / n)
    return _student(t, n-1, params["alternative"])

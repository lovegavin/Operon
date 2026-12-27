PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "anova"
STATISTIC = "F"
MIN_GROUPS = 2


def calculate(groups, params):
    return _anova(groups)

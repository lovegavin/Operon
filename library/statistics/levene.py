PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "center": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "levene"
STATISTIC = "W"
MIN_GROUPS = 2


def calculate(groups, params):
    if params["center"] not in ("mean", "median"):
        raise ValueError("Choose mean or median")
    deviations = []
    for group in groups:
        values = [v-group[0] for v in group]
        center = median(values) if params["center"] == "median" else fsum(values)/len(values)
        deviations.append([abs(v-center) for v in values])
    return _anova(deviations)

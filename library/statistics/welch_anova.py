PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "welch_anova"
STATISTIC = "F"
MIN_GROUPS = 2


def calculate(groups, params):
    k = len(groups)
    weights = [len(g)/_variance(g) for g in groups]
    total = fsum(weights)
    origin = groups[0][0]
    means = [fsum(v-origin for v in g)/len(g) for g in groups]
    center = fsum(w/total*m for w, m in zip(weights, means, strict=True))
    spread = fsum(w*(m-center)**2 for w, m in zip(weights, means, strict=True))
    penalty = fsum((1-w/total)**2/(len(g)-1) for w, g in zip(weights, groups, strict=True))
    f = spread / (k-1) / (1 + 2*(k-2)*penalty/(k*k-1))
    return f, _f_tails(f, k-1, (k*k-1)/(3*penalty))[1]

PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "first": {"type": "string", "required": True},
    "ties": {"type": "string", "required": True},
    "correction": {"type": "boolean", "required": True},
}
DESIGN = "independent"
METHOD = "mood_median_test"
STATISTIC = "chi2"
MIN_GROUPS = 2


def calculate(groups, params):
    ties = params["ties"]
    if ties not in ("below", "above", "ignore") or type(params["correction"]) is not bool:
        raise ValueError("Select below, above or ignore and a boolean correction")
    pooled = sorted(groups[0] + groups[1])
    # Distinguish a central gap from a tie without averaging two large floats.
    lo, hi = pooled[(len(pooled)-1)//2], pooled[len(pooled)//2]

    def counts(values):
        above = sum(x > lo for x in values)
        below = sum(x < hi for x in values)
        equal = len(values) - above - below
        return above + (equal if ties == "above" else 0), below + (equal if ties == "below" else 0)

    a, b = counts(groups[0])
    c, d = counts(groups[1])
    margin = (a+b) * (c+d) * (a+c) * (b+d)
    if not margin:
        raise ValueError("Median split leaves an empty row or group")
    n = a + b + c + d
    diff = abs(a*d - b*c)
    if params["correction"]:
        diff = max(0.0, diff - n/2)
    value = n * diff**2 / margin
    return value, _chi_tail(value, 1)

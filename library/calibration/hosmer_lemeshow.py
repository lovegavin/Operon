PARAMETERS = {"sample_key": {"type": "string", "required": True}, "outcome": {"type": "string", "required": True},
              "probability": {"type": "string", "required": True}, "groups": {"type": "integer", "required": True}}


def calculate(pairs, params):
    count = params["groups"]
    if type(count) is not int or not 3 <= count <= min(50, len(pairs)):
        raise ValueError("Choose 3 to 50 groups, no more than the number of complete pairs")
    groups = _groups(pairs, count, "quantile", curve=False)
    df = len(groups) - 2
    if df < 1:
        raise ValueError("Need at least three populated groups after merging ties")
    terms, members, sparse = [], [], []
    for j, (_, _, group) in enumerate(groups):
        events = sum(y for _, y, _ in group)
        yes = fsum(p for _, _, p in group)
        no = fsum(1 - p for _, _, p in group)
        if min(yes, no) <= 0:
            raise ValueError("Zero expected count in a populated group")
        if min(yes, no) < 5:
            sparse.append(j)
        terms.extend(((events - yes)**2 / yes, (len(group) - events - no)**2 / no))
        members.append([s for s, _, _ in group])
    statistic = fsum(terms)
    if not isfinite(statistic):
        raise ValueError("Statistic exceeds the numerical range")
    p = _chi_tail(statistic, df)
    if not 0 < p <= 1:
        raise ValueError("Chi-square tail outside the numerical range")
    return [dict(statistic=statistic, df=df, p=p, n_bins=len(groups), n=len(pairs))], dict(
        bin_ids=members, expected_below_five=sparse)

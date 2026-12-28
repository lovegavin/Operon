PARAMETERS = {"sample_key": {"type": "string", "required": True}, "outcome": {"type": "string", "required": True},
              "probability": {"type": "string", "required": True}, "bins": {"type": "integer", "required": True},
              "strategy": {"type": "string", "required": True}}


def calculate(pairs, params):
    count, strategy = params["bins"], params["strategy"]
    if type(count) is not int or not 2 <= count <= 50:
        raise ValueError("Choose 2 to 50 bins")
    if strategy not in ("uniform", "quantile"):
        raise ValueError("Choose uniform or quantile binning")
    rows, members = [], []
    for a, b, group in _groups(pairs, count, strategy, curve=True):
        n = len(group)
        rows.append(dict(bin_lower=a, bin_upper=b, mean_predicted=fsum(p for _, _, p in group) / n,
                         observed_fraction=sum(y for _, y, _ in group) / n, n=n))
        members.append([s for s, _, _ in group])
    return rows, dict(bin_ids=members)

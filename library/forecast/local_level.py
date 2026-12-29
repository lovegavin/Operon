INPUTS = {"form": "form"}
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "value": {"type": "string", "required": True},
    "process_variance": {"type": "number", "required": True},
    "observation_variance": {"type": "number", "required": True},
    "initial_mean": {"type": "number", "required": False},
    "initial_variance": {"type": "number", "required": False},
}
FIELDS = ["index", "observed", "filtered_mean", "filtered_variance", "innovation", "gain"]


def _compute(tables, params):
    values = _select(tables["form"], params["value"])
    q, r = params["process_variance"], params["observation_variance"]
    variance = params.get("initial_variance", 1.)
    level = params.get("initial_mean", values[0][0])
    if level is None:
        raise ValueError("Supply initial_mean if the first observation is missing")
    if min(q, r, variance) <= 0:
        raise ValueError("Require positive variances")
    rows, gaps = [], []
    for i, (y,) in enumerate(values):
        variance += q
        if y is None:
            innovation, gain = None, 0.
            gaps.append(tables["form"][2][i])
        else:
            total = variance + r
            if not isfinite(total):
                raise ValueError("Variance outside the numeric range")
            gain = variance / total
            innovation = y - level
            # Use the smaller ratio for the posterior, including very precise observations.
            level = level + gain * innovation if variance <= r else y - (r / total) * innovation
            variance = gain * r if variance <= r else (r / total) * variance
            if not variance > 0:
                raise ValueError("Variance outside the numeric range")
        rows.append([i, y, level, variance, innovation, gain])
    return range(len(rows)), rows, dict(prediction_only_ids=gaps)

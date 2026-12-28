PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
    "first": {"type": "string", "required": True},
    "alternative": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "mood_scale"
STATISTIC = "z"
MIN_GROUPS = 2


def calculate(groups, params):
    a, b = groups
    n, m = len(a), len(b)
    size = n + m
    pooled = a + b
    order = sorted(range(size), key=pooled.__getitem__)
    scores = [0] * size
    start = 0
    # Average squared rank distances within each tie block. Use integer scores
    # in twelfths and subtract the pooled mean before summing either group.
    while start < size:
        end = start + 1
        while end < size and pooled[order[end]] == pooled[order[start]]:
            end += 1
        score = 3 * (start + end - size)**2 + (end - start)**2 - size**2
        for i in range(start, end):
            scores[order[i]] = score
        start = end
    squares = sum(x*x for x in scores)
    if not squares:
        raise ValueError("No variation in pooled scale scores")
    z = sum(scores[:n]) / sqrt(n * m * squares / (size * (size - 1)))
    return z, _normal_tail(z, params["alternative"])

def adjust(values):
    n = len(values)
    adjusted = [0.0] * n
    lower = 0.0
    for rank, i in enumerate(sorted(range(n), key=values.__getitem__)):
        lower = max(lower, values[i] * (n - rank))
        adjusted[i] = min(lower, 1.0)
    return adjusted

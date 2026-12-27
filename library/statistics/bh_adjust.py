def adjust(values):
    n = len(values)
    adjusted = [0.0] * n
    upper = 1.0
    for rank, i in enumerate(sorted(range(n), key=values.__getitem__, reverse=True)):
        upper = min(upper, values[i] * n / (n - rank))
        adjusted[i] = upper
    return adjusted

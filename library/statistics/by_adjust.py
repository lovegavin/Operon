import math


def adjust(values):
    n = len(values)
    harmonic = math.fsum(1.0 / rank for rank in range(1, n + 1))
    adjusted = [0.0] * n
    upper = 1.0
    for rank, i in enumerate(sorted(range(n), key=values.__getitem__, reverse=True)):
        upper = min(upper, values[i] * n * harmonic / (n - rank))
        adjusted[i] = upper
    return adjusted

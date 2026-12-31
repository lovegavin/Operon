from math import sqrt


def _estimate(x, y):
    if len(x) > 512:
        raise ValueError("At most 512 complete pairs for pairwise comparisons")
    score = nx = ny = 0
    for i in range(len(x)):
        for j in range(i):
            dx = (x[i] > x[j]) - (x[i] < x[j])
            dy = (y[i] > y[j]) - (y[i] < y[j])
            score += dx * dy
            nx += dx != 0
            ny += dy != 0
    return {"kendall_tau_b": score / sqrt(nx * ny)}

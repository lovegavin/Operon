from statistics import median


def _estimate(x, y):
    if len(x) > 512:
        raise ValueError("At most 512 complete pairs for pairwise slopes")
    slope = median((y[i] - y[j]) / (x[i] - x[j])
                   for i in range(len(x)) for j in range(i) if x[i] != x[j])
    return dict(slope=slope, intercept=median(y) - slope * median(x))

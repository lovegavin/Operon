from statistics import median


def _estimate(x, y):
    if len(x) > 512:
        raise ValueError("At most 512 complete pairs for repeated medians")
    slope = median(median((y[i] - y[j]) / (x[i] - x[j]) for j in range(len(x)) if x[i] != x[j])
                   for i in range(len(x)))
    intercept = median(b - slope * a for a, b in zip(x, y, strict=True))
    return dict(slope=slope, intercept=intercept)

from statistics import linear_regression


def _estimate(x, y):
    slope, intercept = linear_regression(x, y)
    return dict(slope=slope, intercept=intercept)

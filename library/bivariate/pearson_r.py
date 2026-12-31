from statistics import correlation


def _estimate(x, y):
    return {"pearson_r": correlation(x, y)}

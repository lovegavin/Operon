from statistics import correlation


def _estimate(x, y):
    return {"spearman_rho": correlation(x, y, method="ranked")}

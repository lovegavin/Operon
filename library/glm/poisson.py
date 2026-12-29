FAMILY = "poisson"


def _working(y, mu, log_size):
    return [v - m for v, m in zip(y, mu, strict=True)], mu, 0.


def _inference(y, mu, x, log_size):
    return 1., None

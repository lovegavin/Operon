FAMILY = "gamma"


def _working(y, mu, log_size):
    return [v / m - 1 for v, m in zip(y, mu, strict=True)], [1.] * len(y), 0.


def _inference(y, mu, x, log_size):
    scale = fsum(_square(v / m - 1) for v, m in zip(y, mu, strict=True)) / (len(y) - len(x))
    if scale < 1e-24:
        raise ValueError("Negligible residual variance")
    return scale, None

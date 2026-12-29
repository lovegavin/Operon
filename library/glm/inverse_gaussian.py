FAMILY = "inverse_gaussian"


def _working(y, mu, log_size):
    score = [(v / m - 1) / m for v, m in zip(y, mu, strict=True)]
    return score, [1 / m for m in mu], 0.


def _inference(y, mu, x, log_size):
    scale = fsum(_square(v / m - 1) / m for v, m in zip(y, mu, strict=True)) / (len(y) - len(x))
    if scale * max(mu) < 1e-24:
        raise ValueError("Negligible residual variance")
    return scale, None

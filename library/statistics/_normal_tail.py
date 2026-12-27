def _normal_tail(z, side):
    # Evaluate the smaller tail directly, including when 1-p rounds to one.
    small = _chi_tail(z*z, 1)/2
    lower, upper = (small, 1-small) if z < 0 else (1-small, small)
    return _tail(lower, upper, side)

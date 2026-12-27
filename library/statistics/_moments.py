def _moments(values, minimum):
    n = len(values)
    if n < minimum:
        raise ValueError(f"Use at least {minimum} complete observations for this approximation")
    # Binary floats have power-of-two denominators. The common scale and the
    # factor n used for centering cancel in both standardized moments.
    ratios = [x.as_integer_ratio() for x in values]
    unit = max(d for _, d in ratios)
    scaled = [a * (unit // d) for a, d in ratios]
    total = sum(scaled)
    second = third = fourth = 0
    for x in scaled:
        delta = n*x - total
        square = delta*delta
        second += square
        third += square*delta
        fourth += square*square
    if not second:
        raise ValueError("A constant measurement has no standardized moments")
    magnitude = sqrt(n * third**2 / second**3)
    skewness = -magnitude if third < 0 else magnitude
    return n, skewness, n * fourth / second**2

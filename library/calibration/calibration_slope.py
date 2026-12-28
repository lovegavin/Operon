from decimal import Decimal, localcontext


PARAMETERS = {"sample_key": {"type": "string", "required": True}, "outcome": {"type": "string", "required": True},
              "probability": {"type": "string", "required": True}}


def _fit(points, free):
    # Damped binomial Newton steps. The first fit keeps the logit as an offset.
    intercept, slope = Decimal(0), Decimal(0 if free else 1)
    for _ in range(120):
        score, cross, mass, first, second = [Decimal(0)] * 5
        for x, n, events in points:
            linear = intercept + slope * x
            t = (-abs(linear)).exp()
            fitted = (1 if linear >= 0 else t) / (1 + t)
            residual = events - n * fitted
            weight = n * t / (1 + t)**2
            score += residual
            cross += x * residual
            mass += weight
            first += x * weight
            second += x * x * weight
        if mass <= Decimal("1e-18"):
            raise ValueError("Insufficient logistic information")
        shift = first / mass
        spread = second - shift * first
        if free and spread <= Decimal("1e-18") * mass:
            raise ValueError("Insufficient variation for a calibration slope")
        db = (cross - shift * score) / spread if free else Decimal(0)
        da = score / mass - shift * db
        step = max(abs(da + db * points[j][0]) for j in (0, -1))
        if step <= Decimal("1e-19"):
            return (float(slope), float((1 / spread).sqrt())) if free else (
                float(intercept), float((1 / mass).sqrt()))
        factor = min(1, 2 / step)
        intercept += factor * da
        slope += factor * db
    raise ValueError("Logistic calibration failed to converge")


def calculate(pairs, params):
    cells = {}
    for _, y, p in pairs:
        if not 0 < p < 1:
            raise ValueError("Logistic calibration requires probabilities strictly between 0 and 1")
        counts = cells.setdefault(p, [0, 0])
        counts[0] += 1
        counts[1] += y
    if len(cells) < 2:
        raise ValueError("Constant probabilities do not identify a slope")
    pos = [p for _, y, p in pairs if y]
    neg = [p for _, y, p in pairs if not y]
    if max(pos) <= min(neg) or max(neg) <= min(pos):
        raise ValueError("Complete or quasi-complete separation of outcomes")
    with localcontext() as ctx:
        ctx.prec = 40
        points = [((Decimal(p) / (1 - Decimal(p))).ln(), *cells[p]) for p in sorted(cells)]
        intercept, intercept_se = _fit(points, False)
        slope, slope_se = _fit(points, True)
    return [dict(calibration_intercept=intercept, intercept_se=intercept_se, calibration_slope=slope,
                 slope_se=slope_se, n=len(pairs), events=len(pos))], {}

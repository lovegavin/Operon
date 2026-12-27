def calculate(n, left, right, cells):
    _, ds, sd, ss = _pairs(n, left, right, cells)
    if not ss:
        return {"fowlkes_mallows": 0.0}
    return {"fowlkes_mallows": ss / sqrt((ss + ds) * (ss + sd))}

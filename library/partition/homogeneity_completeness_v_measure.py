def calculate(n, left, right, cells):
    ha, hb, mi = _information(n, left, right, cells)
    return dict(homogeneity=mi / ha, completeness=mi / hb, v_measure=2 * mi / (ha + hb))

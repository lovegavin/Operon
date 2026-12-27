def calculate(n, left, right, cells):
    dd, ds, sd, ss = _pairs(n, left, right, cells)
    if ds == sd == 0:
        return {"adjusted_rand_index": 1.0}
    numerator = 2 * (dd * ss - ds * sd)
    denominator = (ss + ds) * (ds + dd) + (ss + sd) * (sd + dd)
    return {"adjusted_rand_index": numerator / denominator}

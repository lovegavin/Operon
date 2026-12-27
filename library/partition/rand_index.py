def calculate(n, left, right, cells):
    dd, _, _, ss = _pairs(n, left, right, cells)
    return {"rand_index": (dd + ss) / (n * (n - 1))}

def calculate(n, left, right, cells):
    dd, ds, sd, ss = _pairs(n, left, right, cells)
    return dict(left_different_right_different=dd, left_different_right_same=ds,
                left_same_right_different=sd, left_same_right_same=ss)

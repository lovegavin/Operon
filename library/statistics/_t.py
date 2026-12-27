def _student(value, df, side):
    _, upper = _f_tails(value * value, 1, df)
    small = upper / 2
    lower, upper = (small, 1-small) if value < 0 else (1-small, small)
    return value, _tail(lower, upper, side)

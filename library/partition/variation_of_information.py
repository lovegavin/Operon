def calculate(n, left, right, cells):
    ha, hb, mi = _information(n, left, right, cells)
    vi = (ha - mi) + (hb - mi)
    return dict(variation_of_information_nats=vi, normalized_variation_of_information=vi / (ha + hb - mi))

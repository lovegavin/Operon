def calculate(n, left, right, cells):
    ha, hb, mi = _information(n, left, right, cells)
    return {"normalized_mutual_info": 2 * mi / (ha + hb)}

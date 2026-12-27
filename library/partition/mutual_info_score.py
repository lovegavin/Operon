def calculate(n, left, right, cells):
    _, _, mi = _information(n, left, right, cells)
    return {"mutual_information_nats": mi}

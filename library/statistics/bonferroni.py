def adjust(values):
    return [min(p * len(values), 1.0) for p in values]

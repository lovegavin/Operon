def _ranks(values):
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [0.0] * len(values)
    start = ties = 0
    while start < len(order):
        end = start + 1
        while end < len(order) and values[order[start]] == values[order[end]]:
            end += 1
        for i in order[start:end]:
            result[i] = (start + 1 + end) / 2
        size = end - start
        ties += size**3 - size
        start = end
    return result, ties

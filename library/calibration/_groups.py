from bisect import bisect_left


def _groups(pairs, count, strategy, *, curve):
    # Linear quantiles with integral order indices. Assign ties to the first right-closed interval.
    if strategy == "uniform":
        edges = [i * (1.0 / count) for i in range(count)] + [1.]
    else:
        ordered = sorted(p for _, _, p in pairs)
        edges = [0. if curve else ordered[0]]
        for i in range(1, count):
            j, rem = divmod(i * (len(ordered) - 1), count)
            left, right = ordered[j], ordered[j+1]
            edges.append(left + (right - left) * (rem / count))
        edges.append(1. if curve else ordered[-1])
        if not curve:
            edges = sorted(set(edges))
            if len(edges) < 2:
                raise ValueError("Grouping requires variation in probabilities")
    cuts = edges[1:-1]
    groups = {}
    for row in pairs:
        groups.setdefault(bisect_left(cuts, row[2]), []).append(row)
    return [(edges[j], edges[j+1], groups[j]) for j in sorted(groups)]

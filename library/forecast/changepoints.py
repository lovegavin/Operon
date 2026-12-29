from fractions import Fraction
from statistics import mean, pstdev


INPUTS = {"form": "form"}
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "value": {"type": "string", "required": True},
    "min_size": {"type": "integer", "required": True},
    "penalty": {"type": "number", "required": True},
}
FIELDS = ["start_index", "end_index", "length", "mean", "std"]


def _segments(values, minimum, penalty):
    # Compare exact costs in common binary units to avoid cancellation at large offsets.
    ratios = [v.as_integer_ratio() for v in values]
    scale = max(d for _, d in ratios)
    penalty = Fraction(penalty) * scale * scale
    sums, squares = [0], [0]
    for v, d in ratios:
        x = v * (scale // d)
        sums.append(sums[-1] + x)
        squares.append(squares[-1] + x * x)
    n = len(values)
    cost = {0: -penalty}
    count, parent, expires = {0: 0}, {}, {}
    active = []
    for end in range(minimum, n + 1):
        start = end - minimum
        if start in cost:
            active.append(start)
        active = [i for i in active if expires.get(i, n + 1) > end]
        options = []
        for i in active:
            sse = squares[end] - squares[i] - Fraction((sums[end] - sums[i]) ** 2, end - i)
            options.append((cost[i] + sse, count[i] + 1, i))
        best, count[end], parent[end] = min(options)
        cost[end] = best + penalty
        # A better split at end can dominate a prefix only once the next segment is long enough.
        for score, _, i in options:
            if score > cost[end]:
                expires.setdefault(i, end + minimum)
    segments = []
    while n:
        segments.append((parent[n], n))
        n = parent[n]
    return segments[::-1]


def _compute(tables, params):
    table = tables["form"]
    data = [v for v, in _select(table, params["value"])]
    minimum, penalty = params["min_size"], params["penalty"]
    if minimum < 1 or penalty <= 0:
        raise ValueError("Require positive min_size and penalty")
    if len(data) < 2 * minimum:
        raise ValueError("Require enough rows for two minimum-length segments")
    if None in data:
        raise ValueError("Require a complete series")
    cuts = [(0, len(data))] if min(data) == max(data) else _segments(data, minimum, penalty)
    rows = [[i, j, j - i, mean(data[i:j]), pstdev(data[i:j])] for i, j in cuts]
    return [i for i, _ in cuts], rows, dict(segment_ids=[table[2][i:j] for i, j in cuts])

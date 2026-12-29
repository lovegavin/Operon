from decimal import Context, Decimal, localcontext
from math import fsum


INPUTS = {"form": "form", "transition": "form", "emission": "form"}
PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "symbol": {"type": "string", "required": True},
}
FIELDS = ["index", "symbol", "state", "log_emission"]


def _matrix(table, states, columns):
    rows, fields, keys = table
    if set(keys) != set(states) or fields.keys() != set(columns):
        raise ValueError("Match state IDs and all required probability columns")
    indexed = dict(zip(keys, rows, strict=True))
    result = []
    for name in states:
        row = [indexed[name][fields[c]] for c in columns]
        if any(p is None or not 0 <= p <= 1 for p in row) or abs(fsum(row) - 1) > 1e-12:
            raise ValueError("Require complete probabilities in [0, 1] with row sum 1")
        result.append([Decimal(p) for p in row])
    return result


def _decode(seq, transition, emission):
    states = range(len(transition))
    weights = [Decimal(1) / len(states)] * len(states)
    back = []
    for t, symbol in enumerate(seq):
        if t:
            previous = weights
            weights, links = [], []
            for j in states:
                scores = [previous[i] * transition[i][j] for i in states]
                best = max(scores)
                links.append(scores.index(best))
                weights.append(best)
            back.append(links)
        weights = [weights[j] * emission[j][symbol] for j in states]
        if not any(weights):
            raise ValueError("No positive-probability path at index " + str(t))
    best = max(weights)
    path = [weights.index(best)]
    for links in reversed(back):
        path.append(links[path[-1]])
    return path[::-1], float(best.ln())


def _compute(tables, params):
    transition, emission = tables["transition"], tables["emission"]
    states = sorted(transition[1], key=transition[1].get)
    symbols = [str(i) for i in range(len(emission[1]))]
    seq = []
    for v, in _select(tables["form"], params["symbol"]):
        if v is None or not 0 <= v < len(symbols) or v != int(v):
            raise ValueError("Require observed zero-based integer symbols within the emission alphabet")
        seq.append(int(v))
    with localcontext(Context(prec=60, Emin=-999999999, Emax=999999999)):
        a = _matrix(transition, states, states)
        b = _matrix(emission, states, symbols)
        path, score = _decode(seq, a, b)
        used = {b[j][v] for j, v in zip(path, seq, strict=True)}
        logs = {p: float(p.ln()) for p in used}
        rows = [[i, seq[i], j, logs[b[j][seq[i]]]] for i, j in enumerate(path)]
    return range(len(seq)), rows, dict(states=states, log_probability=score)

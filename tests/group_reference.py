"""Independent controls for archived entries only. See docs/protocol/operator.md."""

from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import sys


# Each row below is a group. Values in a column are in source sample order.
GROUPS = (
    [(1, 6), (3, 5), (0, -2), (2, 4), (4, 8), (7, 1)],
    [(4, 2), (3, -1), (6, 3), (8, 1), (7, 0)],
    [(7, 5), (2, 6), (3, 8), (8, 4), (6, 5), (1, 6), (4, 1)],
    [(5, 1), (8, 6), (2, 4), (9, -1)],
)
SIZES = {"balanced": [4, 4, 4], "two": [4, 5], "unequal": [6, 5, 7], "four": [4, 5, 6, 4],
         "missing": [4, 4, 4], "ties": [5, 5, 5], "ordered": [6, 4, 5]}
SCRIPT = Path(__file__).resolve()
FIXTURE = SCRIPT.parent / "fixtures" / "group_controls.json"


def inputs(case):
    out = []
    for g, count in enumerate(SIZES[case]):
        rows = []
        for i, (a, b) in enumerate(GROUPS[g][:count]):
            delta = (3*i+g)/32 if case != "ties" else 0
            x, y = a+delta, b-delta
            if case == "ordered":
                x, y = x+3*g, y-3*g
            if case == "missing" and g == 1 and i == 2:
                x = None
            rows.append([x, y])
        out.append(rows)
    return out


def aligned(case):
    from statistics import mean

    groups = inputs(case)
    observed = [x for rows in groups for x, _ in rows if x is not None]
    return [[[r[j] if r[j] is not None else mean(observed) for r in rows] for rows in groups] for j in range(2)]


def reference():
    import numpy as np
    import pandas as pd
    import scikit_posthocs as sp
    import scipy
    import statsmodels

    def measure(values):
        methods = dict(dunn=sp.posthoc_dunn, conover=sp.posthoc_conover, scheffe=sp.posthoc_scheffe,
                       tamhane=sp.posthoc_tamhane, tukey=sp.posthoc_tukey,
                       nemenyi=lambda a: sp.posthoc_nemenyi(a, dist="tukey"))
        pairs = list(combinations(range(len(values)), 2))
        result = {}
        for k, fn in methods.items():
            table = fn(values)
            assert list(table) == list(table.index) == list(range(1, len(values)+1))
            assert np.array_equal(table.values, table.values.T) and (np.diag(table) == 1).all()
            assert np.isfinite(table.values).all() and ((0 <= table.values) & (table.values <= 1)).all()
            result[k] = [float(table.iloc[a, b]) for a, b in pairs]
        return dict(inputs=values, pairs=pairs, probabilities=result)

    return dict(versions=dict(scikit_posthocs=sp.__version__, numpy=np.__version__, pandas=pd.__version__,
                              scipy=scipy.__version__, statsmodels=statsmodels.__version__),
                source=sha256(SCRIPT.read_bytes()).hexdigest(),
                cases={k: [measure(groups) for groups in aligned(k)] for k in SIZES})


if __name__ == "__main__":
    json.dump(reference(), sys.stdout, sort_keys=True, allow_nan=False, separators=(",", ":"))

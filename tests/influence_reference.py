"""Outside-OperonSI leave-one-out measurements for docs/protocol/operator.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

import numpy as np

NAMES = ("cooks_distance", "covratio", "dfbetas", "dffits", "leverage", "press",
         "standardized_residuals", "studentized_residuals")
CASES = ("ordered", "transposed", "missing", "univariate")
IDS = ["001", "1", "０１", "甲", "a,b", "q", "line\nbreak", "i", "j", "P", "R", "r"]
ATOL = 5e-10


def fixture(case):
    names = ["x", "response", "z"]
    ids = IDS.copy()
    rows = [[-4, 2, 1], [-2, -3, 3], [-3, 5, -3], [2, -2, 2], [7, 11, 0], [3, 2, 3],
            [-1, -8, 4], [4, 3, 7], [1, 6, -1], [-4, -6, 5], [5, 5, 2], [2, 1, -2]]
    if case == "iris":
        raw = (Path(__file__).parent / "fixtures/observations/bezdekIris.data").read_bytes()
        assert sha256(raw).hexdigest() == "36f668d1cbc29a8c2c1128c5d2f0d400fa04ed4dc62d12246f44ce9360360cc0"
        rows = [[float(x) for x in line.split(",")[:4]] for line in raw.decode().splitlines()]
        ids = [str(i + 1) for i in range(len(rows))]
        names = ["sepal_length", "sepal_width", "petal_length", "petal_width"]
    elif case == "missing":
        rows[0][0] = rows[3][1] = rows[8][-1] = None
    elif case == "univariate":
        rows = [line[:2] for line in rows]
        names = names[:2]
    elif case == "transposed":
        rows = [line[::-1] for line in rows[::-1]]
        ids.reverse()
        names.reverse()
    elif case != "ordered":
        raise ValueError(case)
    return ids, names, rows


def complete(names, rows):
    included = [i for i, row in enumerate(rows) if None not in row]
    table = np.asarray([rows[i] for i in included], dtype=float)
    y = table[:, 1]
    x = np.column_stack((np.ones(len(y)), np.delete(table, 1, axis=1)))
    return included, x, y


def refits(x, y):
    """Refit after deleting each case. No hat-matrix update formulas from the operators."""
    from scipy import linalg

    n, p = x.shape

    def fit(a, b):
        beta, _, rank, _ = linalg.lstsq(a, b, lapack_driver="gelsd")
        assert rank == p
        error = b - a @ beta
        variance = float(error @ error) / (len(b) - p)
        inverse = linalg.pinv(a)
        return beta, variance, inverse @ inverse.T

    full, variance, base = fit(x, y)
    predicted = x @ full
    h = np.diag(x @ linalg.pinv(x))
    deleted, dffits, betas, cooks, cov, external = [], [], [], [], [], []
    for i in range(n):
        fit_i, var_i, scale_i = fit(np.delete(x, i, axis=0), np.delete(y, i))
        test_prediction = x[i] @ fit_i
        deleted.append(y[i] - test_prediction)
        dffits.append((predicted[i] - test_prediction) / np.sqrt(var_i * h[i]))
        betas.append((full - fit_i) / np.sqrt(var_i * np.diag(base)))
        delta = predicted - x @ fit_i
        cooks.append(delta @ delta / (p * variance))
        cov.append(linalg.det(scale_i * var_i) / linalg.det(base * variance))
        external.append(deleted[-1] / np.sqrt(var_i * (1 + x[i] @ scale_i @ x[i])))
    internal = (y - predicted) / np.sqrt(variance * (1 - h))
    press = float(np.dot(deleted, deleted))
    values = dict(cooks_distance=cooks, covratio=cov, dfbetas=betas, dffits=dffits, leverage=h,
                  press=[[press, np.sqrt(press / n), n, p]], standardized_residuals=internal,
                  studentized_residuals=external)
    return {k: np.asarray(v).reshape(1 if k == "press" else n, -1).tolist() for k, v in values.items()}


_R = """
a <- jsonlite::fromJSON(file('stdin'))
m <- lm(y ~ ., data = data.frame(y = a$y, a$predictors))
press <- sum(rstandard(m, type = "predictive")^2)
res <- list(cooks_distance = cooks.distance(m), covratio = covratio(m), dfbetas = dfbetas(m),
            dffits = dffits(m), leverage = hatvalues(m), standardized_residuals = rstandard(m),
            studentized_residuals = rstudent(m),
            press = c(press, sqrt(press/nobs(m)), nobs(m), m$rank))
cat(jsonlite::toJSON(list(R = R.version.string, stats = as.character(packageVersion("stats")),
                          values = lapply(res, function(v) unname(as.matrix(v)))), digits = NA, auto_unbox = TRUE))
"""


def r_stats(x, y):
    payload = json.dumps(dict(predictors=x[:, 1:].tolist(), y=y.tolist()), allow_nan=False).encode()
    r = subprocess.run([os.environ["OP_RSCRIPT"], "--vanilla", "-e", _R], input=payload, capture_output=True,
                       timeout=45)
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    doc["values"]["press"] = np.asarray(doc["values"]["press"]).reshape(1, -1).tolist()
    assert set(doc["values"]) == set(NAMES)
    return doc

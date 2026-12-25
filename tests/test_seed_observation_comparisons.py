"""Numerical comparisons on legacy seed classes, separate from docs/protocol/capsule-run.md."""

from bisect import bisect_left, bisect_right
from collections import Counter
from fractions import Fraction
from hashlib import sha256
import inspect
from itertools import combinations
import json
import math
from pathlib import Path
from statistics import mean
import struct

import pytest

from test_seed_observation_statistics import DATA, FIELDS, GROUPS, ROOT, _Context, _form


EFFECTS = {"cliffs_delta": ["delta"], "rank_biserial": ["r"], "cohens_d": ["d", "hedges_g"]}
CASES = [(op, field, mode) for op in EFFECTS for field in FIELDS
         for mode in ("original", "reverse_metadata", "recode")]
TABLES = {"original": [[47, 3], [5, 45]], "exchange_roles": [[47, 5], [3, 45]],
          "flip_both": [[45, 5], [3, 47]]}
CASES += [(op, "species", mode) for op in ("confusion_matrix", "cramer_v") for mode in TABLES]
SAMPLES = tuple(range(51, 151))
FLIPS = (51, 55, 70, 103, 109, 117, 121, 145)
SCALARS = ["V", "chisq", "df", "p", "n", "n_rows", "n_columns", "min_dim"]


def _step(name):
    if name == "cliffs_delta":
        from src.task.step.steps.cliffs_delta import CliffsDeltaStep as implementation
    elif name == "rank_biserial":
        from src.task.step.steps.rank_biserial import RankBiserialStep as implementation
    elif name == "cohens_d":
        from src.task.step.steps.cohens_d import CohensDStep as implementation
    elif name == "confusion_matrix":
        from src.task.step.steps.confusion_matrix import ConfusionMatrixStep as implementation
    else:
        assert name == "cramer_v"
        from src.task.step.steps.cramer_v import CramerVStep as implementation
    return implementation


def _effect(name, field, mode, rows, evidence):
    ids = SAMPLES[::-1] if mode == "reverse_metadata" else SAMPLES
    groups = GROUPS[1:][::-1] if mode == "reverse_metadata" else GROUPS[1:]
    values = {i: Fraction(rows[i - 1][FIELDS.index(field)]) for i in SAMPLES}
    codes = {g: j ^ int(mode == "recode") for j, g in enumerate(GROUPS[1:])}
    meta = [[codes[rows[i - 1][-1]]] for i in ids]
    inputs = [([[v] for v in values.values()], dict(sample=SAMPLES, feature=[field])),
              (meta, dict(sample=ids, label=["species"]))]
    evidence.update(group_order=groups, codes=codes)
    a, b = (sorted(v for i, v in values.items() if rows[i - 1][-1] == g) for g in groups)
    wins = sum(bisect_left(b, x) for x in a)
    losses = sum(len(b) - bisect_right(b, x) for x in a)
    pairs = len(a) * len(b)
    evidence.update(wins=wins, losses=losses, ties=pairs - wins - losses)
    assert wins and losses and evidence["ties"]
    if name == "cohens_d":
        ss = sum(sum((u - v) ** 2 for u, v in combinations(group, 2)) / len(group) for group in (a, b))
        pooled = ss / (len(a) + len(b) - 2)
        gap = mean(a) - mean(b)
        d = float(gap) / math.sqrt(pooled)
        evidence.update(exact_d=f"({gap})/sqrt({pooled})", hedges_approximation="388/391 * d")
        expected = dict(d=d, hedges_g=d * 388 / 391)
    else:
        expected = {EFFECTS[name][0]: Fraction(wins - losses, pairs)}
    return inputs, dict(group_label="species"), expected


def _cells(table):
    return {f"cell_{i}{j}": v for i, row in enumerate(table) for j, v in enumerate(row)}


def _labels(name, mode, rows, evidence):
    truth = [int(rows[i - 1][-1] == GROUPS[2]) ^ int(mode == "flip_both") for i in SAMPLES]
    pred = [v ^ int(i in FLIPS) for i, v in zip(SAMPLES, truth, strict=True)]
    first, second = ("pred", "truth") if mode == "exchange_roles" else ("truth", "pred")
    evidence.update(artificial_label_flips_1_based=FLIPS, model_evaluation=False,
                    row_role=first, column_role=second, expected_table=TABLES[mode])
    if name == "confusion_matrix":
        inputs = [(list(zip(truth, pred, strict=True)), dict(sample=SAMPLES, label=["truth", "pred"]))]
        return inputs, dict(true_label=first, pred_label=second), _cells(TABLES[mode])

    cells = Counter(zip(truth, pred, strict=True))
    matrix = [[cells[i, j] for j in range(2)] for i in range(2)]
    oriented = [list(col) for col in zip(*matrix, strict=True)] if mode == "exchange_roles" else matrix
    assert oriented == TABLES[mode]
    inputs = [(matrix, dict(truth=["truth0", "truth1"], pred=["pred0", "pred1"]))]
    (a, b), (c, d) = TABLES[mode]
    n = a + b + c + d
    squared = Fraction((a * d - b * c) ** 2, (a + b) * (c + d) * (a + c) * (b + d))
    chisq = n * squared
    assert squared == Fraction(147, 208) and chisq == Fraction(3675, 52)
    evidence.update(exact_v=f"sqrt({squared})", exact_p=f"erfc(sqrt({chisq / 2}))", input_table=matrix)
    expected = dict(V=math.sqrt(squared), chisq=chisq, df=1, p=math.erfc(math.sqrt(chisq / 2)),
                    n=n, n_rows=2, n_columns=2, min_dim=2)
    return inputs, dict(row_dim=first, column_dim=second), expected


def _run(step, name, field, inputs, params):
    ctx = _Context(output="out", **params)
    step.run(ctx, [_form(data, **axes) for data, axes in inputs])
    out, export = ctx["out"], step.export(ctx)
    assert out.data.dtype.name == "float32"
    if name in EFFECTS:
        keys = EFFECTS[name]
        assert out.dims == ["feature", "statistic"] and out.data.shape == (1, len(keys))
        assert out.labels == {"feature": {field: 0}, "statistic": {k: i for i, k in enumerate(keys)}}
        assert export["n_features"] == 1 and export["n_groups"] == 2
        return dict(zip(keys, out.data[0].tolist(), strict=True))
    if name == "confusion_matrix":
        assert out.dims == ["actual", "predicted"] and out.data.shape == (2, 2)
        assert out.labels == {dim: {"0": 0, "1": 1} for dim in out.dims}
        assert export == {"classes": ["0", "1"], "n_samples": len(SAMPLES), "matrix": out.data.tolist()}
        return _cells(out.data.tolist())

    assert out.dims == ["statistic", "value"] and out.data.shape == (len(SCALARS), 1)
    assert out.labels == {"statistic": {k: i for i, k in enumerate(SCALARS)}, "value": {"value": 0}}
    for dim in ("row", "column"):
        key = dim + "_labels"
        assert export[key] == out.info[key] == [params[dim + "_dim"] + str(i) for i in range(2)]
    return dict(zip(SCALARS, out.data[:, 0].tolist(), strict=True))


def _binary32_error(target):
    rounded, = struct.unpack("!f", struct.pack("!f", float(target)))
    return abs(Fraction(rounded) - target)


@pytest.mark.parametrize("name,field,mode", CASES)
def test_seed_observation_comparisons(name, field, mode, request):
    source = ROOT / "library/seed/src/task/step/steps" / (name + ".py")
    evidence = dict(operator=name, version="1.0.0", field=field, case=mode, input=DATA.name,
                    sample_row_range_1_based=[51, 150], scope="legacy_seed_numeric_unit",
                    acceptance=False, biological_validation=False, source=source.relative_to(ROOT).as_posix(),
                    failure=None, actual=None, absolute_error=None)
    try:
        raw = DATA.read_bytes()
        evidence.update(source_sha256=sha256(source.read_bytes()).hexdigest(), input_sha256=sha256(raw).hexdigest())
        assert evidence["input_sha256"] == "36f668d1cbc29a8c2c1128c5d2f0d400fa04ed4dc62d12246f44ce9360360cc0"
        rows = [s.split(",") for s in raw.decode("ascii").splitlines()]
        assert [rows[i - 1][-1] for i in SAMPLES] == [GROUPS[1]] * 50 + [GROUPS[2]] * 50
        if name in EFFECTS:
            inputs, params, expected = _effect(name, field, mode, rows, evidence)
        else:
            inputs, params, expected = _labels(name, mode, rows, evidence)
        expected = {k: Fraction(v) for k, v in expected.items()}
        limits = {k: _binary32_error(v) for k, v in expected.items()}
        evidence.update(reference={k: str(v) for k, v in expected.items()},
                        tolerance={k: float(v) for k, v in limits.items()}, parameters=params)
        cls = _step(name)
        assert Path(inspect.getfile(cls)).resolve() == source
        assert (cls.definition["id"], cls.definition["version"]) == (name, "1.0.0")
        actual = _run(cls(), name, field, inputs, params)
        evidence["actual"] = {k: v if math.isfinite(v) else str(v) for k, v in actual.items()}
        assert actual.keys() == expected.keys() and all(math.isfinite(v) for v in actual.values())
        delta = {k: abs(Fraction(actual[k]) - v) for k, v in expected.items()}
        evidence["absolute_error"] = {k: float(v) for k, v in delta.items()}
        evidence["out_of_tolerance"] = [k for k in delta if delta[k] > limits[k]]
        assert not evidence["out_of_tolerance"]
        assert sha256(source.read_bytes()).hexdigest() == evidence["source_sha256"]
    except Exception as error:
        evidence["failure"] = type(error).__name__
        raise
    finally:
        request.node.user_properties.append(("seed_observation", json.dumps(evidence, sort_keys=True, allow_nan=False)))

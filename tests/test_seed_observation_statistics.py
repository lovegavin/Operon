"""Legacy seed numerical units only. Capsule execution follows docs/protocol/capsule-run.md."""

from bisect import bisect_right
from collections import Counter
from fractions import Fraction
from hashlib import sha256
import inspect
from itertools import combinations
import json
import math
from pathlib import Path
from statistics import mean, median
import struct

import pytest


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/fixtures/observations/bezdekIris.data"
FIELDS = ("sepal_length", "sepal_width", "petal_length", "petal_width")
GROUPS = ("Iris-setosa", "Iris-versicolor", "Iris-virginica")
REDUCE = {"count": len, "sum": sum, "mean": mean, "median": median, "min": min, "max": max}
CASES = [(name, field, method) for field in FIELDS for name, methods in (
    ("aggregate", REDUCE), ("describe", ["full"]), ("numeric_gini_coefficient", ["pairwise"]),
    ("bin", ["quartiles"])) for method in methods]
CASES += [("diversity_simpson", "species", subset) for subset in ("all", "sepal_length_lt_6")]


class _Context(dict):
    def __init__(self, **params):
        super().__init__()
        self.step_params = params
        self.metadata = {}


def _step(name):
    if name == "aggregate":
        from src.task.step.steps.aggregate import AggregateStep as implementation
    elif name == "describe":
        from src.task.step.steps.describe import DescribeStep as implementation
    elif name == "bin":
        from src.task.step.steps.bin import BinStep as implementation
    elif name == "numeric_gini_coefficient":
        from src.task.step.steps.numeric_gini_coefficient import NumericGiniCoefficientStep as implementation
    else:
        assert name == "diversity_simpson"
        from src.task.step.steps.diversity_simpson import DiversitySimpsonStep as implementation
    return implementation


def _form(data, **axes):
    import numpy as np
    from src.core import Form

    return Form(data=np.asarray(data, dtype=np.float64), dims=list(axes),
                labels={k: {str(v): i for i, v in enumerate(items)} for k, items in axes.items()})


def _reference(name, method, x, labels, evidence):
    n = len(x)
    if name == "aggregate":
        return {g: REDUCE[method]([v for v, group in zip(x, labels, strict=True) if group == g]) for g in GROUPS}
    if name == "describe":
        variance = sum(v * v for v in x) / n - mean(x) ** 2
        evidence["exact_std"] = f"sqrt({variance})"
        return dict(n_valid=n, n_missing=0, min=min(x), max=max(x), mean=mean(x), std_squared=variance)
    if name == "numeric_gini_coefficient":
        gap = sum(abs(a - b) for a, b in combinations(x, 2))
        return dict(gini=gap / (n * sum(x)), n=n, total=sum(x), mean=mean(x))
    if name == "diversity_simpson":
        dominance = Fraction(sum(v * v for v in x), sum(x) ** 2)
        richness = sum(v > 0 for v in x)
        evidence.update(dominance=str(dominance), one_minus_dominance=str(1 - dominance),
                        simpson_definition="1 - sum(p_i ** 2)", label_counts=x,
                        scientific_interpretation="not_assessed")
        return dict(simpson=1 - dominance, inverse_simpson=1 / dominance,
                    evenness=1 / dominance / richness, richness=richness)

    ordered = sorted(x)
    edges = [ordered[0]]
    for q in (1, 2, 3):
        i, remainder = divmod((n - 1) * q, 4)
        edges.append(ordered[i] + (ordered[i + 1] - ordered[i]) * remainder / 4)
    edges.append(ordered[-1])
    ids = [bisect_right(edges[1:-1], v) for v in x]
    return _bins(edges, [ids.count(i) for i in range(4)], ids)


def _bins(edges, counts, ids):
    return {f"{kind}_{i}": value for kind, data in (("edge", edges), ("count", counts), ("row", ids))
            for i, value in enumerate(data)}


def _run(step, name, field, method, x, labels, evidence):
    rows = range(len(x))
    if name in ("numeric_gini_coefficient", "diversity_simpson"):
        dim, entry = ("value", "gini") if name == "numeric_gini_coefficient" else ("abundance", "simpson")
        ctx = _Context(output="out")
        step.run(ctx, [_form(x, **{dim: rows})])
        out = ctx["out"]
        assert out.dims == ["entry", "statistic"] and out.data.shape == (1, 4)
        assert out.labels["entry"] == {entry: 0} and sorted(out.labels["statistic"].values()) == list(range(4))
        return {key: float(out.data[0, i]) for key, i in out.labels["statistic"].items()}

    data = _form([[v] for v in x], row=rows, field=[field])
    if name == "describe":
        step.run(None, [data])
        summary = dict(step.export(None)["global"])
        std = summary.pop("std")
        evidence["actual_std"] = std if math.isfinite(std) else str(std)
        assert math.isfinite(std) and std >= 0
        return dict(summary, std_squared=std * std)
    if name == "aggregate":
        groups = _form([[GROUPS.index(g)] for g in labels], row=rows, group=["species"])
        ctx = _Context(dim="row", group_col="species", method=method, output="out")
        step.run(ctx, [data, groups])
        out = ctx["out"]
        assert out.dims == ["group", "field"] and out.data.shape == (3, 1)
        assert out.labels == {"group": {"0": 0, "1": 1, "2": 2}, "field": {field: 0}}
        return dict(zip(GROUPS, out.data[:, 0].tolist(), strict=True))

    ctx = _Context(dim="row", value_label=field, bins=4, method="quantile", output="out")
    step.run(ctx, [data])
    out, export = ctx["out"], step.export(ctx)
    assert out.dims == ["row", "bin"] and out.data.shape == (len(x), 1)
    assert out.labels == {"row": data.labels["row"], "bin": {"bin": 0}}
    ids = out.data[:, 0].tolist()
    assert export["bin_of_label"] == {str(i): v for i, v in enumerate(ids)}
    return _bins(export["edges"], [export["bin_counts"][str(i)]["n"] for i in range(4)], ids)


def _tolerance(name, key, target):
    if name == "aggregate":
        binary32, = struct.unpack("!f", struct.pack("!f", float(target)))
        return abs(Fraction(binary32) - target)
    if key in {"n", "n_missing", "n_valid", "richness"} or key.startswith(("row_", "count_")):
        return 0
    ulp = Fraction(math.ulp(float(target)))
    if name in ("diversity_simpson", "numeric_gini_coefficient"):
        return Fraction(1, 2_000_000_000) + ulp  # _b81_common.table rounds to nine places.
    return 16 * ulp


@pytest.mark.parametrize("name,field,method", CASES)
def test_seed_observation_statistics(name, field, method, request):
    source = ROOT / "library/seed/src/task/step/steps" / (name + ".py")
    version = "1.0.1" if name == "diversity_simpson" else "1.0.0"
    evidence = dict(operator=name, version=version, field=field, case=method, input=DATA.name,
                    scope="legacy_seed_numeric_unit", acceptance=False, biological_validation=False,
                    source=source.relative_to(ROOT).as_posix(), failure=None, actual=None, absolute_error=None)
    try:
        raw = DATA.read_bytes()
        evidence.update(source_sha256=sha256(source.read_bytes()).hexdigest(), input_sha256=sha256(raw).hexdigest())
        assert evidence["input_sha256"] == "36f668d1cbc29a8c2c1128c5d2f0d400fa04ed4dc62d12246f44ce9360360cc0"
        rows = [s.split(",") for s in raw.decode("ascii").splitlines()]
        labels = [r[-1] for r in rows]
        assert Counter(labels) == dict.fromkeys(GROUPS, 50)
        if name == "diversity_simpson":
            counts = Counter(r[-1] for r in rows if method == "all" or Fraction(r[0]) < 6)
            x = [counts[g] for g in GROUPS]
            assert x == ([50, 50, 50] if method == "all" else [50, 26, 7])
        else:
            x = [Fraction(r[FIELDS.index(field)]) for r in rows]
        expected = _reference(name, method, x, labels, evidence)
        limits = {k: _tolerance(name, k, v) for k, v in expected.items()}
        evidence.update(reference={k: str(v) for k, v in expected.items()},
                        tolerance={k: float(v) for k, v in limits.items()})
        cls = _step(name)
        assert Path(inspect.getfile(cls)).resolve() == source
        assert (cls.definition["id"], cls.definition["version"]) == (name, version)
        actual = _run(cls(), name, field, method, x, labels, evidence)
        evidence["actual"] = {k: v if math.isfinite(v) else str(v) for k, v in actual.items()}
        assert actual.keys() == expected.keys() and all(math.isfinite(v) for v in actual.values())
        delta = {k: abs(Fraction(actual[k]) - v) for k, v in expected.items()}
        evidence["absolute_error"] = {k: float(v) for k, v in delta.items()}
        if name == "diversity_simpson":
            evidence["error_vs_dominance"] = float(abs(Fraction(actual["simpson"]) - Fraction(evidence["dominance"])))
            assert evidence["error_vs_dominance"] > float(limits["simpson"])
        evidence["out_of_tolerance"] = [k for k in delta if delta[k] > limits[k]]
        assert not evidence["out_of_tolerance"]
        assert sha256(source.read_bytes()).hexdigest() == evidence["source_sha256"]
    except Exception as error:
        evidence["failure"] = type(error).__name__
        raise
    finally:
        request.node.user_properties.append(("seed_observation", json.dumps(evidence, sort_keys=True, allow_nan=False)))

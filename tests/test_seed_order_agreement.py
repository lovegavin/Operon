"""Synthetic order scores for legacy numeric units. See docs/protocol/capsule-run.md."""

from fractions import Fraction
from hashlib import sha256
import inspect
from itertools import combinations
import json
from math import comb
from pathlib import Path
from statistics import mean

import numpy as np
import pytest

from src.core import Form, StepError
from src.task.step.steps import _agreement68_common
from src.task.step.steps.brennan_prediger import BrennanPredigerStep
from src.task.step.steps.conger_kappa import CongerKappaStep
from src.task.step.steps.gwet_ac1 import GwetAc1Step
from src.task.step.steps.krippendorff_alpha import KrippendorffAlphaStep


ROOT = Path(__file__).resolve().parents[1]
ALPHA = "krippendorff_alpha"
STEPS = {"brennan_prediger": BrennanPredigerStep, "gwet_ac1": GwetAc1Step,
         "conger_kappa": CongerKappaStep, ALPHA: KrippendorffAlphaStep}
ORDERS = [[0, 0, 0], [0, 0, 1], [0, 1, 3], [1, 1, 1], [3, 3, 1], [0, 0, 0]]
SCORES = {
    "orders": ORDERS, "transposed": ORDERS, "same_order": ORDERS, "same_judge": ORDERS,
    "missing": [ORDERS[0], [None, 0, 1], *ORDERS[2:]],
    "sparse_judge": [[0, 0, None], [1, 1, None], [3, 3, 0]],
    "singleton": [[0, 0, None], [1, 1, None], [3, None, None]],
    "constant": [[1, 1], [1, 1]],
    "no_pairs": [[0, None], [1, None]],
    "zero_expected": [[0, 0], [1, None]],
}


class _Context(dict):
    def __init__(self, params):
        self.step_params = params.copy()


def _reference(name, scores, interval):
    rows = [[v for v in row if v is not None] for row in scores]
    categories = {v for row in rows for v in row}
    counts = dict(n_subjects=len(rows), n_raters=len(scores[0]), n_categories=len(categories))
    if name == ALPHA:
        # Only pairable orders contribute. Compare unordered pairs within orders and in the pooled sample.
        def gap(values):
            total = sum((a - b) ** 2 if interval else int(a != b) for a, b in combinations(values, 2))
            return Fraction(total, len(values) - 1)

        paired = [row for row in rows if len(row) > 1]
        pooled = [v for row in paired for v in row]
        return dict(alpha=1 - sum(map(gap, paired)) / gap(pooled), **counts)

    pa = mean(Fraction(sum(a == b for a, b in combinations(r, 2)), comb(len(r), 2)) for r in rows)
    if name == "brennan_prediger":
        pe = Fraction(1, len(categories))
    elif name == "gwet_ac1":
        shares = [mean(Fraction(row.count(v), len(row)) for row in rows) for v in categories]
        pe = sum(p * (1 - p) for p in shares) / (len(categories) - 1)
    else:
        assert name == "conger_kappa"
        judges = [[v for v in col if v is not None] for col in zip(*scores, strict=True)]
        pe = mean(Fraction(sum(a == b for a in x for b in y), len(x) * len(y)) for x, y in combinations(judges, 2))
    return {name: (pa - pe) / (1 - pe), "pa": pa, "pe": pe, **counts}


def _rejection(name, case):
    if case.startswith("same_"):
        return "distinct"
    if case == "singleton" and name != ALPHA:
        return "each subject needs at least two ratings"
    if case == "sparse_judge" and name == "conger_kappa":
        return "each rater needs at least two ratings"
    return {"constant": "at least two distinct", "no_pairs": "no pairable ratings",
            "zero_expected": "expected disagreement is zero"}.get(case)


CASES = [(name, case, False) for name in STEPS for case in SCORES
         if name == ALPHA or case not in ("no_pairs", "zero_expected")]
CASES += [(ALPHA, case, True) for case in ("orders", "transposed", "missing", "sparse_judge", "singleton")]


@pytest.mark.parametrize("name,case,interval", CASES)
def test_seed_order_agreement(name, case, interval, request):
    cls = STEPS[name]
    sources = {name: cls}
    if name != ALPHA:
        sources["_agreement68_common"] = _agreement68_common
    hashes = {}
    for key, obj in sources.items():
        path = ROOT / "library/seed/src/task/step/steps" / (key + ".py")
        assert Path(inspect.getfile(obj)).resolve() == path
        hashes[path.relative_to(ROOT).as_posix()] = sha256(path.read_bytes()).hexdigest()
    assert cls.definition["id"] == name
    dims = ["order", "judge"]
    params = dict(subject_dim="order", rater_dim="judge", output="out")
    if case.startswith("same_"):
        params["subject_dim"] = params["rater_dim"] = case.removeprefix("same_")
    if interval:
        params["level"] = "interval"
    data = np.asarray(SCORES[case], dtype=np.float64)
    if case == "transposed":
        data, dims = data.T, dims[::-1]
    labels = {d: {str(i): i for i in range(n)} for d, n in zip(dims, data.shape, strict=True)}
    form = Form(data.copy(), dims.copy(), labels, info={"missing_code": np.nan})
    form.validate()
    step, ctx = cls(), _Context(params)
    error = _rejection(name, case)
    proof = dict(operator=name, version=cls.definition["version"], source_sha256=hashes, case=case,
                 params=params, order_by_judge=SCORES[case], missing="null as NaN", dims=dims,
                 scope="legacy_seed_numeric_unit", acceptance=False, synthetic=True, expected_error=error)
    try:
        if error:
            with pytest.raises(StepError, match=error) as caught:
                step.run(ctx, [form])
                proof["unexpected_result"] = step.export(ctx)
            proof["error"] = str(caught.value)
            assert not ctx
        else:
            expected = _reference(name, SCORES[case], interval)
            proof["exact"] = {k: str(v) for k, v in expected.items()}
            step.run(ctx, [form])
            assert set(ctx) == {"out"}
            out = ctx["out"]
            out.validate()
            actual = dict(step.export(ctx))
            proof.update(actual=actual.copy(), values=out.data.tolist(), labels=out.labels)
            if name == ALPHA:
                assert actual.pop("level") == out.info["level"] == ("interval" if interval else "nominal")
            keys = ["ac1" if k == "gwet_ac1" else k for k in expected]
            assert out.dims == ["metric", "statistic"] and out.data.shape == (1, len(keys))
            assert out.labels == {"metric": {name: 0}, "statistic": {k: i for i, k in enumerate(keys)}}
            assert actual == dict(zip(expected, out.data[0], strict=True))
            assert actual == pytest.approx({k: float(v) for k, v in expected.items()}, abs=1e-14, rel=1e-13)
        assert form.dims == dims and np.array_equal(form.data, data, equal_nan=True)
    finally:
        request.node.user_properties.append(("seed_agreement", json.dumps(proof, sort_keys=True, allow_nan=False)))

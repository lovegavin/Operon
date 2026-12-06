"""Regression checks for the decision-curve export of the DCA operator.

FIX-005: ``DcaStep`` built each report row as
``[net_benefit, treat_all, treat_none, true_positive, false_positive, n]`` but
exported the arrays one column later (``row[1]`` ... ``row[5]``).  The step
report therefore labelled the treat-all curve as ``net_benefit``, reported the
constant ``treat_none`` placeholder as ``treat_all``, and shifted
``true_positive``/``false_positive``/``n`` by one position -- a model that was
never evaluated still looked like a decision curve.
"""
from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.steps.dca import DcaStep


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


def _input(outcome, probability):
    outcome = np.asarray(outcome, dtype=float)
    probability = np.asarray(probability, dtype=float)
    data = np.column_stack([outcome, probability])
    return Form(
        data=data,
        dims=["sample", "feature"],
        labels={
            "sample": {f"s{i}": i for i in range(data.shape[0])},
            "feature": {"y1": 0, "risk": 1},
        },
        info={"missing_code": np.nan},
    )


def _run(outcome, probability, **extra):
    params = {
        "sample_dim": "sample",
        "feature_dim": "feature",
        "outcome_label": "y1",
        "probability_label": "risk",
        "output": "out",
        "threshold_start": 0.05,
        "threshold_stop": 0.95,
        "threshold_step": 0.05,
    }
    params.update(extra)
    ctx = Ctx(params)
    step = DcaStep()
    step.run(ctx, [_input(outcome, probability)])
    return step, ctx["out"], step.export(ctx)


def _independent(outcome, probability, thresholds):
    outcome = np.asarray(outcome, dtype=float)
    probability = np.asarray(probability, dtype=float)
    n = outcome.size
    prevalence = outcome.mean()
    rows = []
    for threshold in thresholds:
        predicted = probability >= threshold
        tp = int(np.sum(predicted & (outcome == 1.0)))
        fp = int(np.sum(predicted & (outcome == 0.0)))
        odds = threshold / (1.0 - threshold)
        rows.append(
            [
                tp / n - (fp / n) * odds,
                prevalence - (1.0 - prevalence) * odds,
                0.0,
                tp,
                fp,
                n,
            ]
        )
    return np.asarray(rows, dtype=float)


def _graded():
    """A non-binary risk score over 186 samples with a realistic prevalence."""
    rng = np.random.default_rng(20261201)
    outcome = np.where(rng.random(186) < 0.35, 1.0, 0.0)
    # scores overlap the outcome but are not a perfect separation
    probability = np.clip(0.25 * outcome + rng.random(186) * 0.75, 0.01, 0.99)
    return outcome, probability


def test_export_matches_form_metric_axis():
    outcome, probability = _graded()
    step, form, exported = _run(outcome, probability)
    axis = form.labels["metric"] if "metric" in form.labels else form.labels["statistic"]
    expected = _independent(outcome, probability, np.asarray(exported["thresholds"]))
    names = ["net_benefit", "treat_all", "treat_none", "true_positive", "false_positive"]
    for offset, name in enumerate(names):
        column = np.asarray(form.data[:, axis[name]], dtype=float)
        np.testing.assert_allclose(column, expected[:, offset], rtol=0, atol=1e-12)
        np.testing.assert_allclose(
            np.asarray(exported[name], dtype=float), column, rtol=0, atol=1e-12
        )
    assert axis["n"] == 5
    assert float(exported["n"]) == float(outcome.size)


def test_net_benefit_is_not_the_treat_all_curve():
    """A graded score must beat treat-all somewhere in the middle of the grid."""
    outcome, probability = _graded()
    _, _, exported = _run(outcome, probability)
    net = np.asarray(exported["net_benefit"], dtype=float)
    treat_all = np.asarray(exported["treat_all"], dtype=float)
    difference = np.abs(net - treat_all)
    assert difference.max() > 1e-3, difference.max()
    # the model treats fewer subjects than "treat all" at the top of the grid
    assert min(exported["true_positive"]) < outcome.sum()


def test_treat_none_is_zero_and_counts_are_consistent():
    outcome, probability = _graded()
    _, _, exported = _run(outcome, probability)
    np.testing.assert_allclose(np.asarray(exported["treat_none"], dtype=float), 0.0)
    tp = np.asarray(exported["true_positive"], dtype=float)
    fp = np.asarray(exported["false_positive"], dtype=float)
    assert tp.max() <= outcome.sum()
    assert fp.max() <= outcome.size - outcome.sum()
    for value in exported["false_positive"]:
        assert value < outcome.size

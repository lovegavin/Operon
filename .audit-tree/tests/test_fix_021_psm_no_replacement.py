"""FIX-021: propensity-score matching without replacement, counts and balance."""

from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.steps.propensity_score_matching import PropensityScoreMatchingStep


class Ctx(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params


def _form(n_treated=100, n_controls=50, seed=21):
    rng = np.random.default_rng(seed)
    n = n_treated + n_controls
    x1 = np.concatenate([rng.normal(0.0, 1.0, n_treated), rng.normal(0.0, 1.0, n_controls)])
    x2 = rng.normal(0.0, 1.0, n)
    t = np.concatenate([np.ones(n_treated), np.zeros(n_controls)])
    y = 5.0 + 3.0 * t + 2.0 * x1 + 0.5 * x2 + rng.normal(0.0, 0.1, n)
    order = rng.permutation(n)
    columns = {"x1": x1[order], "x2": x2[order], "t": t[order], "y": y[order]}
    names = list(columns)
    data = np.column_stack([columns[name] for name in names])
    return Form(
        data=data,
        dims=["row", "field"],
        labels={
            "row": {f"r{index}": index for index in range(n)},
            "field": {name: index for index, name in enumerate(names)},
        },
    )


def _ctx(**overrides):
    params = {
        "output": "out",
        "treatment_column": "t",
        "outcome_column": "y",
        "covariate_columns": "x1,x2",
        "caliper": 0.2,
    }
    params.update(overrides)
    return Ctx(params)


def _summary(step, ctx):
    summary = step.export(ctx)
    assert summary, "the step must export its matched-sample diagnostics"
    return summary


def test_one_to_one_matching_never_reuses_a_control():
    form = _form()
    ctx = _ctx()
    step = PropensityScoreMatchingStep()
    step.run(ctx, [form])
    summary = _summary(step, ctx)

    # 100 treated units but only 50 controls: at most 50 disjoint pairs.
    assert summary["n_matched"] == 50
    assert summary["n_matched_treatment"] == 50
    assert summary["n_matched_control"] == 50
    assert summary["reused_controls"] == 0
    assert summary["n_matched_control"] <= 50
    assert summary["n_treated"] == 100
    assert abs(summary["att"] - 3.0) < 1.0

    out = ctx["out"]
    columns = {name: index for name, index in out.labels["statistic"].items()}
    assert columns["reused_controls"] == 8
    assert float(out.data[0, columns["reused_controls"]]) == 0.0
    assert float(out.data[0, columns["n_matched_control"]]) == 50.0


def test_replacement_true_keeps_the_old_with_replacement_behaviour():
    form = _form()
    ctx = _ctx(replacement=True)
    step = PropensityScoreMatchingStep()
    step.run(ctx, [form])
    summary = _summary(step, ctx)

    assert summary["n_matched"] == 100
    assert summary["n_matched_control"] <= 50
    assert summary["reused_controls"] > 0
    assert summary["n_matched"] > summary["n_matched_control"]


def test_control_pool_exhaustion_caps_the_matched_count():
    form = _form(n_treated=10, n_controls=3)
    ctx = _ctx()
    step = PropensityScoreMatchingStep()
    step.run(ctx, [form])
    summary = _summary(step, ctx)

    assert summary["n_matched"] <= 3
    assert summary["n_matched_control"] == summary["n_matched"]
    assert summary["reused_controls"] == 0


def test_balance_table_reports_before_and_after_smd():
    form = _form()
    ctx = _ctx()
    step = PropensityScoreMatchingStep()
    step.run(ctx, [form])
    summary = _summary(step, ctx)

    before = summary["balance_before"]
    after = summary["balance_after"]
    assert list(before) == ["x1", "x2"]
    assert list(after) == ["x1", "x2"]
    for value in list(before.values()) + list(after.values()):
        assert np.isfinite(value)

    info = ctx["out"].info
    assert info["balance_before"] == before
    assert info["balance_after"] == after
    assert info["replacement"] is False

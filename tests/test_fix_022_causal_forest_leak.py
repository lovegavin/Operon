"""FIX-022: the causal-forest operators must not leak the outcome into X."""

from __future__ import annotations

import pytest

pytest.importorskip("econml", reason="econml is provided by the causal environment, not the app runtime")

import numpy as np

from src.core import Form
from src.task.step.steps import _b92_common
from src.task.step.steps.causal_forest_ate import CausalForestAteStep
from src.task.step.steps.causal_forest_cate import CausalForestCateStep
from src.task.step.steps.causal_forest_importance import CausalForestImportanceStep


class Ctx(dict):
    """Minimal step context: a dict with ``step_params``."""

    def __init__(self, params):
        super().__init__()
        self.step_params = params


def _form(rows=200):
    """T57-shaped table: ``outcome``/``treatment`` duplicate ``y``/``t``."""
    rng = np.random.default_rng(11)
    x1 = rng.normal(0.0, 1.0, rows)
    x2 = rng.normal(0.0, 1.0, rows)
    t = rng.integers(0, 2, rows).astype(float)
    # The outcome is a deterministic linear function of the covariates plus a
    # constant treatment effect (no noise): only a leaked outcome copy can make
    # the nuisance regression fit it exactly.
    y = 1.0 + 2.0 * t + 1.5 * x1 - 0.5 * x2
    columns = {
        "x1": x1,
        "x2": x2,
        "t": t,
        "y": y,
        "outcome": y.copy(),
        "treatment": t.copy(),
    }
    names = list(columns)
    data = np.column_stack([columns[name] for name in names])
    return Form(
        data=data,
        dims=["row", "field"],
        labels={
            "row": {f"r{index}": index for index in range(rows)},
            "field": {name: index for index, name in enumerate(names)},
        },
    )


def _ctx(output, **overrides):
    params = {
        "output": output,
        "y_column": "y",
        "t_column": "t",
        "n_estimators": 40,
        "min_samples_leaf": 5,
        "max_depth": 3,
        "seed": 7,
    }
    params.update(overrides)
    return Ctx(params)


def test_design_drops_leaked_outcome_and_treatment_columns():
    form = _form()
    y = _b92_common.column(form, "y")
    t = _b92_common.column(form, "t")

    x, kept, dropped = _b92_common.design(
        form, {"y", "t"}, outcome=y, treatment=t
    )

    assert kept == ["x1", "x2"]
    assert dropped == ["outcome", "treatment"]
    assert x.shape == (form.data.shape[0], 2)


def test_design_rejects_a_table_without_covariates():
    form = _form()
    y = _b92_common.column(form, "y")
    t = _b92_common.column(form, "t")

    try:
        _b92_common.design(form, {"x1", "x2"}, outcome=y, treatment=t)
    except ValueError as error:
        assert "no covariates left" in str(error)
    else:  # pragma: no cover - the branch must raise
        raise AssertionError("design() kept leaked outcome/treatment columns")


def test_ate_stays_nonzero_when_the_outcome_is_duplicated():
    form = _form()
    ctx = _ctx("ate_out")

    step = CausalForestAteStep()
    step.run(ctx, [form])
    summary = step.export(ctx)

    assert summary["features"] == ["x1", "x2"]
    assert summary["dropped_columns"] == ["outcome", "treatment"]
    assert summary["residual_sd"] > 1e-6
    assert abs(summary["ate"]) > 1e-3
    assert abs(summary["ate"] - 2.0) < 1.0


def test_cate_effects_are_not_collapsed_to_zero():
    form = _form()
    ctx = _ctx("cate_out")

    step = CausalForestCateStep()
    step.run(ctx, [form])
    effects = ctx["cate_out"].data[:, 0]

    assert np.all(np.isfinite(effects))
    assert float(np.std(effects, ddof=1)) > 1e-6
    assert abs(float(np.mean(effects)) - 2.0) < 1.0
    assert step.export(ctx)["residual_sd"] > 1e-6


def test_forest_parameters_are_forwarded_to_econml(monkeypatch):
    import econml.dml

    captured = []

    class FakeForest:
        def __init__(self, **kwargs):
            captured.append(kwargs)
            self.width = 0

        def fit(self, y, t, X):
            self.width = np.asarray(X).shape[1]
            return self

        def ate(self, X):
            return np.full(len(X), 2.0)

        def ate_interval(self, X, alpha=0.05):
            return 1.5, 2.5

        def ate_inference(self, X):
            return None

        def effect(self, X):
            return np.full(len(X), 2.0)

        def effect_interval(self, X, alpha=0.05):
            values = np.full(len(X), 2.0)
            return values - 1.0, values + 1.0

        @property
        def feature_importances_(self):
            return np.full(self.width, 1.0 / self.width)

    monkeypatch.setattr(econml.dml, "CausalForestDML", FakeForest)

    steps = [
        ("ate_out", CausalForestAteStep()),
        ("cate_out", CausalForestCateStep()),
        ("importance_out", CausalForestImportanceStep()),
    ]
    for output, step in steps:
        ctx = _ctx(output, n_estimators=25, min_samples_leaf=7, max_depth=6)
        step.run(ctx, [_form()])
        kwargs = captured[-1]

        assert kwargs["max_depth"] == 6
        assert kwargs["n_estimators"] == 25
        assert kwargs["min_samples_leaf"] == 7
        assert kwargs["random_state"] == 7
        assert kwargs["discrete_treatment"] is True
        assert step.export(ctx)["max_depth"] == 6


def test_importance_ignores_the_duplicated_outcome_column(monkeypatch):
    import econml.dml

    captured = []

    class FakeForest:
        def __init__(self, **kwargs):
            captured.append(kwargs)

        def fit(self, y, t, X):
            self.width = np.asarray(X).shape[1]
            return self

        @property
        def feature_importances_(self):
            return np.full(self.width, 1.0 / self.width)

    monkeypatch.setattr(econml.dml, "CausalForestDML", FakeForest)

    form = _form()
    ctx = _ctx("importance_out")
    step = CausalForestImportanceStep()
    step.run(ctx, [form])
    summary = step.export(ctx)

    assert summary["features"] == ["x1", "x2"]
    assert summary["dropped_columns"] == ["outcome", "treatment"]
    assert ctx["importance_out"].data.shape == (2, 2)

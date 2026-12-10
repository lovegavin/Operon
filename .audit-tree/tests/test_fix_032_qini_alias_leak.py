"""FIX-032: the Qini curve must ignore alias copies of the outcome/treatment.

``lalonde.csv`` carries both ``re78``/``outcome`` and ``treat``/``treatment``.
The pre-fix code only removed columns *by name*, so the alias copies entered the
covariate matrix; both nuisance regressions then fitted the outcome exactly and
every uplift value collapsed to floating-point noise, which made the ranking
— and therefore the whole curve — meaningless.
"""

from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.steps.uplift_qini_curve import UpliftQiniCurveStep


class Ctx(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params


def _lalonde_like(n=200, seed=3, with_aliases=True):
    rng = np.random.default_rng(seed)
    treat = np.zeros(n)
    treat[::2] = 1.0
    age = rng.integers(18, 60, n).astype(float)
    education = rng.integers(8, 16, n).astype(float)
    black = rng.integers(0, 2, n).astype(float)
    # Heterogeneous effect: younger participants gain more.
    effect = 8000.0 - 120.0 * age
    outcome = 4000.0 + 500.0 * education + effect * treat + rng.normal(0, 900, n)
    columns = {
        "id": np.arange(n, dtype=float),
        "age": age,
        "education": education,
        "black": black,
        "treatment": treat,
        "outcome": outcome,
    }
    if with_aliases:
        columns["treat"] = treat.copy()
        columns["re78"] = outcome.copy()
    names = list(columns)
    return Form(
        data=np.column_stack([columns[name] for name in names]),
        dims=["row", "field"],
        labels={
            "row": {f"r{index}": index for index in range(n)},
            "field": {name: index for index, name in enumerate(names)},
        },
    )


def _ctx(n_bins=10):
    return Ctx({"output": "out", "n_bins": n_bins, "row_dim": "row", "field_dim": "field"})


def _run(form, n_bins=10):
    ctx = _ctx(n_bins)
    step = UpliftQiniCurveStep()
    step.run(ctx, [form])
    return step, ctx["out"]


def test_alias_columns_are_dropped_from_the_design():
    step, _ = _run(_lalonde_like())
    summary = step.export({})
    assert set(summary["dropped_columns"]) == {"re78", "treat"}
    assert set(summary["covariates"]) == {"age", "education", "black"}
    assert summary["residual_sd"] > 100.0


def test_uplift_is_not_degenerate_with_alias_columns():
    step, out = _run(_lalonde_like())
    summary = step.export({})
    gains = np.asarray(summary["uplift_sum"], dtype=float)
    assert np.all(np.isfinite(gains))
    # The pre-fix operator produced residual sd ~4e-11 and gains within 1e-9 of
    # each other; a meaningful curve spans a wide range of cumulative gains.
    assert float(np.ptp(gains)) > 1000.0


def test_ranking_is_driven_by_the_heterogeneous_effect():
    step, out = _run(_lalonde_like())
    summary = step.export({})
    gains = np.asarray(summary["uplift_sum"], dtype=float)
    fractions = np.asarray(summary["fractions"], dtype=float)
    # Targeting the most responsive decile must pay off much better than
    # treating everybody: the cumulative gain starts high and decays towards
    # the unconditional average effect as the targeted fraction approaches 1.
    assert gains[0] > gains[-1] + 1000.0
    assert float(np.max(gains)) < 1e5  # a real effect, not a degenerate fit
    assert abs(fractions[-1] - 1.0) < 1e-12


def test_table_without_alias_columns_still_runs():
    step, out = _run(_lalonde_like(with_aliases=False))
    summary = step.export({})
    assert summary["dropped_columns"] == []
    assert set(summary["covariates"]) == {"age", "education", "black"}
    assert out.data.shape[0] == 10

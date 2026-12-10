"""FIX-023: the uplift Qini curve must report cumulative gain over (0, 1]."""

from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.steps.uplift_qini_curve import UpliftQiniCurveStep


class Ctx(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params


def _form(n=100, constant_effect=5.0, constant_covariate=False):
    """All-positive, homogenous uplift: ``y = 2 + 5 * treatment``."""
    treatment = np.zeros(n)
    treatment[::2] = 1.0
    x1 = np.zeros(n) if constant_covariate else np.linspace(-1.0, 1.0, n)
    outcome = 2.0 + constant_effect * treatment
    columns = {
        "id": np.arange(n, dtype=float),
        "treatment": treatment,
        "outcome": outcome,
        "x1": x1,
    }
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


def _ctx(n_bins=10):
    return Ctx({"output": "out", "n_bins": n_bins, "row_dim": "row", "field_dim": "field"})


def test_qini_is_monotone_and_reaches_fraction_one():
    ctx = _ctx()
    step = UpliftQiniCurveStep()
    step.run(ctx, [_form()])
    out = ctx["out"]
    summary = step.export(ctx)

    fraction = out.data[:, 0]
    uplift_sum = out.data[:, 1]
    qini = out.data[:, 2]

    assert len(fraction) == 10
    assert np.all(np.diff(fraction) > 0)
    assert 0.0 < fraction[0] < 1.0
    assert fraction[-1] == 1.0
    assert np.all(np.diff(qini) > 0)
    assert abs(float(qini[-1]) - 5.0) < 1e-6
    # The Qini value is the cumulative gain, not the mean uplift divided by the
    # targeted fraction.
    assert np.allclose(qini, uplift_sum * fraction, atol=1e-9)
    assert float(qini[0]) < float(uplift_sum[0] / fraction[0])
    assert summary["fractions"][-1] == 1.0


def test_fractions_cover_the_last_sample_for_an_uneven_sample_count():
    ctx = _ctx()
    step = UpliftQiniCurveStep()
    step.run(ctx, [_form(n=37)])
    fractions = ctx["out"].data[:, 0]

    assert len(fractions) == 10
    assert np.all(np.diff(fractions) > 0)
    assert fractions[-1] == 1.0
    assert abs(float(fractions[0]) - 4.0 / 37.0) < 1e-8


def test_tied_uplift_values_keep_input_order_and_are_reported():
    ctx = _ctx()
    step = UpliftQiniCurveStep()
    step.run(ctx, [_form(n=20, constant_covariate=True)])
    summary = step.export(ctx)

    assert summary["n_ties"] == 19
    assert "stable" in summary["tie_handling"]
    assert "input row order" in summary["tie_handling"]
    assert summary["counts"][-1] == 20

    # Deterministic: the same input produces the same curve.
    second = _ctx()
    again = UpliftQiniCurveStep()
    again.run(second, [_form(n=20, constant_covariate=True)])
    assert again.export(second)["qini"] == summary["qini"]

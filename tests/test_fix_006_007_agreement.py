"""Regression checks for Cohen's kappa weights and odds-ratio correction reports.

FIX-006: `cohens_kappa` forwarded the metric names ``linear`` / ``quadratic``
straight into ``statsmodels.stats.inter_rater.cohens_kappa``, which expects an
ndarray disagreement matrix, so both weighted modes raised
``could not convert string to float: 'linear'``.

FIX-007: `odds_ratio` computed the Haldane-Anscombe correction conditionally (the
standard behaviour) but exported only the applied flag, so a table without zero
cells reported ``correction: "none"`` and hid the requested setting.
"""
from __future__ import annotations

import numpy as np
import pytest

from src.core import Form
from src.task.step.steps.cohens_kappa import CohensKappaStep
from src.task.step.steps.odds_ratio import OddsRatioStep


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


def _table(rows, cols, values):
    return Form(
        data=np.asarray(values, dtype=float),
        dims=[rows, cols],
        labels={rows: {f"r{i}": i for i in range(len(values))},
                cols: {f"c{j}": j for j in range(len(values[0]))}},
        info={"missing_code": np.nan},
    )


def _reference_kappa(table, mode):
    from statsmodels.stats.inter_rater import cohens_kappa as sm_kappa
    return sm_kappa(np.asarray(table, dtype=float), wt=mode,
                    weights=np.arange(np.asarray(table).shape[0], dtype=float),
                    return_results=True)


@pytest.mark.parametrize("mode", ["linear", "quadratic"])
def test_cohens_kappa_accepts_metric_names(mode):
    table = _table("rater_a", "rater_b", [[30, 3, 0], [2, 25, 5], [0, 4, 20]])
    ctx = Ctx({"weights": mode, "row_dim": "rater_a", "col_dim": "rater_b", "output": "kappa_out"})
    step = CohensKappaStep()
    step.run(ctx, [table])
    out = ctx["kappa_out"]
    assert np.isfinite(out.data).all()

    expected = _reference_kappa(table.data, mode)
    assert out.data[0, 0] == pytest.approx(expected.kappa, rel=1e-6, abs=1e-9)
    assert out.data[3, 0] == pytest.approx(expected.pvalue_two_sided, rel=1e-6, abs=1e-12)
    assert step._export["weights"] == mode


def test_cohens_kappa_weighted_differs_from_unweighted():
    table = _table("rater_a", "rater_b", [[30, 3, 0], [2, 25, 5], [0, 4, 20]])
    values = {}
    for mode in ("none", "linear", "quadratic"):
        ctx = Ctx({"weights": mode, "row_dim": "rater_a", "col_dim": "rater_b", "output": "kappa_out"})
        step = CohensKappaStep()
        step.run(ctx, [table])
        values[mode] = float(ctx["kappa_out"].data[0, 0])
    assert values["linear"] > values["none"]
    assert values["quadratic"] >= values["linear"]


def test_cohens_kappa_rejects_unknown_metric():
    table = _table("rater_a", "rater_b", [[2, 1], [1, 2]])
    ctx = Ctx({"weights": "cubic", "row_dim": "rater_a", "col_dim": "rater_b", "output": "kappa_out"})
    with pytest.raises(Exception) as exc:
        CohensKappaStep().run(ctx, [table])
    assert "weights must be" in str(exc.value)


def test_odds_ratio_reports_requested_and_applied_correction():
    # No zero cells: Haldane is not needed, but the request must still be visible.
    table = _table("row", "col", [[10, 5], [4, 12]])
    ctx = Ctx({"correction": "haldane", "row_dim": "row", "col_dim": "col", "output": "or_out"})
    step = OddsRatioStep()
    step.run(ctx, [table])
    assert step._export_data["correction"] == "haldane"
    assert step._export_data["correction_applied"] is False
    assert ctx["or_out"].info["correction"] == "haldane"
    assert ctx["or_out"].info["correction_applied"] is False

    # A zero cell forces the +0.5 correction; the applied flag flips.
    zero = _table("row", "col", [[10, 0], [4, 12]])
    ctx = Ctx({"correction": "haldane", "row_dim": "row", "col_dim": "col", "output": "or_out"})
    step = OddsRatioStep()
    step.run(ctx, [zero])
    assert step._export_data["correction_applied"] is True
    expected = (10.5 * 12.5) / (0.5 * 4.5)
    assert step._export_data["odds_ratio"] == pytest.approx(expected, rel=1e-12)

    # Opting out is reported faithfully; a zero cell then fails loudly instead of
    # silently producing an infinite odds ratio.
    ctx = Ctx({"correction": "none", "row_dim": "row", "col_dim": "col", "output": "or_out"})
    step = OddsRatioStep()
    step.run(ctx, [table])
    assert step._export_data["correction"] == "none"
    assert step._export_data["correction_applied"] is False
    with pytest.raises(Exception) as exc:
        OddsRatioStep().run(Ctx({"correction": "none", "row_dim": "row", "col_dim": "col",
                                 "output": "or_out"}), [zero])
    assert "must be positive" in str(exc.value)

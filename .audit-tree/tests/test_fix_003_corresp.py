"""Regression checks for the correspondence-analysis eigenvalue/proportion contract.

FIX-003: `corresp` used to report singular values under the key `eigenvalues` and
dropped `proportions` from its export, so a task consuming the exported artifact
could not recover the per-axis inertia or its share of total inertia.
"""
from __future__ import annotations

import numpy as np
import pytest

from src.core import Form
from src.task.step.steps.corresp import CorrespStep
from src.task.step.steps.correspondence_analysis import CorrespondenceAnalysisStep


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


def _form(values, row_dim="row", column_dim="column"):
    values = np.asarray(values, dtype=float)
    form = Form(
        data=values,
        dims=[row_dim, column_dim],
        labels={
            row_dim: {f"r{i}": i for i in range(values.shape[0])},
            column_dim: {f"c{j}": j for j in range(values.shape[1])},
        },
        info={"missing_code": np.nan},
    )
    form.validate()
    return form


def _run(step, form, params):
    ctx = Ctx(params)
    step.run(ctx, [form])
    return step.export(ctx), ctx[params.get("output", step.name)]


def _expected_inertia(values):
    table = np.asarray(values, dtype=float)
    total = table.sum()
    row_mass = table.sum(axis=1) / total
    col_mass = table.sum(axis=0) / total
    residual = table / total - np.outer(row_mass, col_mass)
    standard = residual / np.sqrt(np.outer(row_mass, col_mass))
    singular = np.linalg.svd(standard, compute_uv=False)
    return singular, singular ** 2, float(np.sum(singular ** 2))


@pytest.mark.parametrize(
    "values",
    [
        [[10.0, 20.0], [30.0, 40.0]],
        [
            [196.0, 224.0, 80.0],
            [166.0, 250.0, 60.0],
            [120.0, 150.0, 30.0],
            [90.0, 100.0, 20.0],
        ],
    ],
)
def test_corresp_reports_inertia_shared_and_proportions(values):
    form = _form(values)
    exported, output = _run(CorrespStep(), form.copy() if hasattr(form, "copy") else form,
                            {"n_components": 2, "output": "ca"})
    singular, inertia, total_inertia = _expected_inertia(values)
    n = min(2, singular.size)

    assert exported["total_inertia"] == pytest.approx(total_inertia, rel=1e-10)
    assert exported["singular_values"] == pytest.approx(singular[:n].tolist(), rel=1e-10)
    assert exported["inertia"] == pytest.approx(inertia[:n].tolist(), rel=1e-10)
    assert exported["eigenvalues"] == pytest.approx(inertia[:n].tolist(), rel=1e-10)
    assert exported["proportions"] == pytest.approx((inertia[:n] / total_inertia).tolist(), rel=1e-10)
    assert sum(exported["proportions"]) == pytest.approx(1.0, abs=1e-12) or n < singular.size

    info = output.info
    assert info["eigenvalues"] == pytest.approx(inertia[:n].tolist(), rel=1e-10)
    assert info["singular_values"] == pytest.approx(singular[:n].tolist(), rel=1e-10)
    assert info["proportions"] == pytest.approx(exported["proportions"], rel=1e-10)
    assert len(info["column_labels"]) == len(values[0])


def test_corresp_eigenvalues_are_not_singular_values():
    values = [[10.0, 20.0], [30.0, 40.0]]
    exported, _ = _run(CorrespStep(), _form(values), {"n_components": 2, "output": "ca"})
    assert max(abs(a - b) for a, b in zip(exported["eigenvalues"], exported["singular_values"])) > 1e-3


def test_corresp_matches_correspondence_analysis():
    values = [
        [196.0, 224.0, 80.0],
        [166.0, 250.0, 60.0],
        [120.0, 150.0, 30.0],
        [90.0, 100.0, 20.0],
    ]
    legacy, _ = _run(CorrespStep(), _form(values), {"n_components": 2, "output": "ca"})
    newer, _ = _run(CorrespondenceAnalysisStep(), _form(values), {"components": 2, "output": "ca2"})
    n = len(legacy["singular_values"])
    assert legacy["singular_values"] == pytest.approx(newer["singular_values"][:n], rel=1e-9)
    assert legacy["inertia"] == pytest.approx(newer["inertia"][:n], rel=1e-9)
    assert legacy["total_inertia"] == pytest.approx(newer["total_inertia"], rel=1e-9)
    assert legacy["proportions"] == pytest.approx(newer["explained"][:n], rel=1e-9)

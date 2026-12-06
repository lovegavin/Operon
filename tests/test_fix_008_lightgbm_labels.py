# -*- coding: utf-8 -*-
"""FIX-008: lightgbm_classifier must accept non-zero-based class labels.

Before the fix the operator indexed ``predict_proba`` with the raw label value
and raised ``IndexError: index 3 is out of bounds for axis 1 with size 3`` for
the three-cultivar wine table (labels 1/2/3). The tests below pin the fixed
behaviour: any label encoding works, and the log-loss picks the probability of
the row own class.
"""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("lightgbm")

from src.core import Form  # noqa: E402
from src.core.errors import StepError  # noqa: E402
from src.task.step.steps.lightgbm_classifier import LightgbmClassifierStep  # noqa: E402

RNG = np.random.default_rng(7)


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


def _table(y_values: np.ndarray, n_features: int = 3) -> Form:
    """Feature table whose last column holds the (arbitrary) class labels."""
    x = RNG.normal(size=(y_values.size, n_features))
    x[:, 0] += y_values.astype(float) * 1.5
    columns = np.column_stack([x, y_values.astype(float)])
    names = [f"f{i}" for i in range(n_features)] + ["label"]
    return Form(
        data=columns,
        dims=["sample", "feature"],
        labels={
            "sample": {f"s{i}": i for i in range(columns.shape[0])},
            "feature": {name: i for i, name in enumerate(names)},
        },
        info={"missing_code": np.nan},
    )


def _run(form: Form, **params) -> Form:
    ctx = Ctx({"row_dim": "sample", "field_dim": "feature",
               "label_column": "label", "output": "out", **params})
    LightgbmClassifierStep().run(ctx, [form])
    return ctx["out"]


def _stat(out: Form, name: str) -> float:
    return float(out.data[0, out.labels["statistic"][name]])


@pytest.mark.parametrize("labels", [[1, 2, 3], [10, 20, 30], [0, 1, 2], [-1, 0, 5]])
def test_nonzero_based_labels_are_accepted(labels):
    y = np.array(labels * 40)
    out = _run(_table(y), n_estimators=10)
    assert np.isfinite(out.data).all()
    assert out.info["classes"] == sorted(float(v) for v in labels)
    acc = _stat(out, "accuracy")
    assert 0.0 <= acc <= 1.0
    assert _stat(out, "n_classes") == float(len(labels))


def test_log_loss_uses_the_row_own_class_probability():
    y = np.array([7, 7, 9, 9] * 15)
    out = _run(_table(y), n_estimators=8)
    assert _stat(out, "n_classes") == 2.0
    # perfectly separable training data: the own-class probability is ~1, so a
    # mis-indexed class column would push the log loss far above this bound
    assert _stat(out, "log_loss") < 0.05


def test_single_class_is_rejected():
    with pytest.raises(StepError):
        _run(_table(np.full(30, 4.0)), n_estimators=5)


def test_nonfinite_label_is_rejected():
    y = np.array([1.0, 2.0] * 15)
    y[3] = np.nan
    with pytest.raises(StepError):
        _run(_table(y), n_estimators=5)

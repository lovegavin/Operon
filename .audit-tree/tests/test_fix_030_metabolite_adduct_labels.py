"""FIX-030: metabolite_adduct_annotation paired rows with sorted labels.

The step built ``rows`` in m/z order but named them with ``sorted(labels)``, so
every non-alphabetical feature label was attached to the wrong row (T64 saw the
m/z 177.103 peak exported as the m/z 245.225 feature).
"""
from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.steps.metabolite_adduct_annotation import MetaboliteAdductAnnotationStep


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


def _form(rows, cols, values, labels_rows, labels_cols):
    return Form(
        data=np.asarray(values, dtype=float),
        dims=[rows, cols],
        labels={rows: labels_rows, cols: labels_cols},
        info={"missing_code": np.nan},
    )


def test_labels_follow_row_order_not_alphabetical():
    # rows are deliberately not in alphabetical order: zeta first, alpha second.
    feat = _form("feature", "field", [[177.103000], [245.225000]],
                 {"zeta": 0, "alpha": 1}, {"mz": 0})
    db = _form("entry", "field", [[176.095724], [244.2177240]],
               {"e1": 0, "e2": 1}, {"neutral_mass": 0})
    ctx = Ctx({"output": "out"})
    MetaboliteAdductAnnotationStep().run(ctx, [feat, db])
    out = ctx["out"]
    names = list(out.labels["entry"].keys())
    assert names == ["zeta", "alpha"], names
    rows = np.asarray(out.data, dtype=float)
    assert abs(rows[0, 0] - 176.0957235334) < 1e-6
    assert abs(rows[1, 0] - 244.2177235334) < 1e-6
    assert rows[0, 1] == 0 and rows[1, 1] == 1
    assert rows[0, 4] == 1.0 and rows[1, 4] == 1.0


def test_falls_back_to_positional_names_when_labels_do_not_match_rows():
    feat = _form("feature", "field", [[177.103000], [245.225000]],
                 {"only_one": 0}, {"mz": 0})
    db = _form("entry", "field", [[176.095724]], {"e1": 0}, {"neutral_mass": 0})
    ctx = Ctx({"output": "out"})
    MetaboliteAdductAnnotationStep().run(ctx, [feat, db])
    assert list(ctx["out"].labels["entry"].keys()) == ["feature0", "feature1"]

"""FIX-077: image_otsu_threshold must report the fraction above the threshold."""

from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.steps.image_otsu_threshold import ImageOtsuThresholdStep


class _Ctx(dict):
    step_params = {"output": "out"}


def _run(data):
    ctx = _Ctx()
    step = ImageOtsuThresholdStep()
    step.run(ctx, [Form(np.asarray(data, dtype=float), dims=["row", "col"])])
    return ctx["out"]


def test_foreground_is_fraction_above_threshold():
    data = np.array([[0.0, 0.0, 0.0, 1.0, 1.0]])
    out = _run(data)
    thr, sigma, fg = out.data[0]
    assert thr == 0.5
    assert sigma > 0
    assert abs(fg - float((data > thr).mean())) < 1e-12
    assert abs(fg - 0.4) < 1e-12


def test_foreground_complements_background_for_real_range():
    rng = np.random.default_rng(0)
    data = rng.normal(500.0, 120.0, size=(20, 30)).clip(0, 1000)
    out = _run(data)
    thr, _, fg = out.data[0]
    assert 0.0 <= fg <= 1.0
    assert abs(fg - float((data > thr).mean())) < 1e-12


def test_constant_image_is_degenerate_but_valid():
    out = _run(np.full((4, 4), 7.0))
    thr, sigma, fg = out.data[0]
    assert thr == 7.0 and sigma == 0.0 and fg == 0.0
    assert out.data.shape == (1, 3)

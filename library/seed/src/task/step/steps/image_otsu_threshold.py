"""Otsu image threshold."""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.step.base import Step

from ._b84_common import image_matrix


class ImageOtsuThresholdStep(Step):
    parameters_file = "image_otsu_threshold.ImageOtsuThresholdStep.parameters.json"
    definition = {'protocol_version': 1, 'protocol_revision': '1.0', 'required_assets': [], 'kind': 'operator', 'id': 'image_otsu_threshold', 'version': '1.0.1', 'title': 'Otsu image threshold', 'description': 'Computes a global Otsu threshold and the corresponding between-class variance.', 'category': 'Statistics', 'icon': 'image', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    def run(self, ctx, inputs):
        data = image_matrix(inputs[0], ctx.step_params)
        if data.ndim != 2 or not data.size or not np.isfinite(data).all():
            raise StepError("image_otsu_threshold expects a nonempty finite image")
        vals, counts = np.unique(data, return_counts=True)
        thr, sigma_max, fg = float(vals[0]), 0.0, 0.0
        if len(vals) > 1:
            # Evaluate once per occupied level, with no absolute tolerance on the intensity scale.
            scale = vals[-1] - vals[0]
            if not np.isfinite(scale):
                raise StepError("image intensity range exceeds float64")
            moments = np.cumsum(counts * ((vals - vals[0]) / scale))
            n = data.size
            left = np.cumsum(counts, dtype=np.float64)[:-1]
            right = n - left
            scores = (n * moments[:-1] - left * moments[-1]) ** 2 / (left * right)
            i = int(np.argmax(scores))
            lo, hi = vals[i], vals[i + 1]
            midpoint = lo + (hi - lo) / 2
            thr = float(midpoint if midpoint < hi else lo)
            sigma_max = (scores[i] / n**2) * scale * scale
            if not np.isfinite(sigma_max):
                raise StepError("between-class variance exceeds float64")
            fg = right[i] / n
        out_data = np.array([[thr, float(sigma_max), float(fg)]], dtype=float)
        out = Form(
            out_data,
            dims=["entry", "statistic"],
            info={"missing_code": np.nan},
            labels={"entry": {"otsu": 0}, "statistic": {"threshold": 0, "between_class_variance": 1, "foreground_fraction": 2}},
        )
        ctx[ctx.step_params["output"]] = out

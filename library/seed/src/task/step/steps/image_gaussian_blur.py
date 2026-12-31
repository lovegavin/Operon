"""Gaussian image blur (b95)."""

from __future__ import annotations

import numpy as np

from src.task.step.base import Step
from src.core import StepError
from ._b84_common import derived_image, image_matrix


class ImageGaussianBlurStep(Step):
    parameters_file = "image_gaussian_blur.ImageGaussianBlurStep.parameters.json"
    definition = {'id': 'image_gaussian_blur', 'version': '1.0.0', 'title': 'Gaussian image blur', 'description': 'Separable Gaussian blur with reflect padding for 2D image matrices.', 'category': 'Imaging', 'icon': 'blur', 'protocol_version': 1, 'protocol_revision': '1.0', 'required_assets': [], 'kind': 'operator', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    def run(self, ctx, inputs):
        image = image_matrix(inputs[0], ctx.step_params)
        sigma = ctx.step_params.get("sigma", 1.5)
        truncate = ctx.step_params.get("truncate", 4.0)
        for key, value in (("sigma", sigma), ("truncate", truncate)):
            if (isinstance(value, (bool, np.bool_)) or not isinstance(value, (float, int, np.integer, np.floating))
                    or not np.isfinite(value) or value < 0 or (key == "truncate" and value == 0)):
                raise StepError(f"invalid Gaussian {key}")
        sigma, truncate = float(sigma), float(truncate)
        if sigma == 0:
            out = image.copy()
        else:
            radius = max(1, int(truncate * sigma + 0.5))
            x = np.arange(-radius, radius + 1)
            kernel = np.exp(-(x ** 2) / (2 * sigma ** 2))
            kernel /= kernel.sum()
            pad = np.pad(image, radius, mode="symmetric")
            tmp = np.apply_along_axis(lambda v: np.convolve(v, kernel, mode="valid"), 1, pad)
            out = np.apply_along_axis(lambda v: np.convolve(v, kernel, mode="valid"), 0, tmp)
        ctx[ctx.step_params["output"]] = derived_image(inputs[0], out)

"""Kalman filter for a local-level state-space model"""

from __future__ import annotations

import math

import numpy as np

from src.core.errors import StepError
from src.task.step.base import Step

from ._b82_common import data_table, table


class KalmanLocalLevelStep(Step):
    parameters_file = "kalman_local_level.KalmanLocalLevelStep.parameters.json"

    definition = {'protocol_version': 1, 'protocol_revision': '1.0', 'required_assets': [], 'id': 'kalman_local_level', 'version': '1.0.0', 'kind': 'operator', 'title': 'Kalman filter for a local-level state-space model', 'description': 'Local-level Kalman filter with filtered states and Gaussian log-likelihood.', 'category': 'Statistics', 'icon': 'ChartLine', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'dependencies': ['numpy>=1.24'], 'dependency_imports': [], 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return (24 * 1024 * 1024, 0)

    def run(self, ctx, inputs):
        params = ctx.step_params
        q = float(params.get("process_variance", 1.0))
        r = float(params.get("observation_variance", 1.0))
        if not math.isfinite(q) or not math.isfinite(r) or q <= 0 or r <= 0:
            raise StepError("variances must be positive")
        data, names, _ = data_table(inputs[0], params)
        y = data[:, -1]
        if not np.isfinite(y[0]) or np.isinf(y).any():
            raise StepError("finite initial observation required and infinities forbidden")
        mean = float(y[0])
        variance = 1.0
        rows = []
        entry = []
        for t, value in enumerate(y):
            predicted_var = variance + q
            if np.isnan(value):
                innovation = np.nan
                gain = 0.0
                variance = predicted_var
            else:
                innovation = float(value) - mean
                gain = predicted_var / (predicted_var + r)
                mean += gain * innovation
                variance = r * gain
            entry.append(names[t])
            rows.append([float(t), float(value), mean, variance, innovation, gain])
        ctx[str(params.get("output", "output"))] = table(
            entry, rows, ["time", "observed", "filtered_mean", "filtered_variance", "innovation", "gain"]
        )

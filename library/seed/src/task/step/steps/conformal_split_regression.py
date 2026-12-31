"""Split conformal prediction intervals for regression"""

from __future__ import annotations

import numpy as np

from src.task.step.base import Step

from ._b82_common import split_scores, table


class ConformalSplitRegressionStep(Step):
    parameters_file = "conformal_split_regression.ConformalSplitRegressionStep.parameters.json"

    definition = {'protocol_version': 1, 'protocol_revision': '1.0', 'required_assets': [], 'id': 'conformal_split_regression', 'version': '1.0.0', 'kind': 'operator', 'title': 'Split conformal prediction intervals for regression', 'description': 'Distribution-free split-conformal regression intervals with finite-sample coverage.', 'category': 'Machine Learning', 'icon': 'ChartLine', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'dependencies': ['numpy>=1.24'], 'dependency_imports': [], 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return (24 * 1024 * 1024, 0)

    def run(self, ctx, inputs):
        params = ctx.step_params
        names, y, pred, test, q = split_scores(inputs[0], params, binary=False)
        rows = []
        entry = []
        for idx in np.flatnonzero(test):
            low = float(pred[idx] - q)
            high = float(pred[idx] + q)
            hit = float(abs(y[idx] - pred[idx]) <= q)
            entry.append(names[idx])
            rows.append([float(y[idx]), float(pred[idx]), low, high, high - low, hit])
        ctx[str(params.get("output", "output"))] = table(
            entry, rows, ["y_true", "y_pred", "lower", "upper", "width", "covered"]
        )

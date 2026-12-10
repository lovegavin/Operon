"""Causal forest operators backed by econml (b92)."""

from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.base import Step
from ._b92_common import column, design, forest_kwargs, residual_sd, table


class CausalForestAteStep(Step):
    parameters_file = "causal_forest_ate.CausalForestAteStep.parameters.json"
    definition = {'id': 'causal_forest_ate', 'version': '1.0.1', 'title': 'Causal forest average treatment effect', 'description': 'Estimates the average treatment effect with a CausalForestDML and reports a 95% interval.', 'category': 'Causal inference', 'icon': 'forest', 'protocol_version': 4, 'protocol_revision': '4.0', 'required_assets': [], 'kind': 'operator', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    def run(self, ctx, inputs):
        params = ctx.step_params
        y_column = params["y_column"]
        t_column = params["t_column"]
        n_estimators = params["n_estimators"]
        seed = params["seed"]
        form = inputs[0]
        y = column(form, y_column)
        t = column(form, t_column)
        x, names, dropped = design(form, {y_column, t_column}, outcome=y, treatment=t)
        if x.shape[0] < 8:
            raise ValueError("need at least 8 samples")
        residual = residual_sd(x, y)
        from econml.dml import CausalForestDML
        from sklearn.linear_model import LinearRegression, LogisticRegression

        est = CausalForestDML(
            model_y=LinearRegression(),
            model_t=LogisticRegression(max_iter=500),
            **forest_kwargs(params),
        )
        est.fit(y, t, X=x)
        ate = float(np.mean(est.ate(x)))
        lo, hi = est.ate_interval(x, alpha=0.05)
        inf = est.ate_inference(x)
        se = (float(hi) - float(lo)) / 3.92
        values = {
            "ate": [ate],
            "stderr": [se],
            "ci_low": [float(lo)],
            "ci_high": [float(hi)],
            "n_samples": [float(x.shape[0])],
            "n_trees": [float(n_estimators)],
        }
        out = table(["stat"], values, ["ate", "stderr", "ci_low", "ci_high", "n_samples", "n_trees"])

        self._export_data = {
            "features": list(names),
            "dropped_columns": list(dropped),
            "residual_sd": residual,
            "max_depth": None if params.get("max_depth") is None else int(params["max_depth"]),
            "n_estimators": int(n_estimators),
            "n_samples": int(x.shape[0]),
            "ate": ate,
            "stderr": se,
            "ci_low": float(lo),
            "ci_high": float(hi),
        }
        ctx[params["output"]] = out

    def export(self, ctx):
        return getattr(self, "_export_data", {})

"""Causal forest feature importance (b92)."""

from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.base import Step
from ._b92_common import column, design, forest_kwargs, residual_sd, table


class CausalForestImportanceStep(Step):
    parameters_file = "causal_forest_importance.CausalForestImportanceStep.parameters.json"
    definition = {'id': 'causal_forest_importance', 'version': '1.0.1', 'title': 'Causal forest feature importance', 'description': 'Ranks covariates by their contribution to treatment-effect heterogeneity in a causal forest.', 'category': 'Causal inference', 'icon': 'chart-bar', 'protocol_version': 1, 'protocol_revision': '1.0', 'required_assets': [], 'kind': 'operator', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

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
        imp = np.asarray(est.feature_importances_, dtype=float)
        if imp.shape[0] != x.shape[1]:
            imp = np.zeros(x.shape[1])
        total = float(imp.sum())
        share = imp / total if total > 0 else np.zeros_like(imp)
        values = {"importance": imp, "share": share}
        out = table(["feature", "statistic"], values, ["importance", "share"])
        out.labels["feature"] = {name: i for i, name in enumerate(names)}
        self._export_data = {
            "features": list(names),
            "dropped_columns": list(dropped),
            "residual_sd": residual,
            "max_depth": None if params.get("max_depth") is None else int(params["max_depth"]),
            "n_estimators": int(n_estimators),
            "n_samples": int(x.shape[0]),
            "importances": [float(value) for value in imp],
            "shares": [float(value) for value in share],
        }
        ctx[params["output"]] = out

    def export(self, ctx):
        return getattr(self, "_export_data", {})

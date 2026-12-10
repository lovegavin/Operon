"""Causal forest operators backed by econml (b92)."""

from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.base import Step
from ._b92_common import (column, design, forest_kwargs, residual_sd,
                            row_names, table)


class CausalForestCateStep(Step):
    parameters_file = "causal_forest_cate.CausalForestCateStep.parameters.json"
    definition = {'id': 'causal_forest_cate', 'version': '1.0.1', 'title': 'Causal forest conditional effects', 'description': 'Per-sample conditional average treatment effects with 95% confidence intervals.', 'category': 'Causal inference', 'icon': 'users', 'protocol_version': 4, 'protocol_revision': '4.0', 'required_assets': [], 'kind': 'operator', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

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
        eff = np.asarray(est.effect(x), dtype=float)
        lo, hi = est.effect_interval(x, alpha=0.05)
        values = {
            "effect": eff,
            "ci_low": np.asarray(lo, dtype=float),
            "ci_high": np.asarray(hi, dtype=float),
        }
        out = table(["sample"], values, ["effect", "ci_low", "ci_high"])
        out.dims[0] = "sample"
        out.labels["sample"] = {name: i for i, name in enumerate(row_names(form))}

        self._export_data = {
            "features": list(names),
            "dropped_columns": list(dropped),
            "residual_sd": residual,
            "max_depth": None if params.get("max_depth") is None else int(params["max_depth"]),
            "n_estimators": int(n_estimators),
            "n_samples": int(x.shape[0]),
            "mean_effect": float(np.mean(eff)),
            "sd_effect": float(np.std(eff, ddof=1)) if eff.size > 1 else 0.0,
        }
        ctx[params["output"]] = out

    def export(self, ctx):
        return getattr(self, "_export_data", {})

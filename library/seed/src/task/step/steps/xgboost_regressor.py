"""Operator xgboost_regressor."""
from __future__ import annotations

import numpy as np

from src.core import Form
from src.core.errors import StepError
from src.task.step.base import Step

from src.task.step.steps._b90_common import column, matrix, table


class XgboostRegressorStep(Step):
    parameters_file = "xgboost_regressor.XgboostRegressorStep.parameters.json"

    definition = {'id': 'xgboost_regressor', 'version': '1.0.0', 'title': 'XGBoost regressor', 'description': 'Fit a deterministic XGBoost histogram regressor and report training diagnostics.', 'category': 'Machine Learning', 'kind': 'operator', 'protocol_version': 4, 'protocol_revision': '4.0', 'required_assets': [], 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
        'dependency_imports': ['xgboost'], 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    def run(self, ctx, inputs):
        """Execute the operator."""
        import xgboost as xgb

        params = dict(ctx.step_params)
        target_column = str(params.get("target_column", "target"))
        names = inputs[0].labels.get(inputs[0].dims[1], {})
        if target_column not in names:
            raise StepError("input table has no target column %r" % target_column)
        data = matrix(inputs[0])
        feature_idx = [v for k, v in sorted(names.items(), key=lambda kv: kv[1]) if k != target_column]
        y = data[:, names[target_column]]
        X = data[:, feature_idx]
        n_estimators = int(params.get("n_estimators", 30))
        model = xgb.XGBRegressor(
            n_estimators=n_estimators,
            max_depth=int(params.get("max_depth", 3)),
            learning_rate=float(params.get("learning_rate", 0.3)),
            tree_method="hist",
            random_state=int(params.get("seed", 7)),
            n_jobs=1,
            verbosity=0,
        )
        model.fit(X, y)
        pred = model.predict(X)
        rmse = float(np.sqrt(np.mean((pred - y) ** 2)))
        mae = float(np.mean(np.abs(pred - y)))
        ss_res = float(np.sum((pred - y) ** 2))
        ss_tot = float(np.sum((y - y.mean()) ** 2))
        r2 = 1.0 - ss_res / ss_tot if ss_tot else 0.0
        ctx[params["output"]] = table(
            {"rmse": rmse, "mae": mae, "r2": r2, "n_train": len(y), "n_features": len(feature_idx),
             "n_estimators": n_estimators},
            ["rmse", "mae", "r2", "n_train", "n_features", "n_estimators"],
        )

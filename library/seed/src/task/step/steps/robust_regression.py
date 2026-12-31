"""Robust linear regression with Huber M-estimation."""
from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step

from ._regression30_common import coefficient_rows
from ._stats21_common import complete_design, table_frame


class RobustRegressionStep(Step):
    provider = 'operonsi-core'
    """Huber M-estimator matching R MASS::rlm(psi = psi.huber)."""
    parameters_file = 'robust_regression.RobustRegressionStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'robust_regression',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Robust linear regression',
     'category': 'Statistics',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': 'sample'},
                                        {'param': 'feature_dim', 'default': 'feature'}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2}],
                   'output': {'mode': 'declare',
                              'schema': {'ndim': 2,
                                         'numeric': True,
                                         'info_open': True,
                                         'axis_info_open': True}}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'dependencies': ['statsmodels>=0.14'],
     'dependency_imports': ['statsmodels'],
     'inputs_arity': 1,
     'outputs': [],
     'output_parameter': 'output',
     'description': 'Huber M-estimator matching R MASS::rlm(psi = psi.huber).'}


    def run(self, ctx: Context, inputs) -> None:
        from statsmodels.robust.robust_linear_model import RLM

        sample_dim = ctx.step_params.get("sample_dim", "sample")
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        response_label = ctx.step_params["response_label"]
        predictors = list(ctx.step_params["predictors"])
        categorical = list(ctx.step_params.get("categorical", []))
        maxiter = ctx.step_params.get("maxiter", 100)
        if type(maxiter) is not int or maxiter < 1:
            raise StepError(f"{self.name}: maxiter must be a positive integer")
        frame = table_frame(inputs[0], sample_dim, feature_dim, self.name)
        _, response, design, terms = complete_design(frame, response_label, predictors, categorical, self.name)
        if response.size < 4:
            raise StepError(f"{self.name}: fewer than four complete rows")

        if response.size <= design.shape[1]:
            raise StepError(f"{self.name}: not enough observations for the model")
        if np.linalg.matrix_rank(np.column_stack([design, response])) <= design.shape[1]:
            raise StepError(f"{self.name}: a perfect fit does not identify the residual scale")
        # The Huber weights can keep changing after the deviance stabilizes.
        tolerance = 1e-11
        try:
            result = RLM(response, design).fit(maxiter=maxiter, conv="coefs", tol=tolerance)
        except (ValueError, FloatingPointError, np.linalg.LinAlgError) as exc:
            raise StepError(f"{self.name}: fit failed: {exc}") from exc

        iterations = result.fit_history["params"]
        if (result.fit_history["iteration"] > maxiter or len(iterations) < 3
                or np.max(np.abs(iterations[-1] - iterations[-2])) > tolerance):
            raise StepError(f"{self.name}: coefficients did not converge within maxiter")
        if not np.isfinite(result.scale) or result.scale <= 0:
            raise StepError(f"{self.name}: need a positive residual scale")
        params = np.asarray(result.params, dtype=np.float64)
        bse = np.asarray(result.bse, dtype=np.float64)
        pvalues = np.asarray(result.pvalues, dtype=np.float64)
        conf = np.asarray(result.conf_int(), dtype=np.float64)
        rows = coefficient_rows(params, bse, pvalues, conf, terms)
        block = np.asarray(rows, dtype=np.float64)
        if not np.isfinite(block).all():
            raise StepError(f"{self.name}: nonfinite coefficient statistics")
        ctx[ctx.step_params.get("output", self.name)] = Form(
            data=block,
            dims=["term", "statistic"],
            labels={
                "term": {name: i for i, name in enumerate(terms)},
                "statistic": {
                    "coef": 0,
                    "se": 1,
                    "t": 2,
                    "P": 3,
                    "CI_low": 4,
                    "CI_high": 5,
                },
            },
            info={
                "missing_code": np.nan,
                "method": "Huber M-estimator",
                "scale": float(result.scale),
                "n": int(response.size),
                "df_resid": int(result.df_resid),
            },
        )
        self._export = {
            "terms": terms,
            "coef": [float(value) for value in params],
            "se": [float(value) for value in bse],
            "p": [float(value) for value in pvalues],
            "scale": float(result.scale),
            "n": int(response.size),
            "df_resid": int(result.df_resid),
        }
        print(f"[{self.name}] n={response.size}, terms={len(terms)}")

    def export(self, ctx: Context) -> dict:
        return self._export

"""Logistic calibration intercept and slope for binary risk predictions."""
from __future__ import annotations

import numpy as np
import statsmodels.api as sm
from statsmodels.genmod.families import Binomial

from src.core import StepError
from src.task.context import Context
from src.task.step.base import Step

from ._clinical22_common import binary_prediction_table
from ._ext_common import make_form


class CalibrationSlopeStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'calibration_slope.CalibrationSlopeStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'calibration_slope',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Calibration intercept and slope',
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
                                         'info_open': False,
                                         'axis_info_open': False,
                                         'info': {'missing_code': {'type': ['number', 'null']}}}}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'inputs_arity': 1,
     'outputs': [],
     'output_parameter': 'output',
     'description': 'Calibration intercept and slope：接收 1 个输入，输出 Form；主要参数：样本维度、特征维度、Outcome '
                    'Label、Risk Label。'}

    def run(self, ctx: Context, inputs) -> None:
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        outcome_label = ctx.step_params["outcome_label"]
        risk_label = ctx.step_params["risk_label"]
        out_name = ctx.step_params.get("output", self.name)
        if outcome_label == risk_label:
            raise StepError("calibration_slope: outcome_label and risk_label must differ")
        outcome, (risk,) = binary_prediction_table(
            inputs[0], sample_dim, feature_dim, outcome_label, risk_label, label=self.name
        )
        if np.any((risk <= 0) | (risk >= 1)):
            raise StepError("calibration_slope: probabilities must lie strictly between 0 and 1")
        linear = np.log(risk) - np.log1p(-risk)
        if np.ptp(linear) == 0:
            raise StepError("calibration_slope: a constant prediction does not identify a slope")
        cases, controls = linear[outcome == 1], linear[outcome == 0]
        if cases.min() >= controls.max() or cases.max() <= controls.min():
            raise StepError("calibration_slope: complete or quasi-complete separation")
        n = int(outcome.size)
        design = np.column_stack([np.ones(n), linear])
        if np.linalg.matrix_rank(design) < 2:
            raise StepError("calibration_slope: rank-deficient design")

        # Calibration-in-the-large: observed outcome on an offset of the
        # predicted linear predictor.  Calibration slope: coefficient of lp in
        # logit(P(y=1)) = a + b * lp.
        intercept_fit = sm.GLM(
            outcome, np.ones((n, 1)), family=Binomial(), offset=linear
        ).fit()
        slope_fit = sm.GLM(
            outcome, design, family=Binomial()
        ).fit()
        intercept = float(intercept_fit.params[0])
        intercept_se = float(intercept_fit.bse[0])
        intercept_z = float(intercept_fit.tvalues[0])
        intercept_p = float(intercept_fit.pvalues[0])
        slope = float(slope_fit.params[1])
        slope_se = float(slope_fit.bse[1])
        slope_z = float(slope_fit.tvalues[1])
        slope_p = float(slope_fit.pvalues[1])
        if (not intercept_fit.converged or not slope_fit.converged
                or not np.isfinite([intercept, intercept_se, intercept_z, intercept_p,
                                    slope, slope_se, slope_z, slope_p]).all()):
            raise StepError("calibration_slope: model did not converge")

        rows = [
            ("calibration_intercept", intercept),
            ("intercept_se", intercept_se),
            ("intercept_z", intercept_z),
            ("intercept_p", intercept_p),
            ("calibration_slope", slope),
            ("slope_se", slope_se),
            ("slope_z", slope_z),
            ("slope_p", slope_p),
            ("n", float(n)),
            ("events", float(np.sum(outcome))),
        ]
        ctx[out_name] = make_form(
            [[value] for _, value in rows],
            ["statistic", "value"],
            {
                "statistic": {name: i for i, (name, _) in enumerate(rows)},
                "value": {"value": 0},
            },
            dtype=np.float64,
        )
        self._export = {
            "calibration_intercept": intercept,
            "calibration_slope": slope,
            "slope_se": slope_se,
            "n": n,
            "events": int(np.sum(outcome)),
        }
        print(
            f"[{self.name}] intercept={intercept:.4f}, slope={slope:.4f}, "
            f"n={n}, events={int(np.sum(outcome))}"
        )

    def export(self, ctx: Context) -> dict:
        return self._export

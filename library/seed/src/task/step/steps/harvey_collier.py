"""Harvey-Collier linearity test for an OLS regression.

Fixed 2026-12-01: statsmodels' ``linear_harvey_collier`` slices the recursive
residual array with a hard-coded ``[3:]``.  The recursive residuals start after
``skip`` observations, where ``skip`` equals the number of estimated parameters,
so the hard-coded slice leaves NaN values in the test sample as soon as the model
has four or more parameters (e.g. three or more predictors plus the intercept).
statsmodels then returns NaN for the statistic and the p-value, and the operator's
``int(test.df)`` raised ``ValueError: cannot convert float NaN to integer``.

The operator now uses exactly the out-of-sample recursive residuals (positions
``skip`` .. ``nobs - 1``).  Position ``skip - 1`` is the in-sample residual of the
initial fit, which is structurally zero because the initial OLS is exactly
identified, and the hard-coded ``[3:]`` slice keeps it for models with more than
three parameters.  The operator therefore matches a from-scratch expanding-window
recursion instead of reproducing that quirk.
"""
from __future__ import annotations

import numpy as np
from scipy import stats
from statsmodels.stats.diagnostic import recursive_olsresiduals

from src.core import StepError
from src.task.context import Context
from src.task.step.base import Step

from ._diagnostics29_common import fit_linear
from ._ext_common import make_form


def harvey_collier(result, skip: int):
    """One-sample t test on the recursive OLS residuals after the initial fit.

    ``skip`` must be the number of estimated regression parameters (the columns of
    the design matrix, intercept included).  Returns ``(statistic, pvalue, df)``.
    """
    if skip < 2:
        raise StepError("harvey_collier: skip must cover the initial fit")
    y = result.model.endog
    if np.linalg.norm(result.resid) <= np.finfo(float).eps * len(y) * np.linalg.norm(y):
        raise StepError("harvey_collier: a perfect fit has no residual variation")
    try:
        recursive = recursive_olsresiduals(result, skip=int(skip), alpha=0.95)
    except (ValueError, np.linalg.LinAlgError) as exc:
        raise StepError("harvey_collier: initial design must have full rank") from exc
    raw = np.asarray(recursive[3], dtype=float)
    residuals = raw[int(skip):]
    if not np.isfinite(residuals).all() or residuals.size < 2 or np.std(residuals, ddof=1) == 0.0:
        raise StepError("harvey_collier: too few usable recursive residuals")
    test = stats.ttest_1samp(residuals, 0.0)
    return float(test.statistic), float(test.pvalue), int(residuals.size - 1)


class HarveyCollierStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'harvey_collier.HarveyCollierStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'harvey_collier',
     'version': '1.0.1',
     'kind': 'operator',
     'title': 'Harvey-Collier linearity test',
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
     'description': 'Harvey-Collier linearity test：接收 1 个输入，输出 Form；主要参数：样本维度、特征维度、Response '
                    'Label、Predictors、分类协变量。'
    }

    def run(self, ctx: Context, inputs) -> None:
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        response_label = ctx.step_params["response_label"]
        predictors = list(ctx.step_params["predictors"])
        categorical = list(ctx.step_params.get("categorical", []))
        out_name = ctx.step_params.get("output", self.name)
        result, design, _, _ = fit_linear(
            inputs[0], sample_dim, feature_dim, response_label, predictors, categorical, self.name
        )
        skip = int(design.shape[1])
        statistic, pvalue, df = harvey_collier(result, skip)
        rows = [
            ("statistic", float(statistic)),
            ("p", float(pvalue)),
            ("df", float(df)),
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
            "statistic": float(statistic),
            "p": float(pvalue),
            "df": int(df),
        }
        print(f"[{self.name}] t={statistic:.4f}, p={pvalue:.4g}, skip={skip}")

    def export(self, ctx: Context) -> dict:
        return self._export

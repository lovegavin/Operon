"""F test for the ratio of two independent variances."""
from __future__ import annotations

import numpy as np
from scipy import stats

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step

from ._ext_common import labels_in_order
from ._observed_values import observed_matrix


def _sample(form, sample_dim, value_dim, label):
    data = observed_matrix(form, sample_dim, value_dim, "variance_ratio")
    fields = labels_in_order(form, value_dim)
    if not fields:
        raise StepError("variance_ratio: no value columns")
    if label is None:
        label = fields[0]
    if label not in fields:
        raise StepError(f"variance_ratio: unknown value column {label!r}")
    column = data[:, form.labels[value_dim][label]]
    values = column[np.isfinite(column)]
    if values.size < 2:
        raise StepError("variance_ratio: each sample needs at least two finite values")
    return values


class VarianceRatioStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'variance_ratio.VarianceRatioStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
                    {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'variance_ratio',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Variance ratio F test',
     'category': 'Statistics',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': 'sample'},
                                        {'param': 'value_dim', 'default': 'value'}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2},
                              {'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': 'sample'},
                                        {'param': 'value_dim', 'default': 'value'}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2}],
                   'output': {'mode': 'declare',
                              'schema': {'ndim': 2,
                                         'numeric': True,
                                         'info_open': True,
                                         'axis_info_open': True}}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'dependencies': ['scipy>=1.11'],
     'dependency_imports': ['scipy'],
     'inputs_arity': 2,
     'outputs': [],
     'output_parameter': 'output',
     'description': 'Variance ratio F test：接收 2 个输入，输出 Form；主要参数：样本维度、Value Dim、First Label、Second '
                    'Label、Alternative、Confidence。'}

    def run(self, ctx: Context, inputs) -> None:
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        value_dim = ctx.step_params.get("value_dim", "value")
        first = _sample(inputs[0], sample_dim, value_dim, ctx.step_params.get("first_label"))
        second = _sample(inputs[1], sample_dim, value_dim, ctx.step_params.get("second_label"))
        # A common power of two leaves the F statistic unchanged across unit scales.
        scale = max(np.max(np.abs(first)), np.max(np.abs(second)))
        _, exponent = np.frexp(scale)
        var1 = float(np.var(np.ldexp(first, -exponent), ddof=1))
        var2 = float(np.var(np.ldexp(second, -exponent), ddof=1))
        if var1 <= 0 or var2 <= 0:
            raise StepError("variance_ratio: both samples must have positive variance")
        ratio = var1 / var2
        if not 0 < ratio < np.inf:
            raise StepError("variance_ratio: ratio outside finite range")
        df1 = first.size - 1
        df2 = second.size - 1
        alternative = ctx.step_params.get("alternative", "two-sided")
        confidence = ctx.step_params.get("confidence", 0.95)
        if not isinstance(confidence, (int, float, np.integer, np.floating)) or not 0 < confidence < 1:
            raise StepError("variance_ratio: confidence must be between 0 and 1")
        confidence = float(confidence)
        alpha = 1.0 - confidence
        info = {"missing_code": np.nan, "alternative": alternative, "confidence": confidence}
        if alternative == "less":
            p = float(stats.f.cdf(ratio, df1, df2))
            ci_lower, ci_upper = 0.0, ratio * float(stats.f.ppf(confidence, df2, df1))
        elif alternative == "greater":
            p = float(stats.f.sf(ratio, df1, df2))
            ci_lower = ratio * float(stats.f.ppf(alpha, df2, df1))
            # JSON has no infinity. Distinguish the open bound from missing input.
            ci_upper = None
            info["ci_upper_unbounded"] = True
        elif alternative == "two-sided":
            p = float(min(1.0, 2.0 * min(stats.f.cdf(ratio, df1, df2), stats.f.sf(ratio, df1, df2))))
            ci_lower = ratio * float(stats.f.ppf(alpha / 2, df2, df1))
            ci_upper = ratio * float(stats.f.isf(alpha / 2, df2, df1))
        else:
            raise StepError("variance_ratio: alternative must be two-sided, less or greater")
        if not np.isfinite([ci_lower, p]).all() or (ci_upper is not None and not np.isfinite(ci_upper)):
            raise StepError("variance_ratio: invalid interval or probability")
        data = np.asarray([[ratio, df1, df2, p, ci_lower, ci_upper, first.size, second.size]], dtype=np.float64)
        ctx[ctx.step_params.get("output", self.name)] = Form(
            data=data,
            dims=["metric", "statistic"],
            labels={
                "metric": {"variance_ratio": 0},
                "statistic": {
                    "ratio": 0,
                    "df1": 1,
                    "df2": 2,
                    "p": 3,
                    "ci_lower": 4,
                    "ci_upper": 5,
                    "n1": 6,
                    "n2": 7,
                },
            },
            info=info,
        )
        self._export_data = {
            "ratio": ratio,
            "df1": int(df1),
            "df2": int(df2),
            "p": p,
            "ci_lower": ci_lower,
            "ci_upper": ci_upper,
            "n1": int(first.size),
            "n2": int(second.size),
        }
        print(f"[variance_ratio] F={ratio:.4g}, p={p:.4g}")

    def export(self, ctx: Context) -> dict:
        return self._export_data

"""Paired Student t-test for exactly two groups.

Groups are paired by sample order after alignment to metadata."""
from __future__ import annotations

import numpy as np
from scipy import stats
from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from ._matrix_common import alternative, observed_feature, observed_groups


class TTestPairedStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'ttest_paired.TTestPairedStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
                    {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'ttest_paired',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Paired t-test',
     'category': 'Statistics',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'feature_dim', 'default': None},
                                        {'param': 'sample_dim', 'default': None}],
                               'labels': [],
                               'parallel': []},
                              {'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': None},
                                        {'param': 'group_dim', 'default': None}],
                               'labels': [],
                               'parallel': []}],
                   'output': {'mode': 'declare',
                              'schema': {'numeric': True,
                                         'info_open': True,
                                         'axis_info_open': True}}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'dependencies': ['scipy>=1.11'],
     'dependency_imports': ['scipy'],
     'inputs_arity': 2,
     'outputs': [],
     'output_parameter': 'output',
     'description': 'Paired t-test：接收 2 个输入，输出 Form；主要参数：特征维度、样本维度、分组维度、分组字段、Alternative。'}

    def run(self, ctx: Context, inputs) -> None:
        if "group_label" not in ctx.step_params and all(_is_vector(form) for form in inputs):
            self._run_vectors(ctx, inputs)
            return
        data, meta = inputs
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        group_dim = ctx.step_params.get("group_dim", "sample")
        group_label = ctx.step_params["group_label"]
        columns, features, groups = observed_groups(data, meta, sample_dim, feature_dim, group_dim, group_label)
        if len(groups) != 2:
            raise StepError("ttest_paired needs exactly two groups")
        if len({col.shape[0] for col in columns}) != 1:
            raise StepError("ttest_paired requires equal paired group sizes")
        rows = []
        for i in range(len(features)):
            values = observed_feature(columns, i, paired=True)
            try:
                statistic, pvalue = stats.ttest_rel(
                    values[0], values[1],
                    alternative=alternative(ctx.step_params),
                )
            except ValueError:
                statistic, pvalue = float("nan"), float("nan")
            rows.append([float(statistic), float(pvalue)])
        block = np.asarray(rows, dtype=np.float32)
        ctx[ctx.step_params.get("output", self.name)] = Form(
            data=block,
            dims=[feature_dim, "statistic"],
            labels={
                feature_dim: {name: i for i, name in enumerate(features)},
                "statistic": {"T": 0, "P": 1},
            },
            info={"missing_code": np.nan},
        )
        self._export = {"n_features": len(features), "n_groups": len(groups), "groups": groups, "method": "paired_t_test"}
        print(f"[ttest_paired] {len(features)} features, {len(groups)} groups")

    def _run_vectors(self, ctx: Context, inputs) -> None:
        """Paired t-test on two one-dimensional vectors, paired by position."""

        left = _vector_values(inputs[0], "ttest_paired", 1)
        right = _vector_values(inputs[1], "ttest_paired", 2)
        if left.size != right.size:
            raise StepError(
                f"ttest_paired: the two vectors carry {left.size} and {right.size} values; "
                f"paired input requires equal lengths"
            )
        finite = np.isfinite(left) & np.isfinite(right)
        first = left[finite]
        second = right[finite]
        n_pairs = int(first.size)
        if n_pairs < 2:
            raise StepError(
                f"ttest_paired: at least 2 paired finite values are required, got {n_pairs}"
            )
        try:
            statistic, pvalue = stats.ttest_rel(
                first, second,
                alternative=alternative(ctx.step_params),
            )
        except ValueError:
            statistic, pvalue = float("nan"), float("nan")
        mean_diff = float((first - second).mean())
        values = [float(statistic), float(pvalue), float(n_pairs), mean_diff]
        ctx[ctx.step_params.get("output", self.name)] = Form(
            data=np.asarray(values, dtype=np.float32),
            dims=["statistic"],
            labels={"statistic": {name: index for index, name in enumerate(_VECTOR_STATISTICS)}},
            info={"missing_code": np.nan, "mode": "vectors", "n_pairs": n_pairs, "mean_difference": mean_diff},
        )
        self._export = {
            "n_pairs": n_pairs,
            "n_groups": 2,
            "groups": ["input_1", "input_2"],
            "method": "paired_t_test",
            "mode": "vectors",
            "statistic": float(statistic),
            "p_value": float(pvalue),
            "mean_diff": mean_diff,
        }
        print(f"[ttest_paired] {n_pairs} paired values, t={float(statistic)}")

    def export(self, ctx: Context) -> dict:
        return self._export


_VECTOR_STATISTICS = ("t", "p", "n", "mean_diff")


def _is_vector(form) -> bool:
    """True for a 1-D vector or a single-column/single-row 2-D form."""

    if not isinstance(form, Form):
        return False
    data = np.asarray(form.data)
    return data.ndim == 1 or (data.ndim == 2 and 1 in data.shape)


def _vector_values(form, operator: str, index: int):
    """Flatten a 1-D vector or single-column 2-D form to a float vector."""

    if not isinstance(form, Form):
        raise StepError(
            f"{operator}: input {index} must be a form, got {type(form).__name__}"
        )
    data = np.asarray(form.data)
    if data.ndim == 1:
        axis = 0
    elif data.ndim == 2 and 1 in data.shape:
        axis = 0 if data.shape[1] == 1 else 1
    else:
        raise StepError(
            f"{operator}: input {index} must be a 1-D vector or a single column, "
            f"got shape {tuple(data.shape)}"
        )
    return np.moveaxis(data, axis, 0).reshape(-1).astype(np.float64)

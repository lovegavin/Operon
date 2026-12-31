# src/task/step/steps/missing.py
"""Missingness filter along one dimension."""

from __future__ import annotations

import numpy as np

from src.core import StepError
from src.task.context import Context
from src.task.step.base import Step
from ._observed_values import missing_mask


class MissingStep(Step):
    """Filter positions along one dimension by missing rate.

    Params:
        dim       : dimension to filter on
        threshold : maximum allowed missing rate
        output    : context key for the result (default: step name)
    """
    provider = 'operonsi-genetics'
    parameters_file = 'missing.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'missing',
     'version': '1.0.0',
     'kind': 'operator',
     'title': '缺失值过滤',
     'description': '按指定维度过滤缺失比例过高的样本或特征。',
     'category': '质量控制',
     'icon': 'Funnel',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {'missing_code': {'type': ['number', 'null']}},
                               'dims': [{'param': 'dim', 'default': None}],
                               'labels': [],
                               'parallel': []}],
                   'output': {'mode': 'subset',
                              'info': {'missing_code': {'type': ['number', 'null']},
                                       'ploidy': {'type': 'integer', 'optional': True},
                                       'representation': {'type': 'string',
                                                          'optional': True}}}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'inputs_arity': 1,
     'outputs': [],
     'output_parameter': 'output'}




    def run(self, ctx: Context, inputs) -> None:
        form = inputs[0]
        form.validate()
        dim = ctx.step_params.get("dim")
        threshold = ctx.step_params.get("threshold", 0.10)
        if (isinstance(threshold, (bool, np.bool_))
                or not isinstance(threshold, (int, float, np.integer, np.floating))
                or not 0 <= threshold <= 1):
            raise StepError("missing: threshold must be a number in [0, 1]")
        threshold = float(threshold)
        out_name = ctx.step_params.get("output", self.name)

        if "missing_code" not in form.info:
            raise StepError(
                f"Form has no info['missing_code']. "
                f"Available: {sorted(form.info)}"
            )
        if dim not in form.dims:
            raise StepError(
                f"Dim '{dim}' is not present on the form. "
                f"Available: {form.dims}"
            )

        axis = form.dims.index(dim)
        other_axes = tuple(i for i in range(form.data.ndim) if i != axis)

        mask = missing_mask(form.data, form.info)
        if any(form.data.shape[i] == 0 for i in other_axes):
            raise StepError("missing: cannot compute rates over empty dimensions")
        per_pos = mask.mean(axis=other_axes)
        keep = per_pos <= threshold
        n_before = form.data.shape[axis]
        n_after = int(keep.sum())

        if n_after == 0:
            raise StepError(
                f"missing: threshold removed every position along "
                f"'{dim}'. threshold={threshold}"
            )

        kept = np.where(keep)[0]
        new_form = form.subset_axis(dim, kept)
        ctx[out_name] = new_form

        pos_to_label = {v: k for k, v in form.labels[dim].items()}
        missing_rate_by_label = {
            pos_to_label[i]: float(per_pos[i])
            for i in range(n_before)
        }

        self._export_data = {
            "dim": dim,
            "threshold": threshold,
            "n_before": int(n_before),
            "n_after": n_after,
            "n_removed": int(n_before - n_after),
            "missing_rate_by_label": missing_rate_by_label,
            "kept_labels": [
                pos_to_label[int(i)] for i in kept
            ],
        }

        ctx.metadata.setdefault(self.name, {})[out_name] = {
            "dim": dim,
            "threshold": threshold,
            "n_before": int(n_before),
            "n_after": n_after,
            "n_removed": int(n_before - n_after),
        }

        print(
            f"[missing] dim='{dim}' {n_before} -> {n_after} "
            f"(threshold={threshold})"
        )

    def export(self, ctx: Context) -> dict:
        return self._export_data
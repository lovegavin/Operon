"""Numerically stable softmax along one matrix axis."""
from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.core.forms.metadata import project_metadata
from src.task.context import Context
from src.task.step.base import Step
from ._matrix_common import numeric_values


class SoftmaxStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'softmax.SoftmaxStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'softmax',
     'version': '1.0.1',
     'kind': 'operator',
     'title': 'Softmax',
     'category': 'Data',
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
     'dependencies': [],
     'dependency_imports': [],
     'inputs_arity': 1,
     'outputs': [],
     'output_parameter': 'output',
     'description': 'Softmax：接收 1 个输入，输出 Form；主要参数：样本维度、特征维度、分析维度。'}

    def run(self, ctx: Context, inputs) -> None:
        form = inputs[0]
        data = numeric_values(form)
        if data.ndim != 2:
            raise StepError(f"expected a 2D form, got ndim={data.ndim}")
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        if sample_dim == feature_dim:
            raise StepError("sample_dim and feature_dim must be different")
        if sample_dim not in form.dims or feature_dim not in form.dims:
            raise StepError(f"expected dims {sample_dim!r} and {feature_dim!r}, got {form.dims}")
        dim = ctx.step_params.get("dim", "feature")
        if dim not in form.dims:
            raise StepError(f"dim {dim!r} not in {form.dims}")
        axis = form.dims.index(dim)
        if (np.isfinite(data).sum(axis=axis) < 1).any():
            raise StepError("insufficient observed entries along the requested dimension")
        if data.shape[axis] < 2:
            raise StepError(f"{self.name} needs at least two entries along {dim!r}")
        out = self._transform(data, axis, ctx.step_params)
        info, axis_info = project_metadata(form, derived=True)
        info.update(missing_code=np.nan, transform="softmax")
        ctx[ctx.step_params.get("output", self.name)] = Form(
            data=np.asarray(out, dtype=np.float32),
            dims=list(form.dims),
            labels={name: dict(values) for name, values in form.labels.items()},
            info=info, axis_info=axis_info,
        )
        self._export = {
            "dim": dim,
            "n_samples": int(data.shape[form.dims.index(sample_dim)]),
            "n_features": int(data.shape[form.dims.index(feature_dim)]),
        }
        print(f"[{self.name}] scaled along {dim}")

    def export(self, ctx: Context) -> dict:
        return self._export

    def _transform(self, data, axis, params):
        filled = np.where(np.isfinite(data), data, -np.inf)
        shifted = filled - np.max(filled, axis=axis, keepdims=True)
        exp = np.exp(shifted)
        total = np.sum(exp, axis=axis, keepdims=True)
        return np.where(np.isnan(data), np.nan, exp / total)

# src/task/step/steps/pca.py
"""Principal component analysis.

Compresses one dimension of a 2D form into a small number of principal
components. The other dimension becomes the "observation" axis of the
output.

Missing cells contribute a zero score after scaling by observed moments.
The output retains observation annotations and declares score semantics.

Layout:
    input  : [<dim_to_compress>, <observation_dim>]  (any 2D orientation)
    output : [<observation_dim>, component]
"""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from src.core.forms.metadata import project_metadata
from ._principal_components import decompose


class PcaStep(Step):
    """PCA along one dimension.

    Params:
        dim          : dimension to compress
        n_components : number of components to keep (default 10)
        output       : context key for the result (default: step name)
    """
    provider = 'operonsi-genetics'
    parameters_file = 'pca.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'pca',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'PCA',
     'description': '标准化数据，提取主成分；缺失值以特征均值填充。',
     'category': '统计分析',
     'icon': 'ChartScatter',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {'missing_code': {'type': ['number', 'null']}},
                               'dims': [{'param': 'dim', 'default': None}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2}],
                   'output': {'mode': 'pca'}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'inputs_arity': 1,
     'outputs': [],
     'output_parameter': 'output',
     'title_aliases': ['主成分分析']}




    def run(self, ctx: Context, inputs) -> None:
        form = inputs[0]
        dim = ctx.step_params.get("dim")
        n_components = ctx.step_params.get("n_components", 10)
        out_name = ctx.step_params.get("output", self.name)

        if form.data.ndim != 2:
            raise StepError(
                f"pca currently supports only 2D forms. "
                f"Got ndim={form.data.ndim}."
            )
        if dim not in form.dims:
            raise StepError(
                f"Dim '{dim}' is not present. Available: {form.dims}"
            )
        if "missing_code" not in form.info:
            raise StepError(
                f"Form has no info['missing_code']. "
                f"Available: {sorted(form.info)}"
            )

        compress_axis = form.dims.index(dim)
        other_axis = 1 - compress_axis

        obs_dim_name = form.dims[other_axis]
        if obs_dim_name == "component":
            raise StepError("pca: observation dimension conflicts with component")
        u, singular, _, explained = decompose(form, obs_dim_name, dim, n_components, True)
        k = len(singular)
        scores = (u * singular).astype(np.float32)

        out_labels = {
            obs_dim_name: dict(form.labels[obs_dim_name]),
            "component": {f"PC{i + 1}": i for i in range(k)},
        }

        new_info, new_axis_info = project_metadata(form, keep_dims=[obs_dim_name], derived=True)
        new_info.update(missing_code=np.nan, representation='scores')
        ctx[out_name] = Form(
            data=scores,
            dims=[obs_dim_name, "component"],
            labels=out_labels,
            info=new_info,
            axis_info=new_axis_info,
        )

        self._export_data = {
            "dim": dim,
            "n_components": k,
            "n_observations": int(scores.shape[0]),
            "explained_variance_ratio": [
                float(v) for v in explained
            ],
            "singular_values": singular.tolist(),
        }

        ctx.metadata.setdefault(self.name, {})[out_name] = {
            "dim": dim,
            "n_components": k,
            "explained_variance_ratio": [
                float(v) for v in explained
            ],
        }

        print(
            f"[pca] compressed '{dim}' -> {k} components, "
            + ", ".join(f"PC{i+1}={value:.3f}" for i, value in enumerate(explained[:2]))
        )

    def export(self, ctx: Context) -> dict:
        return self._export_data

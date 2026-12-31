"""PCA feature loadings from a two-dimensional form."""
from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step

from src.core.forms.metadata import project_metadata
from ._principal_components import decompose


class PcaLoadingsStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'pca_loadings.PcaLoadingsStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'pca_loadings',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'PCA loadings',
     'category': 'Machine Learning',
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
     'description': 'PCA loadings：接收 1 个输入，输出 Form；主要参数：样本维度、特征维度、主成分数、标准化。'}

    def run(self, ctx: Context, inputs) -> None:
        form = inputs[0]
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        n_components = ctx.step_params.get("n_components", 10)
        scale = ctx.step_params.get("scale", True)
        out_name = ctx.step_params.get("output", self.name)
        if feature_dim == "component":
            raise StepError("pca_loadings: feature dimension conflicts with component")
        _, _, vt, explained = decompose(form, sample_dim, feature_dim, n_components, scale)
        k = len(vt)
        loadings = vt.T.astype(np.float32)
        features = sorted(form.labels[feature_dim], key=form.labels[feature_dim].get)
        info, axes = project_metadata(form, keep_dims=[feature_dim], derived=True)
        info["missing_code"] = np.nan
        out = Form(
            data=loadings,
            dims=[feature_dim, "component"],
            labels={feature_dim: {name: i for i, name in enumerate(features)},
                    "component": {f"PC{i + 1}": i for i in range(k)}},
            info=info, axis_info=axes,
        )
        out.validate()
        ctx[out_name] = out
        self._export_data = {"n_components": k, "scale": scale,
                             "explained_variance_ratio": [float(v) for v in explained],
                             "features": features}

    def export(self, ctx: Context) -> dict:
        return getattr(self, "_export_data", {})

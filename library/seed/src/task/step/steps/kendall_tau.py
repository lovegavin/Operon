"""Pairwise Kendall tau between two feature matrices."""
from __future__ import annotations

import numpy as np
from scipy import stats

from src.core import StepError
from src.task.context import Context
from src.task.step.base import Step

from ._ext_common import labels_in_order, make_form
from ._observed_values import observed_matrix


class KendallTauStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'kendall_tau.KendallTauStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
                    {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'kendall_tau',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Kendall tau',
     'category': 'Statistics',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': 'sample'},
                                        {'param': 'feature_x', 'default': 'feature'}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2},
                              {'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': 'sample'},
                                        {'param': 'feature_y', 'default': 'feature'}],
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
     'inputs_arity': 2,
     'outputs': [],
     'output_parameter': 'output',
     'description': 'Kendall tau：接收 2 个输入，输出 Form；主要参数：样本维度、Feature X、Feature Y。'}

    def run(self, ctx: Context, inputs) -> None:
        xform, yform = inputs
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        fx = ctx.step_params.get("feature_x", "feature")
        fy = ctx.step_params.get("feature_y", "feature")
        out_name = ctx.step_params.get("output", self.name)
        X = observed_matrix(xform, sample_dim, fx, "kendall_tau")
        Y = observed_matrix(yform, sample_dim, fy, "kendall_tau")
        xs = labels_in_order(xform, sample_dim)
        positions = yform.labels[sample_dim]
        shared = [s for s in xs if s in positions]
        if len(shared) < 3:
            raise StepError("kendall_tau needs at least three shared samples")
        X = X[[xform.labels[sample_dim][s] for s in shared]]
        Y = Y[[positions[s] for s in shared]]
        xf = labels_in_order(xform, fx)
        yf = labels_in_order(yform, fy)
        tau = np.full((len(xf), len(yf)), np.nan, dtype=np.float64)
        for i in range(len(xf)):
            for j in range(len(yf)):
                mask = np.isfinite(X[:, i]) & np.isfinite(Y[:, j])
                if mask.sum() >= 3:
                    tau[i, j] = float(stats.kendalltau(X[mask, i], Y[mask, j]).statistic)
        out_fy = fy if fy != fx else f"{fy}_b"
        out = make_form(tau, [fx, out_fy],
                        {fx: {name: i for i, name in enumerate(xf)},
                         out_fy: {name: i for i, name in enumerate(yf)}})
        ctx[out_name] = out
        self._export_data = {"n_x": len(xf), "n_y": len(yf), "tau": tau.tolist()}

    def export(self, ctx: Context) -> dict:
        return getattr(self, "_export_data", {})

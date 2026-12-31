"""Fleiss' kappa for several raters on a subject x category count table."""
from __future__ import annotations

import numpy as np
from statsmodels.stats.inter_rater import fleiss_kappa

from src.core import StepError
from src.task.context import Context
from src.task.step.base import Step
from ._stats20_common import scalar_form, table


class FleissKappaStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'fleiss_kappa.FleissKappaStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'fleiss_kappa',
     'version': '1.0.0',
     'kind': 'operator',
     'title': "Fleiss' kappa",
     'category': 'Statistics',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'subject_dim', 'default': 'subject'},
                                        {'param': 'category_dim', 'default': 'category'}],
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
     'description': "Fleiss' kappa：接收 1 个输入，输出 Form；主要参数：Subject Dim、Category Dim、方法。"}

    def run(self, ctx: Context, inputs) -> None:
        data, subjects, categories = table(
            inputs[0], ctx.step_params.get("subject_dim", "subject"),
            ctx.step_params.get("category_dim", "category"), "fleiss_kappa",
        )
        if np.any(data < 0) or np.any(data != np.floor(data)):
            raise StepError("fleiss_kappa: cell counts must be non-negative integers")
        totals = data.sum(axis=1)
        if (min(data.shape) < 2 or np.any(totals < 2) or not np.all(totals == totals[0])
                or (data.sum(axis=0) > 0).sum() < 2):
            raise StepError("fleiss_kappa: need two categories and an equal number of at least two ratings per subject")
        method = ctx.step_params.get("method", "fleiss")
        if method not in ("fleiss", "randolph"):
            raise StepError("fleiss_kappa: unknown method")
        kappa = float(fleiss_kappa(data, method=method))
        if not np.isfinite(kappa):
            raise StepError("fleiss_kappa: undefined coefficient")
        form = scalar_form([kappa, len(subjects), len(categories)],
                           ["kappa", "n_subjects", "n_categories"], "fleiss_kappa")
        ctx[ctx.step_params.get("output", self.name)] = form
        self._export = {"kappa": kappa, "method": method,
                        "n_subjects": len(subjects), "n_categories": len(categories)}
        print(f"[fleiss_kappa] kappa={kappa:.6g}")

    def export(self, ctx: Context) -> dict:
        return self._export

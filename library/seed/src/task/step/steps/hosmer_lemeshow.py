"""Hosmer-Lemeshow goodness-of-fit test for binary predictions."""
from __future__ import annotations

import numpy as np
from scipy import stats

from src.core import StepError
from src.task.context import Context
from src.task.step.base import Step

from ._stats21_common import numeric_column, table_frame
from ._ext_common import make_form


class HosmerLemeshowStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'hosmer_lemeshow.HosmerLemeshowStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'hosmer_lemeshow',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Hosmer-Lemeshow test',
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
     'description': 'Hosmer-Lemeshow test：接收 1 个输入，输出 Form；主要参数：样本维度、特征维度、Outcome Label、Probability '
                    'Label、分组顺序。'}

    def run(self, ctx: Context, inputs) -> None:
        form = inputs[0]
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        outcome_label = ctx.step_params["outcome_label"]
        probability_label = ctx.step_params["probability_label"]
        groups = ctx.step_params.get("groups", 10)
        out_name = ctx.step_params.get("output", self.name)
        if outcome_label == probability_label:
            raise StepError("hosmer_lemeshow: outcome_label and probability_label must differ")
        if not isinstance(groups, int) or groups < 3:
            raise StepError("hosmer_lemeshow: groups must be an integer of at least 3 for positive df")
        frame = table_frame(form, sample_dim, feature_dim, "hosmer_lemeshow")
        outcome = numeric_column(frame, outcome_label, "hosmer_lemeshow")
        probability = numeric_column(frame, probability_label, "hosmer_lemeshow")
        keep = np.isfinite(outcome) & np.isfinite(probability)
        outcome, probability = outcome[keep], probability[keep]
        if outcome.size < groups:
            raise StepError("hosmer_lemeshow: fewer observations than groups")
        if not np.all(np.isin(outcome, (0.0, 1.0))):
            raise StepError("hosmer_lemeshow: outcome must be binary 0/1")
        if np.unique(outcome).size != 2:
            raise StepError("hosmer_lemeshow: both outcome classes are required")
        if np.any(probability < 0.0) or np.any(probability > 1.0):
            raise StepError("hosmer_lemeshow: probabilities must lie in [0, 1]")

        # Match R ResourceSelection::hoslem.test: unique quantile breakpoints
        # with right-closed intervals, then observed/expected counts per bin.
        breaks = np.unique(np.quantile(probability, np.linspace(0.0, 1.0, groups + 1)))
        if breaks.size < 2:
            raise StepError("hosmer_lemeshow: probabilities have no spread")
        bins = np.searchsorted(breaks[1:-1], probability, side="left")
        populated = np.unique(bins)
        n_bins = len(populated)
        if n_bins < 3:
            raise StepError("hosmer_lemeshow: fewer than three populated bins")

        statistic = 0.0
        for b in populated:
            mask = bins == b
            observed_1 = float(outcome[mask].sum())
            observed_0 = float(mask.sum()) - observed_1
            expected_1 = float(probability[mask].sum())
            expected_0 = float((1.0 - probability[mask]).sum())
            for observed, expected in ((observed_0, expected_0), (observed_1, expected_1)):
                if expected <= 0:
                    raise StepError("hosmer_lemeshow: zero expected count in a populated bin")
                statistic += (observed - expected) ** 2 / expected
        df = n_bins - 2
        p = float(stats.chi2.sf(statistic, df))
        out = make_form(
            [[statistic], [float(df)], [p], [float(n_bins)], [float(outcome.size)]],
            ["statistic", "value"],
            {
                "statistic": {"statistic": 0, "df": 1, "p": 2, "n_bins": 3, "n": 4},
                "value": {"value": 0},
            },
            dtype=np.float64,
        )
        ctx[out_name] = out
        self._export_data = {
            "statistic": float(statistic),
            "df": int(df),
            "p": p,
            "n_bins": n_bins,
            "n": int(outcome.size),
            "groups": groups,
        }
        print(f"[hosmer_lemeshow] chisq={statistic:.4f}, df={df}, p={p:.4g}")

    def export(self, ctx: Context) -> dict:
        return getattr(self, "_export_data", {})

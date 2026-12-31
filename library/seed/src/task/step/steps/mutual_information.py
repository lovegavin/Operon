"""Mutual information between each feature and a target label."""
from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from ._ext_common import labels_in_order
from ._matrix_common import _impute
from ._metric_common import label_series
from ._observed_values import missing_mask, observed_matrix


class MutualInformationStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'mutual_information.MutualInformationStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
                    {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'mutual_information',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Mutual information',
     'category': 'Machine Learning',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': 'sample'},
                                        {'param': 'feature_dim', 'default': 'feature'}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2},
                              {'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'sample_dim', 'default': 'sample'},
                                        {'param': 'label_dim', 'default': 'label'}],
                               'labels': [],
                               'parallel': [],
                               'ndim': 2}],
                   'output': {'mode': 'declare',
                              'schema': {'ndim': 2,
                                         'numeric': True,
                                         'info_open': True,
                                         'axis_info_open': True}}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'dependencies': ['scikit-learn>=1.5'],
     'dependency_imports': ['sklearn'],
     'inputs_arity': 2,
     'outputs': [],
     'output_parameter': 'output',
     'description': 'Mutual information：接收 2 个输入，输出 Form；主要参数：样本维度、特征维度、标签维度、目标字段、Task、邻居数。'}

    def run(self, ctx: Context, inputs) -> None:
        try:
            from sklearn.feature_selection import mutual_info_classif, mutual_info_regression
        except ImportError as exc:
            raise StepError("mutual_information: scikit-learn is required") from exc
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        label_dim = ctx.step_params.get("label_dim", "label")
        task = ctx.step_params.get("task", "classification")
        seed = ctx.step_params.get("random_state", 0)
        neighbors = ctx.step_params.get("n_neighbors", 3)
        if task not in ("classification", "regression"):
            raise StepError("mutual_information: unknown task")
        if type(seed) is not int or not 0 <= seed <= 2**32 - 1:
            raise StepError("mutual_information: random_state must be a nonnegative 32-bit integer")
        if type(neighbors) is not int or neighbors < 1:
            raise StepError("mutual_information: n_neighbors must be a positive integer")
        x = observed_matrix(inputs[0], sample_dim, feature_dim, "mutual_information")
        samples = labels_in_order(inputs[0], sample_dim)
        features = labels_in_order(inputs[0], feature_dim)
        target = ctx.step_params.get("target_label")
        labels = inputs[1]
        labels.validate()
        if "missing_code" not in labels.info:
            raise StepError("mutual_information: numeric labels require info.missing_code")
        missing_mask(labels.data, labels.info)
        if not isinstance(target, str) or target not in labels.labels.get(label_dim, {}):
            raise StepError("mutual_information: target_label is missing or unknown")
        names, values = label_series(labels, sample_dim, label_dim, target, "mutual_information")
        lookup = dict(zip(names, values, strict=True))
        common = [i for i, name in enumerate(samples) if name in lookup]
        if len(common) < 8:
            raise StepError(f"mutual_information: need at least 8 shared samples, got {len(common)}")
        keep = [i for i in common if lookup[samples[i]] is not None]
        if len(keep) < 8:
            raise StepError("mutual_information: need at least 8 observed targets")
        targets = [lookup[samples[i]] for i in keep]
        if task == "classification":
            classes, yy, counts = np.unique(targets, return_inverse=True, return_counts=True)
            if len(classes) < 2 or np.sum(counts > 1) < 2:
                raise StepError("mutual_information: need at least two classes with repeated observations")
            estimate = mutual_info_classif
        else:
            try:
                yy = np.asarray(targets, dtype=np.float64)
            except (TypeError, ValueError) as exc:
                raise StepError("mutual_information: expected numeric targets") from exc
            if not np.isfinite(yy).all():
                raise StepError("mutual_information: expected finite targets")
            estimate = mutual_info_regression
        X = x[keep]
        if neighbors >= len(keep) or np.isnan(X).all(axis=0).any():
            raise StepError("mutual_information: insufficient aligned observations for features or neighbors")
        X = _impute(X)
        scores = estimate(X, yy, n_neighbors=neighbors, random_state=seed)
        ctx[ctx.step_params.get("output", self.name)] = Form(
            data=np.asarray(scores, dtype=np.float32).reshape(-1, 1), dims=[feature_dim, "statistic"],
            labels={feature_dim: {name: i for i, name in enumerate(features)}, "statistic": {"score": 0}},
            info={"missing_code": np.nan, "task": task, "n_neighbors": neighbors},
        )
        self._export = {"n_samples": len(keep), "n_features": len(features), "task": task}
        print(f"[{self.name}] {self._export}")

    def export(self, ctx: Context) -> dict:
        return self._export

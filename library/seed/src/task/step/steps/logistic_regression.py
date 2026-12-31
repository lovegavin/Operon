"""Logistic regression classifier (L1 or L2 penalty)."""
from __future__ import annotations
from ._ml_common import _ClassificationBase


class LogisticRegressionStep(_ClassificationBase):
    provider = 'operonsi-core'
    parameters_file = 'logistic_regression.LogisticRegressionStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
                    {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'logistic_regression',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Logistic regression',
     'category': 'Machine Learning',
     'icon': 'Brain',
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
     'description': 'Logistic regression：接收 2 个输入，输出 Form；主要参数：样本维度、特征维度、标签维度、目标字段、测试集比例、交叉验证折数。'}

    def _build_model(self, params, random_state):
        from inspect import signature
        from math import isfinite

        from sklearn.linear_model import LogisticRegression
        from src.core import StepError

        c = float(params.get("C", 1.0))
        penalty = params.get("penalty", "l2")
        if not isfinite(c) or c <= 0 or penalty not in ("l1", "l2"):
            raise StepError("Require positive C and l1 or l2 regularization")
        supported = signature(LogisticRegression).parameters
        options = {"alpha": 1 / c} if "alpha" in supported else {"C": c}
        if "penalty" in supported and supported["penalty"].default != "deprecated":
            options["penalty"] = penalty
        else:
            options["l1_ratio"] = float(penalty == "l1")
        return LogisticRegression(
            **options,
            solver="saga" if penalty == "l1" else "lbfgs",
            max_iter=2000,
            class_weight=params.get("class_weight"),
            random_state=random_state,
        )

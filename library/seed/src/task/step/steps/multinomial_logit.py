"""Multinomial logistic regression for a nominal response."""
from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step

from ._stats21_common import design_matrix, numeric_column, table_frame


class MultinomialLogitStep(Step):
    provider = 'operonsi-core'
    """Maximum-likelihood multinomial logit with the first level as reference."""
    parameters_file = 'multinomial_logit.MultinomialLogitStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'multinomial_logit',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Multinomial logistic regression',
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
                                         'info_open': True,
                                         'axis_info_open': True}}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'dependencies': ['statsmodels>=0.14'],
     'dependency_imports': ['statsmodels'],
     'inputs_arity': 1,
     'outputs': [],
     'output_parameter': 'output',
     'description': 'Maximum-likelihood multinomial logit with the first level as reference.'}


    def run(self, ctx: Context, inputs) -> None:
        import statsmodels.api as sm

        sample_dim = ctx.step_params.get("sample_dim", "sample")
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        response_label = ctx.step_params["response_label"]
        predictors = list(ctx.step_params["predictors"])
        categorical = list(ctx.step_params.get("categorical", []))
        if response_label in predictors:
            raise StepError(f"{self.name}: response cannot also be a predictor")
        missing = [name for name in categorical if name not in predictors]
        if missing:
            raise StepError(
                f"{self.name}: categorical names not in predictors: {missing}"
            )
        frame = table_frame(inputs[0], sample_dim, feature_dim, self.name)
        if response_label not in frame.columns:
            raise StepError(f"{self.name}: response {response_label!r} not found")
        for name in predictors:
            if name not in frame.columns:
                raise StepError(f"{self.name}: predictor {name!r} not found")

        valid = frame[response_label].notna().to_numpy()
        for name in predictors:
            if name in categorical:
                valid &= frame[name].notna().to_numpy()
            else:
                valid &= np.isfinite(numeric_column(frame, name, self.name))
        frame = frame.loc[valid].reset_index(drop=True)
        if len(frame) < 5:
            raise StepError(f"{self.name}: fewer than five complete rows")

        # Choose the reference before stringifying numeric codes (2 precedes 10).
        outcomes_raw = frame[response_label].tolist()
        ordered = sorted(set(outcomes_raw))
        levels = [str(value) for value in ordered]
        if len(levels) < 2:
            raise StepError(f"{self.name}: response needs at least two levels")
        mapping = {level: i for i, level in enumerate(ordered)}
        y = np.asarray([mapping[value] for value in outcomes_raw], dtype=np.int64)
        if np.any(np.bincount(y) < 2):
            raise StepError(f"{self.name}: every response level needs at least two rows")
        design, terms = design_matrix(frame, predictors, categorical, self.name)
        if len(y) <= design.shape[1] + len(levels):
            raise StepError(f"{self.name}: not enough observations for the model")
        maxiter = ctx.step_params.get("maxiter", 200)
        if type(maxiter) is not int or maxiter < 20:
            raise StepError(f"{self.name}: maxiter must be an integer of at least 20")
        try:
            with np.errstate(over="raise", invalid="raise", divide="raise"):
                result = sm.MNLogit(y, design).fit(disp=False, maxiter=maxiter)
        except (ValueError, FloatingPointError, np.linalg.LinAlgError) as exc:
            raise StepError(f"{self.name}: fit failed: {exc}") from exc

        if not result.mle_retvals["converged"]:
            raise StepError(f"{self.name}: multinomial likelihood did not converge")
        params = np.asarray(result.params, dtype=np.float64)
        scores = np.column_stack((np.zeros(len(y)), design @ params))
        if np.all(scores[np.arange(len(y)), y] > np.partition(scores, -2, axis=1)[:, -2]):
            raise StepError(f"{self.name}: complete separation of response classes")
        bse = np.asarray(result.bse, dtype=np.float64)
        pvalues = np.asarray(result.pvalues, dtype=np.float64)
        conf = np.asarray(result.conf_int(), dtype=np.float64)
        outcomes = levels[1:]
        rows = []
        row_labels = []
        for j, outcome in enumerate(outcomes):
            for i, term in enumerate(terms):
                coef = float(params[i, j])
                se = float(bse[i, j])
                z = coef / se if np.isfinite(se) and se > 0 else float("nan")
                low, high = float(conf[j, i, 0]), float(conf[j, i, 1])
                rows.append(
                    [
                        coef,
                        se,
                        z,
                        float(pvalues[i, j]),
                        low,
                        high,
                        float(np.exp(coef)),
                        float(np.exp(low)),
                        float(np.exp(high)),
                    ]
                )
                row_labels.append(f"{term}|{outcome}")

        block = np.asarray(rows, dtype=np.float64)
        if not np.isfinite(block).all() or not np.isfinite([result.llf, result.aic]).all():
            raise StepError(f"{self.name}: nonfinite coefficient statistics")
        if len(set(row_labels)) != len(row_labels):
            raise StepError(f"{self.name}: ambiguous coefficient labels")
        output = Form(
            data=block,
            dims=["row", "statistic"],
            labels={
                "row": {name: i for i, name in enumerate(row_labels)},
                "statistic": {
                    "coef": 0,
                    "se": 1,
                    "z": 2,
                    "P": 3,
                    "CI_low": 4,
                    "CI_high": 5,
                    "exp_coef": 6,
                    "exp_CI_low": 7,
                    "exp_CI_high": 8,
                },
            },
            info={
                "missing_code": np.nan,
                "reference": levels[0],
                "levels": levels,
                "n": int(len(y)),
                "llf": float(result.llf),
                "aic": float(result.aic),
            },
        )
        output.validate()
        ctx[ctx.step_params.get("output", self.name)] = output
        self._export = {
            "terms": terms,
            "levels": levels,
            "reference": levels[0],
            "coef": params.tolist(),
            "se": bse.tolist(),
            "p": pvalues.tolist(),
            "llf": float(result.llf),
            "aic": float(result.aic),
            "n": int(len(y)),
        }
        print(f"[{self.name}] n={len(y)}, levels={len(levels)}")

    def export(self, ctx: Context) -> dict:
        return self._export

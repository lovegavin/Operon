"""Ordinal logistic regression with a proportional-odds model."""
from __future__ import annotations

import numpy as np
from scipy import stats

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from ._stats21_common import design_matrix, table_frame


class OrdinalLogisticStep(Step):
    provider = 'operonsi-core'
    """Proportional-odds ordinal regression via statsmodels OrderedModel."""
    parameters_file = 'ordinal_logistic.OrdinalLogisticStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'ordinal_logistic',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Ordinal logistic regression',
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
     'description': 'Proportional-odds ordinal regression via statsmodels OrderedModel.'}


    def run(self, ctx: Context, inputs) -> None:
        from statsmodels.miscmodels.ordinal_model import OrderedModel

        form = inputs[0]
        sample_dim = ctx.step_params.get("sample_dim", "sample")
        feature_dim = ctx.step_params.get("feature_dim", "feature")
        frame = table_frame(form, sample_dim, feature_dim, "ordinal_logistic")
        response_label = ctx.step_params["response_label"]
        predictors = list(ctx.step_params["predictors"])
        categorical = list(ctx.step_params.get("categorical", []))
        if response_label in predictors:
            raise StepError(f"{self.name}: response cannot also be a predictor")
        missing = [name for name in categorical if name not in predictors]
        if missing:
            raise StepError(
                f"ordinal_logistic: categorical names not in predictors: {missing}"
            )
        if response_label not in frame.columns:
            raise StepError(
                f"ordinal_logistic: response {response_label!r} not found"
            )
        for name in predictors:
            if name not in frame.columns:
                raise StepError(
                    f"ordinal_logistic: predictor {name!r} not found"
                )

        valid = frame[response_label].notna()
        for name in predictors:
            if name in categorical:
                valid &= frame[name].notna()
            else:
                valid &= np.isfinite(
                    __import__("pandas").to_numeric(frame[name], errors="coerce")
                )
        frame = frame.loc[valid].reset_index(drop=True)
        if len(frame) < 5:
            raise StepError("ordinal_logistic: fewer than five complete rows")

        # Numeric ordering determines the cumulative likelihood and the cut points.
        raw = frame[response_label].tolist()
        ordered = sorted(set(raw))
        levels = [str(value) for value in ordered]
        if len(levels) < 2:
            raise StepError("ordinal_logistic: response needs at least two levels")
        mapping = {value: i for i, value in enumerate(ordered)}
        y = np.asarray([mapping[value] for value in raw], dtype=np.int64)
        x_full, names_full = design_matrix(
            frame, predictors, categorical, "ordinal_logistic"
        )
        # OrderedModel supplies the cut points itself and rejects a constant
        # column in exog, so drop the intercept produced by design_matrix.
        if names_full and names_full[0] == "Intercept":
            x = x_full[:, 1:]
            names = names_full[1:]
        else:
            x = x_full
            names = names_full
        if x.shape[1] == 0:
            raise StepError("ordinal_logistic: no predictor columns remain")

        distr_name = ctx.step_params.get("distr", "logit")
        if distr_name not in ("logit", "probit"):
            raise StepError(f"{self.name}: distr must be logit or probit")
        terms = names + [f"threshold_{i}" for i in range(1, len(levels))]
        if len(terms) != len(set(terms)) or len(terms) >= len(y):
            raise StepError(f"{self.name}: need distinct terms and positive residual degrees of freedom")
        maxiter = ctx.step_params.get("maxiter", 200)
        if type(maxiter) is not int or maxiter < 20:
            raise StepError(f"{self.name}: maxiter must be an integer of at least 20")
        try:
            result = OrderedModel(y, x, distr=distr_name).fit(
                method="bfgs", maxiter=maxiter, disp=False, gtol=1e-7
            )
        except Exception as exc:  # statsmodels raises several optimizer errors
            raise StepError(f"ordinal_logistic: fit failed: {exc}") from exc

        if not result.mle_retvals["converged"]:
            raise StepError(f"{self.name}: ordinal likelihood did not converge")
        params = np.asarray(result.params, dtype=np.float64)
        bse = np.asarray(result.bse, dtype=np.float64)
        pvalues = np.asarray(result.pvalues, dtype=np.float64)
        conf = np.asarray(result.conf_int(), dtype=np.float64)
        n_terms = x.shape[1]
        n_thresholds = len(params) - n_terms
        if n_thresholds != len(levels) - 1:
            raise StepError("ordinal_logistic: unexpected parameter vector length")

        # OrderedModel stores the first cut point directly and later cut
        # points as exponentiated increments; report the actual thresholds.
        thresholds = np.asarray(
            result.model.transform_threshold_params(params)[1:-1], dtype=np.float64
        )
        boundaries = np.r_[-np.inf, thresholds, np.inf]
        score = x @ params[:n_terms]
        if np.all((score > boundaries[y]) & (score < boundaries[y + 1])):
            raise StepError(f"{self.name}: complete separation of response classes")
        if not np.isfinite(bse).all() or np.any(bse <= 0):
            raise StepError(f"{self.name}: cannot estimate parameter standard errors")
        raw_thresholds = params[-n_thresholds:]
        cov = np.asarray(result.cov_params(), dtype=np.float64)
        gamma_cov = cov[-n_thresholds:, -n_thresholds:]
        jac = np.zeros((n_thresholds, n_thresholds), dtype=np.float64)
        jac[:, 0] = 1.0
        for j in range(1, n_thresholds):
            jac[j, 1 : j + 1] = np.exp(raw_thresholds[1 : j + 1])
        threshold_se = np.sqrt(np.maximum(np.diag(jac @ gamma_cov @ jac.T), 0.0))

        rows = []
        for i in range(n_terms):
            se = bse[i]
            z = params[i] / se if np.isfinite(se) and se > 0 else np.nan
            rows.append(
                [
                    params[i],
                    se,
                    z,
                    pvalues[i],
                    conf[i, 0],
                    conf[i, 1],
                ]
            )
        zcrit = float(stats.norm.ppf(0.975))
        for i in range(n_thresholds):
            value = thresholds[i]
            se = threshold_se[i]
            z = value / se if np.isfinite(se) and se > 0 else np.nan
            p = float(2.0 * stats.norm.sf(abs(z))) if np.isfinite(z) else np.nan
            rows.append(
                [
                    value,
                    se,
                    z,
                    p,
                    value - zcrit * se,
                    value + zcrit * se,
                ]
            )
        block = np.asarray(rows, dtype=np.float64)
        if not np.isfinite(block).all() or not np.isfinite([result.llf, result.aic]).all():
            raise StepError(f"{self.name}: nonfinite coefficient statistics")
        output = Form(
            data=block,
            dims=["term", "statistic"],
            labels={
                "term": {name: i for i, name in enumerate(terms)},
                "statistic": {
                    "coef": 0,
                    "se": 1,
                    "z": 2,
                    "P": 3,
                    "CI_low": 4,
                    "CI_high": 5,
                },
            },
            info={
                "missing_code": np.nan,
                "levels": levels,
                "n": int(len(y)),
                "distr": distr_name,
                "loglike": float(result.llf),
                "aic": float(result.aic),
                "thresholds": [float(value) for value in thresholds],
            },
        )
        output.validate()
        ctx[ctx.step_params.get("output", self.name)] = output
        self._export_data = {
            "n": int(len(y)),
            "n_levels": len(levels),
            "levels": levels,
            "distr": distr_name,
            "aic": float(result.aic),
            "loglike": float(result.llf),
            "terms": terms,
            "thresholds": [float(value) for value in thresholds],
        }
        print(
            f"[ordinal_logistic] n={len(y)}, levels={len(levels)}, "
            f"terms={len(terms)}"
        )

    def export(self, ctx: Context) -> dict:
        return self._export_data

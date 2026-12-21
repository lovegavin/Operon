"""Propensity-score ATT matching (b94)."""

from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.base import Step
from ._b94_common import column, controls, matrix, row_names, table


def _standardized_mean_difference(treated_values, control_values):
    """Standardized mean difference between two samples (pooled variance)."""
    treated_values = np.asarray(treated_values, dtype=float)
    control_values = np.asarray(control_values, dtype=float)
    if treated_values.size < 2 or control_values.size < 2:
        return float("nan")
    var_t = float(np.var(treated_values, ddof=1))
    var_c = float(np.var(control_values, ddof=1))
    pooled = float(np.sqrt((var_t + var_c) / 2.0))
    if pooled == 0.0:
        if treated_values.mean() == control_values.mean():
            return 0.0
        return float("nan")
    return float((treated_values.mean() - control_values.mean()) / pooled)


class PropensityScoreMatchingStep(Step):
    parameters_file = "propensity_score_matching.PropensityScoreMatchingStep.parameters.json"
    definition = {'id': 'propensity_score_matching', 'version': '1.0.1', 'title': 'Propensity-score ATT matching', 'description': 'Logistic propensity scores with one-to-one nearest-neighbour ATT matching.', 'category': 'Causal inference', 'icon': 'causal', 'protocol_version': 1, 'protocol_revision': '1.0', 'required_assets': [], 'kind': 'operator', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    def run(self, ctx, inputs):
        params = ctx.step_params
        form = inputs[0]
        t = column(form, params["treatment_column"])
        y = column(form, params["outcome_column"])
        cov, names = controls(form, params["covariate_columns"])
        X = np.column_stack(cov)
        if X.shape[0] < 4 or X.shape[1] < 1:
            raise ValueError("need at least one covariate and four samples")
        mu = X.mean(axis=0)
        sd = X.std(axis=0)
        sd[sd == 0] = 1.0
        Xs = (X - mu) / sd
        Xd = np.column_stack([np.ones(X.shape[0]), Xs])
        beta = np.zeros(Xd.shape[1])
        for _ in range(100):
            eta = np.clip(Xd @ beta, -30, 30)
            pr = 1.0 / (1.0 + np.exp(-eta))
            W = pr * (1.0 - pr) + 1e-9
            z = eta + (t - pr) / W
            beta_new = np.linalg.solve(Xd.T @ (Xd * W[:, None]), Xd.T @ (W * z))
            if np.max(np.abs(beta_new - beta)) < 1e-10:
                beta = beta_new
                break
            beta = beta_new
        ps = 1.0 / (1.0 + np.exp(-np.clip(Xd @ beta, -30, 30)))

        caliper = float(params.get("caliper", 0.1))
        replacement = bool(params.get("replacement", False))
        treated = np.where(t > 0.5)[0]
        control = np.where(t <= 0.5)[0]
        if treated.size == 0 or control.size == 0:
            raise ValueError("need at least one treated and one control unit")

        # Greedy one-to-one nearest-neighbour matching in treated row order,
        # the same order the T57 recheck used.  Without replacement a control
        # leaves the pool after its first match, so the number of matched
        # controls can never exceed the number of control units.
        available = np.ones(control.size, dtype=bool)
        pairs = []
        for i in treated:
            if replacement:
                distance = np.abs(ps[control] - ps[i])
                j = int(np.argmin(distance))
            else:
                if not available.any():
                    break
                distance = np.where(available, np.abs(ps[control] - ps[i]), np.inf)
                j = int(np.argmin(distance))
            if distance[j] <= caliper:
                pairs.append((int(i), int(control[j])))
                if not replacement:
                    available[j] = False
        if not pairs:
            raise ValueError("no treated unit matched within the caliper")

        matched_treated = np.asarray([pair[0] for pair in pairs], dtype=int)
        matched_control = np.asarray([pair[1] for pair in pairs], dtype=int)
        diffs = y[matched_treated] - y[matched_control]
        att = float(diffs.mean())
        se = float(diffs.std(ddof=1) / np.sqrt(diffs.size)) if diffs.size > 1 else 0.0
        tstat = att / se if se > 0 else 0.0
        from scipy import stats as st

        p = float(2.0 * st.t.sf(abs(tstat), max(diffs.size - 1, 1)))
        reuse = np.bincount(matched_control, minlength=control.size)
        reused_controls = int((reuse > 1).sum())
        n_matched_treatment = int(np.unique(matched_treated).size)
        n_matched_control = int(np.unique(matched_control).size)

        treated_mask = t > 0.5
        balance_before = {
            name: _standardized_mean_difference(values[treated_mask], values[~treated_mask])
            for name, values in zip(names, cov)
        }
        balance_after = {
            name: _standardized_mean_difference(values[matched_treated], values[matched_control])
            for name, values in zip(names, cov)
        }

        vals = {
            "att": [att],
            "stderr": [se],
            "t": [tstat],
            "p": [p],
            "n_treated": [float(treated.size)],
            "n_matched": [float(diffs.size)],
            "n_matched_treatment": [float(n_matched_treatment)],
            "n_matched_control": [float(n_matched_control)],
            "reused_controls": [float(reused_controls)],
        }
        out = table("stat", vals, list(vals))
        out.info = {
            "replacement": replacement,
            "caliper": caliper,
            "covariates": list(names),
            "n_control": int(control.size),
            "balance_before": balance_before,
            "balance_after": balance_after,
        }
        self._export_data = {
            **{key: value[0] for key, value in vals.items()},
            "replacement": replacement,
            "caliper": caliper,
            "covariates": list(names),
            "n_control": int(control.size),
            "balance_before": balance_before,
            "balance_after": balance_after,
        }
        ctx[params["output"]] = out

    def export(self, ctx):
        return getattr(self, "_export_data", {})

"""SARIMAX time-series forecast (sarimax_forecast, b93)."""
from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.base import Step
from ._b93_common import column, matrix, row_names, table


class SarimaxForecastStep(Step):
    parameters_file = "sarimax_forecast.SarimaxForecastStep.parameters.json"
    definition = {'id': 'sarimax_forecast', 'version': '1.0.0', 'title': 'SARIMAX time-series forecast', 'description': 'Fits a SARIMAX model to an ordered series and returns a multi-step forecast with confidence bounds.', 'category': 'Statistics', 'icon': 'timeline', 'protocol_version': 1, 'protocol_revision': '1.0', 'required_assets': [], 'kind': 'operator', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    def run(self, ctx, inputs):
        params = ctx.step_params
        time_column = params.get("time_column", "time")
        value_column = params.get("value_column", "value")
        p = int(params.get("order_p", 1))
        d = int(params.get("order_d", 0))
        q = int(params.get("order_q", 0))
        steps = int(params.get("steps", 3))
        alpha = float(params.get("alpha", 0.05))
        trend = str(params.get("trend", "c") or "c").strip().lower()
        if trend not in {"n", "c", "t", "ct"}:
            raise ValueError("sarimax_forecast: trend must be one of 'n', 'c', 't', 'ct'")
        t = column(inputs[0], time_column)
        y = column(inputs[0], value_column)
        if y.size < 8:
            raise ValueError("need at least 8 observations")
        order = np.argsort(t)
        t = t[order]
        y = y[order]
        from statsmodels.tsa.statespace.sarimax import SARIMAX

        # Classic SARIMAX semantics: the deterministic term is a user choice and
        # is forwarded unchanged. The previous code silently forced trend="n"
        # whenever d != 0, which is not what statsmodels.SARIMAX does.
        model = SARIMAX(
            y,
            order=(p, d, q),
            trend=trend,
            enforce_stationarity=True,
            enforce_invertibility=True,
        )
        fit = model.fit(disp=False, maxiter=200)
        fc = fit.get_forecast(steps=steps)
        mean = np.asarray(fc.predicted_mean, dtype=float)
        ci = np.asarray(fc.conf_int(alpha=alpha), dtype=float)
        names = [f"t{int(t[-1]) + i + 1}" for i in range(steps)]
        out = table("step", names, {
            "forecast": np.round(mean, 6),
            "lower": np.round(ci[:, 0], 6),
            "upper": np.round(ci[:, 1], 6),
        }, columns=["forecast", "lower", "upper"])
        out.info.update({
            "trend": trend,
            "order": [p, d, q],
            "alpha": alpha,
            "n_observations": int(y.size),
            "forecast_steps": int(steps),
            "implementation": "statsmodels.tsa.statespace.sarimax.SARIMAX",
        })
        ctx[params["output"]] = out

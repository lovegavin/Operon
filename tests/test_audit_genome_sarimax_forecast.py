import csv
import os
from pathlib import Path

import numpy as np
import pytest

from src.core import Form
from src.task.step.steps.sarimax_forecast import SarimaxForecastStep


WORKSPACE = Path(os.environ.get("OPERONSI_WORKSPACE", r"D:/OperonSI Studio/OperonSI/workspace"))
ANNUAL = WORKSPACE / "T41-climate-timeseries/input/derived/t41_annual_co2.csv"


class Ctx(dict):
    @property
    def step_params(self):
        return self


def _series():
    if not ANNUAL.exists():
        pytest.skip(f"T41 real data not found at {ANNUAL}")
    with ANNUAL.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    years = np.asarray([float(row["year"]) for row in rows], dtype=float)
    values = np.asarray([float(row["co2_ppm_mean"]) for row in rows], dtype=float)
    return years, values


def _form(years, values):
    data = np.column_stack([years, values])
    return Form(
        data=data,
        dims=["sample", "feature"],
        labels={
            "sample": {str(i): i for i in range(data.shape[0])},
            "feature": {"time": 0, "value": 1},
        },
    )


def _direct(years, values, trend, p=1, d=1, q=1, steps=12, alpha=0.05):
    from statsmodels.tsa.statespace.sarimax import SARIMAX

    order = np.argsort(years)
    result = SARIMAX(
        values[order],
        order=(p, d, q),
        trend=trend,
        enforce_stationarity=True,
        enforce_invertibility=True,
    ).fit(disp=False, maxiter=200)
    forecast = result.get_forecast(steps=steps)
    return (
        np.asarray(forecast.predicted_mean, dtype=float),
        np.asarray(forecast.conf_int(alpha=alpha), dtype=float),
    )


def _run(values, years, trend=None, **overrides):
    params = dict(
        output="fc",
        row_dim="sample",
        field_dim="feature",
        time_column="time",
        value_column="value",
        order_p=1,
        order_d=1,
        order_q=1,
        steps=12,
        alpha=0.05,
    )
    params.update(overrides)
    if trend is not None:
        params["trend"] = trend
    ctx = Ctx(**params)
    SarimaxForecastStep().run(ctx, [_form(years, values)])
    return ctx["fc"]


def test_default_trend_is_constant_and_matches_statsmodels():
    years, values = _series()
    out = _run(values, years)
    assert out.info["trend"] == "c"
    assert out.info["order"] == [1, 1, 1]
    mean, ci = _direct(years, values, "c")
    assert out.data.shape == (12, 3)
    np.testing.assert_allclose(out.data[:, 0], mean, rtol=0.0, atol=1e-6)
    np.testing.assert_allclose(out.data[:, 1], ci[:, 0], rtol=0.0, atol=1e-6)
    np.testing.assert_allclose(out.data[:, 2], ci[:, 1], rtol=0.0, atol=1e-6)
    assert out.labels["statistic"] == {"forecast": 0, "lower": 1, "upper": 2}


@pytest.mark.parametrize("trend", ["n", "c", "t", "ct"])
def test_each_trend_matches_statsmodels(trend):
    years, values = _series()
    out = _run(values, years, trend=trend)
    assert out.info["trend"] == trend
    mean, ci = _direct(years, values, trend)
    np.testing.assert_allclose(out.data[:, 0], mean, rtol=0.0, atol=1e-6)
    np.testing.assert_allclose(out.data[:, 1], ci[:, 0], rtol=0.0, atol=1e-6)
    np.testing.assert_allclose(out.data[:, 2], ci[:, 1], rtol=0.0, atol=1e-6)


def test_trend_changes_result_so_it_is_not_ignored():
    years, values = _series()
    constant = _run(values, years, trend="c").data[:, 0]
    none = _run(values, years, trend="n").data[:, 0]
    assert not np.allclose(constant, none, atol=1e-4)


def test_invalid_trend_is_rejected():
    years, values = _series()
    with pytest.raises(ValueError, match="trend"):
        _run(values, years, trend="linear")

## Purpose

Fits a SARIMAX model to an ordered series and returns a multi-step forecast with confidence bounds.

## Parameters

- `time_column` (default `time`)
- `value_column` (default `value`)
- `order_p` (default `1`)
- `order_d` (default `0`)
- `order_q` (default `0`)
- `steps` (default `3`)
- `alpha` (default `0.05`)
- `trend` (default `c`; one of `n`, `c`, `t`, `ct`)

## Inputs

A 2-D table of numeric values.

## Outputs

A table with one row per input row (or per forecast step) and one column per reported statistic.

## Limitations

- Rows are processed in the order supplied; no automatic sorting for anomaly operators.
- Floating-point outputs are rounded to nine decimals; cross-host byte equality is not guaranteed for all libm versions.

## Trend semantics

`trend` is passed unchanged to `statsmodels.tsa.statespace.sarimax.SARIMAX`;
the operator no longer infers a deterministic term from the differencing
order.  The value actually used is recorded in the output form metadata under
`trend`, together with `order`, `alpha`, `n_observations`, `forecast_steps`
and `implementation`.  For a fixed input series, `order`, `steps`, `alpha`
and `trend`, the forecast and confidence bounds agree with a direct
statsmodels call to within 1e-6.

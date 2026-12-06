# Uplift Qini curve

## Purpose

Sort samples by estimated uplift and report the cumulative Qini gain curve. Samples are ordered by
descending estimated uplift with a stable sort, so tied uplift values keep their input row order (the
number of tied samples is exposed as `n_ties` in the step export).

## Outputs

Three columns per reported point: `fraction` is the cumulative share of samples targeted (the last
point is exactly 1.0), `uplift_sum` is the observed mean treatment-control difference inside that
prefix, and `qini` is the cumulative gain: prefix size times prefix mean uplift divided by the total
sample count. The points are evaluated at `ceil(j * n / n_bins)` cumulative sample counts, so
`n_bins` points are returned.

## Parameters

See `uplift_qini_curve.UpliftQiniCurveStep.parameters.json`; `row_dim` and `field_dim` name the input axes.

## Limitations

Deterministic closed-form implementation on the stated inputs; no model training or parameter estimation beyond least squares / linear programming.

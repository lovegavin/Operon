# Propensity-score ATT matching

Logistic propensity scores with one-to-one nearest-neighbour ATT matching. Matching is without
replacement by default.

## Purpose

Implements `propensity_score_matching` as a self-contained causal-inference operator. The operator
reads one table Form, validates the required columns, computes the estimate and
returns a one-row numeric Form.

## Matching rule

Treated units are visited in input row order. Each one is matched to the nearest control in
propensity-score distance that is within `caliper` and, when `replacement` is false, has not been
used yet. A matched control leaves the pool, so `n_matched_control <= number of control units` and
`reused_controls` is always 0. With `replacement=true` the previous with-replacement behaviour is
kept and `reused_controls` counts the control units matched more than once.

## Parameters

- `treatment_column`, `outcome_column`, `covariate_columns`: input table columns (`covariate_columns`
  is a comma-separated list).
- `caliper`: maximum absolute propensity-score distance for a match.
- `replacement`: whether controls may be reused (default `false`).
- `output` is injected by the engine.

## Outputs

The summary rows are `att,stderr,t,p,n_treated,n_matched,n_matched_treatment,n_matched_control,
reused_controls`. The matched-sample balance table is exposed as the standardized mean differences
`balance_before` and `balance_after` (one value per covariate) in the Form info and the step
export.

## Limitations

This is a compact estimator intended for screening and teaching workflows, not
a replacement for a full causal-inference package. It assumes no unmeasured
confounding, correct functional form and, for RD, no manipulation of the
running variable.

# Causal forest average treatment effect

## Purpose

Estimates the average treatment effect with a CausalForestDML and reports a 95% interval.

## Inputs

One 2D form with named columns. `y_column` and `t_column` are removed by name, and any remaining column
that is elementwise identical to either of them is removed as a leaked duplicate; every other column is a
covariate. This matters when a table carries both `re78` and an `outcome` alias: keeping the alias makes
the nuisance regression fit the outcome exactly (R2 = 1, residual sd around 1e-12) and collapses the forest
to a zero effect. Treatment is interpreted as binary (0/1).

## Parameters

- `y_column`, `t_column`: outcome and treatment column names.
- `n_estimators`, `min_samples_leaf`: causal-forest size and leaf constraint.
- `max_depth`: causal-forest tree depth (passed through to `CausalForestDML`).
- `seed`: random state for the forest and the nuisance models.

## Outputs

Columns `ate,stderr,ci_low,ci_high,n_samples,n_trees`, one row per sample (ATE returns a single summary row).

## Limitations

Requires `econml>=0.15` (tested with 0.17.0), `scikit-learn>=1.4` and `numpy>=1.24`. The forest is fit on the provided
sample only; overlap and unconfoundedness are assumed and not tested. Binary treatment only.

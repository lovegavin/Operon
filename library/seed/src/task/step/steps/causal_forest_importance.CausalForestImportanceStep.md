# Causal forest feature importance

## Purpose

Fits a CausalForestDML on a table with an outcome, a binary treatment and covariates, then reports how much
each covariate contributes to treatment-effect heterogeneity.

## Inputs

One 2D form with named columns. `y_column` and `t_column` are removed by name, and any remaining column
that is elementwise identical to either of them is removed as a leaked duplicate; every other column is a
covariate (the same rule the ATE/CATE operators use).

## Parameters

- `y_column`, `t_column`: outcome and treatment column names.
- `n_estimators`, `min_samples_leaf`: forest size and leaf constraint.
- `max_depth`: causal-forest tree depth (passed through to `CausalForestDML`).
- `seed`: random state.

## Outputs

Two columns per covariate: `importance` (econml forest importance) and `share` (importance divided by its sum).

## Limitations

Requires `econml>=0.15` (tested with 0.17.0), `scikit-learn>=1.4`, `numpy>=1.24`. Importances describe heterogeneity, not
causal identification; unconfoundedness and overlap are assumed. Binary treatment only.

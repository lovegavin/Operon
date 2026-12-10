<!-- operon:generated -->
# Harvey-Collier linearity test

## Purpose

> Harvey-Collier linearity test for an OLS regression.
>
> Fixed 2026-12-01: statsmodels' ``linear_harvey_collier`` slices the recursive
> residual array with a hard-coded ``[3:]``.  The recursive residuals start after
> ``skip`` observations, where ``skip`` equals the number of estimated parameters,
> so the hard-coded slice leaves NaN values in the test sample as soon as the model
> has four or more parameters (e.g. three or more predictors plus the intercept).
> statsmodels then returns NaN for the statistic and the p-value, and the operator's
> ``int(test.df)`` raised ``ValueError: cannot convert float NaN to integer``.
>
> The operator now uses exactly the out-of-sample recursive residuals (positions
> ``skip`` .. ``nobs - 1``).  Position ``skip - 1`` is the in-sample residual of the
> initial fit, which is structurally zero because the initial OLS is exactly
> identified, and the hard-coded ``[3:]`` slice keeps it for models with more than
> three parameters.  The operator therefore matches a from-scratch expanding-window
> recursion instead of reproducing that quirk.

## Inputs and outputs

Kind: `operator`. Operator ID: `harvey_collier`.
Input count: `1`.
Read the structured `contracts` section before connecting nodes. It includes
the accepted data types, dimension constraints and output propagation rule.

## Parameter guidance

The adjacent parameter JSON owns defaults, valid choices, ranges and required
fields. Request the generated `parameters` section and `parameters_schema` for
the exact interface; do not infer parameter names from prose.
Saved routes keep their own parameter values independently of current defaults.

## Interpretation

Check output metadata and labels before downstream analysis. The declared output
contract describes the representation; it does not establish biological validity
or statistical assumptions for a particular dataset.

## Runtime environment

Runs in the shared Operon interpreter.

## Limitations

Declared memory modes: full. Operon retains the existing planner, disk-backed
inputs and emergency spill behavior; full-mode operators still require their
declared working set. This generated reference has not been independently
scientifically reviewed.

## Examples

Use the registry to discover compatible Readers and validate a complete workflow
before execution. This generated page does not claim an executable scientific
example. Add a tested example and replace this generated page with authored
guidance when extending this operator.

## Source

Implementation: `src/task/step/steps/harvey_collier.py` (`HarveyCollierStep`).

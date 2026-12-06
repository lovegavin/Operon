---
id: cox_regression
kind: operator
title: Cox
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.cox_regression:CoxRegressionStep
category: 统计分析
env: core
verified_verdict: full
sop_version: 1
verified_jobs:
  - exec-3ab43c63220948f3949245351d9441de
verified_tasks:
  - T05-GEO-differential-expression
updated: 2026-11-29
---

# cox_regression - Cox proportional hazards regression

## 0. Contract

`cox_regression` fits a Cox proportional hazards model to one 2-D numeric clinical table. It needs
`time_label`, `event_label` and a non-empty `covariates` list, and returns a 2-D Form indexed by
`covariate` with seven statistic columns `coef`, `HR`, `se`, `z`, `P`, `CI_low`, `CI_high`. The operator
fits and tabulates; it does not test the proportional-hazards assumption, does not select variables,
and does not report a likelihood-ratio or score test.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `cox_regression` |
| kind | `operator` |
| title | `Cox` |
| version | `1.0.0` (library implementation version `1.0.4`) |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.cox_regression:CoxRegressionStep` |
| canonical source | `library/seed/src/task/step/steps/cox_regression.py` |
| provider | `operon-expression` |
| category | `统计分析` |
| environment | `core` |
| statistical backend | `lifelines` `>=0.30,<0.31` (`CoxPHFitter`) |

## 2. Ports, forms and metadata

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D: axis 0 = samples, axis 1 = clinical variables | none required; `time_label`, `event_label`, every entry of `covariates` must exist in axis 1 | `form` (numeric `true`) | yes, arity exactly 1 | `Step 'cox_regression' expects 1 inputs, got N` (`src/task/runner.py:215-225`) |
| out | 2-D `["covariate", "statistic"]` | `covariate`: `{"AGE": 0, "GRADE": 1, ...}`; `statistic`: `{"coef": 0, "HR": 1, "se": 2, "z": 3, "P": 4, "CI_low": 5, "CI_high": 6}` | `form`, numeric, `float32`, `info.missing_code = NaN` | produced automatically | missing registration: `declared output 'output' did not register it` |

The seven statistic labels are exactly those strings
(`library/seed/src/task/step/steps/cox_regression.py:48-56`). A downstream forest plot consumes them
by name: `forest_plot` is configured with `hr_label: "HR"`, `low_label: "CI_low"`,
`high_label: "CI_high"`, `p_label: "P"`, `stat_dim: "statistic"` in the reference graph
(`verification/five-layer-8.0.1/L5_survival_validate.json`).

Categorical covariates expand: `pd.get_dummies(..., drop_first=True)` produces one row per non-reference
level, named `"<column>_<level>"` (`library/seed/src/task/step/steps/cox_regression.py:246`). With
`categorical: ["AJCC_Stage_nature2012"]` and four stages, the output has three rows for that variable
and the reference stage has no row - its hazard ratio is 1.0 by construction, not reported.

Metadata:

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `encoders` | the reader that built the table | no | inverse map used to decode a column into text before dummy expansion; numeric columns without an encoder are used as floats (`library/seed/src/task/step/steps/cox_regression.py:159-171`) |
| `missing_code` | reader | no | not consulted; `np.isfinite` filtering is used instead |

Output info: `representation = "cox_regression"`, `missing_code = NaN` (`:319-328`). Step metadata:
`n_samples`, `n_events`, `n_covariates`, `concordance_index` (`:346-351`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `time_label` | string | - | label on the clinical axis | yes | follow-up duration; must be `> 0` after filtering | `cox_regression: 'time_label' is required` |
| `event_label` | string | - | same axis | yes | event indicator, `1` = event, `0` = censored | `cox_regression: 'event_label' is required` |
| `covariates` | array of string | - | at least one existing label | yes | fixed-effect terms of the linear predictor | `cox_regression: 'covariates' must be a non-empty list` / `cox_regression: 'AGE' not in dim 'feature'. Available: [...]` |
| `categorical` | array of string | `[]` | subset of `covariates` | no | treats the column as text and expands it to `drop_first` dummies | none directly; a missing label surfaces from the covariate loop |
| `weights_label` | string | none | label on the clinical axis | no | case weights passed to `weights_col` | label resolution error if absent from the axis |
| `output` | string | node id | any unique graph name | no | registration name for the Form | `输出名称 'X' 重复或为空，请为它设置独立名称。` (`operon/planning/graph_compiler.py:147-148`) |

There is no `filename`, no stratification parameter, no tie-handling parameter, no `alpha`, and no
penalty parameter in the schema (`additionalProperties: true`). Ties are handled by lifelines with its
default Efron approximation and cannot be changed from the graph.

### covariates

Order is preserved: row `i` of the output is `covariates[i]`, or the `i`-th expanded dummy level.
Numeric columns must be numeric in the table - a string column requires listing it in `categorical`.

### categorical

The column is decoded to text first, then one-hot encoded with the first sorted level as reference
(`drop_first=True`). Consequence: the reported coefficient compares a level with the reference level,
so the set of rows depends on the levels present in this run.

### weights_label

Passed through as `weights_col` (`library/seed/src/task/step/steps/cox_regression.py:278-282`). Weights
are used as frequency/importance weights by lifelines; they are not a survey design.

## 4. Code logic

1. `run()` imports `CoxPHFitter` and `ConvergenceError` inside `try` blocks so a missing package is a
   step error (`library/seed/src/task/step/steps/cox_regression.py:94-111`).
2. Parameters are read with defaults (`categorical: []`, `weights_label: None`, output name)
   (`:113-118`).
3. Guards run in order: `time_label`, `event_label`, non-empty `covariates`, 2-D input, then label
   resolution (`:121-152`).
4. Each requested column is materialised with `np.take` and decoded through `encoders` when present
   (`:152-171`).
5. Rows are filtered: non-finite time/event dropped, `t <= 0` dropped, a row is dropped when any
   covariate is non-finite, weights are attached when requested (`:188-223`).
6. Two survival guards: something must remain (`:227`) and at least five rows must remain (`:232`).
7. The design matrix is built per column: categorical to dummies, numeric to float (`:238-257`).
8. Constant columns (std `< 1e-12`) abort before fitting (`:264-271`).
9. `CoxPHFitter().fit(df, duration_col="T", event_col="E", weights_col=..., robust=False)`;
   any exception is wrapped into a step error (`:274-287`).
10. The summary rows are extracted and `HR = exp(coef)`, `CI_low = exp(coef lower 95%)`,
    `CI_high = exp(coef upper 95%)` (`:289-306`).
11. The Form is built with both axes labelled and the export record is assembled from
    `concordance_index_`, `log_likelihood_` and `AIC_partial_` (`:319-344`).

## 5. Mathematics

### 5.1 Model

For subject `i` with covariates `x_i` and regression coefficients `beta`:

```
h_i(t) = h_0(t) * exp(beta' x_i)                HR_ij(t) = h_i(t)/h_j(t) = exp(beta' (x_i - x_j))
```

The baseline hazard `h_0(t)` is left unspecified; only `beta` is estimated, which is why the model is
semi-parametric.

### 5.2 Partial likelihood and estimation

Order the event times and let `R(t_i)` be the risk set at `t_i` (subjects with time `>= t_i`). Cox's
partial log-likelihood is

```
l(beta) = sum_{i: event} [ beta' x_i - log( sum_{j in R(t_i)} exp(beta' x_j) ) ]
```

The score and Hessian are

```
U(beta)  = sum_{i: event} [ x_i - S_1(t_i)/S_0(t_i) ],     S_m(t) = sum_{j in R(t)} x_j^{⊗m} exp(beta' x_j)
I(beta)  = sum_{i: event} [ S_2/S_0 - (S_1/S_0)(S_1/S_0)' ]
```

`lifelines` maximises `l` by Newton-Raphson

```
beta_{k+1} = beta_k + I(beta_k)^{-1} U(beta_k)
```

with step halving when the likelihood worsens; the covariance of `beta_hat` is `I(beta_hat)^{-1}`, and
`se` in the output is `sqrt(diag(I^{-1}))`. Ties are handled by the Efron approximation (the default),
which modifies the denominator for tied event times; the operator does not expose the choice.

### 5.3 Reported quantities

```
coef     = beta_hat_j                                   log hazard ratio per unit of x_j
HR       = exp(coef)                                    hazard ratio
se       = sqrt((I^{-1})_jj)                            standard error of coef
z        = coef / se                                    Wald statistic
P        = 2 * (1 - Phi(|z|))                           two-sided Wald p-value
CI_low   = exp(coef - 1.96 * se)                        exp(coef lower 95%)
CI_high  = exp(coef + 1.96 * se)                        exp(coef upper 95%)
```

Note the asymmetry: the confidence interval is built on the log scale and exponentiated, so
`CI_low * CI_high != HR^2` in general. `P` is the Wald test of `H0: beta_j = 0` conditional on the other
covariates; it is not a likelihood-ratio test and not a score test.

### 5.4 Assumptions

| assumption | consequence of violation |
| --- | --- |
| proportional hazards: `h_i(t)/h_j(t)` constant in `t` | coefficients are a weighted average of time-varying effects; the HR can be uninterpretable and the Wald p-value invalid |
| log-linearity of each continuous covariate | a misspecified functional form biases the coefficient of that covariate and of correlated ones |
| independent censoring (non-informative) | biased estimates |
| no influential outliers in covariate space | single subjects can dominate `beta_hat`, especially with few events |
| events per variable adequate (rule of thumb ~10) | overfitting, unstable `se`, optimistic `HR` |

The proportional-hazards check is the big one and this operator **does not provide it**: there is no
`check_assumptions()` call, no Schoenfeld-residual test, no time-varying coefficient, no
`proportional_hazard_test` row in the output (`library/seed/src/task/step/steps/cox_regression.py:274-287`
is a plain `fit`). If PH is in doubt, inspect scaled Schoenfeld residuals in a downstream custom step or
compare early/late follow-up fits; a crossing of Kaplan-Meier curves is a warning sign.

### 5.5 Interpretation limits

* `HR` is a ratio of hazards, not of survival probabilities and not a risk ratio.
* `HR = 1.9199` means the hazard is 1.92 times higher per unit of the covariate, holding the other
  covariates fixed - not that survival is halved.
* Coefficients are **conditional** (adjusted) effects. A covariate can be significant in a
  multivariable model and not in a univariable one, or vice versa, because of correlation and because
  the adjustment set changes. A p-value in this table is not evidence about a marginal association.
* The reference run (`T05-GEO-differential-expression`, step `surv.s4`) reports a proliferation score
  `HR 1.9199` (CI `1.2461-2.9580`, `P 0.00310`), `grade` `HR 1.1780` (`P 0.5906`) and `size`
  `HR 1.0980` (`P 0.5234`). Only the proliferation score is distinguishable from no effect there; the
  two non-significant rows are "not detected at this sample size", not "no effect".
* The Wald interval assumes `beta_hat` is approximately normal; with few events or a large `|coef|`
  this is optimistic.
* Concordance index (`cph.concordance_index_`) measures discrimination of the fitted score, not
  calibration, and is not corrected for optimism.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| `lifelines` importable | raises the install hint |
| input 2-D numeric Form | 1-D raises |
| `time_label`/`event_label` present | required-name errors |
| `covariates` non-empty list | raises |
| every label exists in axis 1 | label error listing available names |
| at least 5 usable rows | raises |
| `time > 0` | SILENT: rows with `t <= 0` are dropped |
| finite covariates | SILENT: rows with any non-finite covariate are dropped |
| non-constant covariates | raises |
| event codes exactly `0`/`1` | SILENT: other codes are neither event nor censor for lifelines |
| proportional hazards | SILENT: not tested, not reported |
| categorical levels | SILENT: reference level is the first sorted level and has no row |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `cox_regression: lifelines is required. Install with: pip install lifelines` | package missing | install `lifelines>=0.30,<0.31` |
| `cox_regression: 'time_label' is required` | name missing | supply it |
| `cox_regression: 'covariates' must be a non-empty list` | empty list | list at least one term |
| `cox_regression: input must be 2D, got ndim=1` | vector wired in | wire the clinical table |
| `cox_regression: 'AGE' not in dim 'feature'. Available: ['OS_TIME', ...]` | typo | copy an available name |
| `cox_regression: no usable rows after dropping missing values` | all rows filtered | clean the table |
| `cox_regression: only 3 usable rows; need at least 5` | tiny table | supply more samples |
| `cox_regression: covariate(s) are constant: ['SEX']` | zero-variance column | drop it or code it as categorical with >1 level |
| `cox_regression: fit failed: <lifelines message>` | convergence failure, complete separation, singular Hessian | reduce covariates, check collinearity |
| `输出名称 'cox_result' 重复或为空，请为它设置独立名称。` | duplicate output name | rename one node |

## 7. Complexity and resources

Let `n` be the retained samples, `k` the number of design columns after dummy expansion, and `T` the
Newton-Raphson iteration count (typically `< 20`).

| phase | cost |
| --- | --- |
| filtering, decoding, design matrix | `O(n k)` time and memory |
| one Newton-Raphson step | `O(n k)` for score/Hessian accumulation plus `O(k^3)` solve |
| fitting | `O(T (n k + k^3))` |
| summary extraction | `O(k)` |

Memory is dominated by the `n x k` design matrix plus lifelines' internal risk-set structures; the fit
is single-threaded. Contract: `memory_modes: ["full"]`, `supports_cuda: false`, one input port against
the graph cap of 20. With `n` in the tens of thousands and `k` under fifty the cost is negligible
compared with the upstream differential-expression steps.

## 8. Environment and dependencies

| item | value |
| --- | --- |
| environment | `core` |
| declared dependencies | `lifelines<0.31,>=0.30` |
| import guard | both imports inside `run()`, so a missing package is a step error |
| other imports | NumPy, pandas |
| preparation | none |

The pin matters twice: `CoxPHFitter` moved `concordance_index_`/`AIC_partial_` and the summary column
names across releases, and `summary` here is read by the literal names `coef`, `se(coef)`, `z`, `p`,
`coef lower 95%`, `coef upper 95%` (`library/seed/src/task/step/steps/cox_regression.py:289-306`).

## 9. Recommended usage

The reference validated graph fits the clinical table once and feeds the resulting Form to
`forest_plot` (`verification/five-layer-8.0.1/L5_survival_validate.json`):

```json
{
  "schema_version": 2,
  "name": "cox-demo",
  "base_dir": ".",
  "nodes": [
    {"id": "clinical", "kind": "source", "operator": null, "title": "clinical",
     "position": {"x": 70.0, "y": 100.0}, "params": {}, "context_params": {},
     "source": {"reader": "TsvReader", "path": "input/clinical.tsv",
                "dims": ["sample", "feature"], "labels": {"feature": "builtin"},
                "args": {"header": true, "reader": "csv", "sep": "\t"}},
     "input_count": 1, "route": null},
    {"id": "cox_1", "kind": "operator", "operator": "cox_regression", "title": "Cox",
     "position": {"x": 360.0, "y": 100.0}, "params": {
        "time_label": "OS_Time_nature2012",
        "event_label": "OS_event_nature2012",
        "covariates": ["Age_at_Initial_Pathologic_Diagnosis_nature2012", "AJCC_Stage_nature2012"],
        "categorical": ["AJCC_Stage_nature2012"],
        "output": "cox_result"},
     "context_params": {}, "source": null, "input_count": 1, "route": null},
    {"id": "forest_2", "kind": "operator", "operator": "forest_plot", "title": "forest",
     "position": {"x": 650.0, "y": 100.0}, "params": {
        "dim": "covariate", "stat_dim": "statistic",
        "hr_label": "HR", "low_label": "CI_low", "high_label": "CI_high", "p_label": "P",
        "log_scale": true, "filename": "forest.png", "sort_by": "p"},
     "context_params": {}, "source": null, "input_count": 1, "route": null}
  ],
  "edges": [
    {"id": "clinical-cox_1-0", "source": "clinical", "target": "cox_1",
     "sourceHandle": "out", "targetHandle": "in-0", "adaptation": null},
    {"id": "cox_1-forest_2-0", "source": "cox_1", "target": "forest_2",
     "sourceHandle": "out", "targetHandle": "in-0", "adaptation": null}
  ],
  "memory": {"enabled": false}, "params": {}, "runtime": {}
}
```

Proving job: `exec-3ab43c63220948f3949245351d9441de`, task `T05-GEO-differential-expression`, step
`surv.s4` (status `ok`).

| do | don't |
| --- | --- |
| declare every text column in `categorical` | pass a text column as a numeric covariate |
| report `HR` with its CI and `P` | report `coef` as an "effect size" without saying it is log-HR |
| check PH before trusting a single HR | quote a p-value from a curve-crossing fit |
| keep events per variable around ten or more | fit ten covariates on forty events |
| use `forest_plot` with the real label names | rename labels in a downstream script |

## 10. Pitfalls

1. **A level is missing from the table.** Symptom: `G1` has three rows while the variable has four
   levels. Root cause: `drop_first=True` drops the reference level
   (`library/seed/src/task/step/steps/cox_regression.py:246`). Fix: add the reference row yourself if a
   complete table is needed.
2. **`covariate(s) are constant`.** Symptom: guard abort. Root cause: zero variance after filtering
   (or a one-level categorical). Fix: drop or recode.
3. **Fit failed with a singular matrix.** Symptom: `cox_regression: fit failed: ...`. Root cause:
   collinearity between covariates (e.g. a stage score and the stage dummies). Fix: remove one of the
   pair.
4. **Large HR with a huge CI.** Symptom: `HR 12.0 (0.4-370)`. Root cause: few events in a level; the
   Wald scale is unstable. Fix: collapse levels or use a penalised model (not available here).
5. **PH violated but nothing warns.** Symptom: a clean-looking table for data with crossing curves.
   Root cause: no assumption check in the operator. Fix: external check.
6. **`t <= 0` rows silently vanish.** Symptom: `n_samples` smaller than the table. Root cause:
   `if t <= 0: continue` (`:197-198`). Fix: recode times to a positive origin.
7. **Event code `2` contributes nothing.** Symptom: `n_events` lower than expected. Root cause: only
   `1` is an event. Fix: recode before the fit.

## 11. Pre-submit checklist

- [ ] clinical table with samples on axis 0 and one row per subject.
- [ ] `time_label`/`event_label` exist; times strictly positive; events coded `0`/`1`.
- [ ] every text column is listed in `categorical`.
- [ ] no two covariates are near-collinear; no constant column.
- [ ] enough events for the number of covariates.
- [ ] you have a plan for the proportional-hazards check.
- [ ] downstream consumer uses `coef`/`HR`/`se`/`z`/`P`/`CI_low`/`CI_high`.
- [ ] `output` unique in the graph.

## 12. Evidence

| evidence | value |
| --- | --- |
| descriptor | `docs/ops-sop/_generated/descriptors/cox_regression.json` |
| canonical source | `library/seed/src/task/step/steps/cox_regression.py` |
| statistic labels | `library/seed/src/task/step/steps/cox_regression.py:48-56` |
| summary column names | `library/seed/src/task/step/steps/cox_regression.py:289-306` |
| verifying job | `exec-3ab43c63220948f3949245351d9441de`, step `surv.s4`, status `ok` |
| verifying task | `T05-GEO-differential-expression` |
| observed result | proliferation score `HR 1.9199` (CI `1.2461-2.9580`, `P 0.00310`), grade `HR 1.1780` (`P 0.5906`), size `HR 1.0980` (`P 0.5234`) |
| validated reference graph | `verification/five-layer-8.0.1/L5_survival_validate.json` (`cox_regression_3` to `forest_plot_4`) |

Not verifiable from this checkout: the fitted `n`, `n_events` and concordance index of the proving run
(no run directory is present), the concrete lifelines build string, and any proportional-hazards
diagnostic - the operator performs none, so none can be cited.

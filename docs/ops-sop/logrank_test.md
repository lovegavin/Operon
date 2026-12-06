---
id: logrank_test
kind: operator
title: Log-rank
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.logrank_test:LogrankTestStep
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

# logrank_test - log-rank comparison of survival curves

## 0. Contract

`logrank_test` consumes exactly one 2-D numeric clinical table (rows = samples, columns = clinical
variables) together with `time_label`, `event_label` and `group_label`, and returns a 2-D Form whose
rows are comparisons (`overall` plus optional pairwise rows) and whose three statistic columns are
`chi2`, `df` and `P`. The overall test is always computed; `pairwise: true` **adds** per-pair tests, it
does not replace the overall one, and pairwise rows only appear when there are at least three groups.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `logrank_test` |
| kind | `operator` |
| title | `Log-rank` |
| version | `1.0.0` (library implementation version `1.0.4`) |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.logrank_test:LogrankTestStep` |
| canonical source | `library/seed/src/task/step/steps/logrank_test.py` |
| generated mirror | `docs/ops-sop/_generated/sources/logrank_test.py` (truncation stub - always cite the canonical file) |
| provider | `operon-expression` |
| category | `统计分析` |
| environment | `core` |
| statistical backend | `lifelines` `>=0.30,<0.31` |

The test itself is delegated: `multivariate_logrank_test` for the overall test and `logrank_test` for
each pair (`library/seed/src/task/step/steps/logrank_test.py:78-84`). The operator owns grouping,
label decoding and the output Form; it does not own the statistic.

## 2. Ports, forms and metadata

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D: axis 0 = samples, axis 1 = clinical variables. Contract `dims: []`, so axis names come from the incoming Form. | none required; `time_label`, `event_label`, `group_label` must exist in the label set of axis 1 | `form` (numeric `true`) | yes, arity exactly 1 | `Step 'logrank_test' expects 1 inputs, got N` (`src/task/runner.py:215-225`) |
| out | 2-D `["comparison", "statistic"]` | `comparison`: `{"overall": 0, "A vs B": 1, ...}`; `statistic`: `{"chi2": 0, "df": 1, "P": 2}` | `form`, numeric, `float32`, `info.missing_code = NaN` | produced automatically | declared output missing: `declared output 'output' did not register it` (runner contract check) |

The statistic labels are **`chi2`, `df`, `P`** - not `statistic` and `p`
(`library/seed/src/task/step/steps/logrank_test.py:40`). A downstream node that asks for `p` or
`statistic` will fail label resolution; ask for `P` and `chi2`.

Output shape for `G` groups with `pairwise: true`: `1 + G(G-1)/2` rows. With `G = 2` the shape is
`1 x 3` regardless of `pairwise`, because pairwise rows require `G >= 3`
(`library/seed/src/task/step/steps/logrank_test.py:226`).

Metadata read from the incoming Form:

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `encoders` | the reader that built the table | no | `{dim: {label: {code: text}}}` inverse map used to decode group codes into labels (`library/seed/src/task/step/steps/logrank_test.py:146-149`). Without an encoder the decoded label of a numeric column is its text form (`"1"`, `"0"`). |
| `missing_code` | reader | no | not consulted; rows are filtered with `np.isfinite` |

Metadata written by this operator on the output Form: `representation = "logrank_test"` and
`missing_code = NaN` (`library/seed/src/task/step/steps/logrank_test.py:257`). Step-level metadata
carries `n_total`, `n_events`, `n_groups` and `overall_p` (`:287-292`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `time_label` | string | - | label of the clinical axis | yes | follow-up time column; units are those of the column | `logrank_test: 'time_label' is required` / `logrank_test: time_label='X' not in dim 'feature'. Available: [...]` |
| `event_label` | string | - | same axis | yes | event indicator: `1` = event, `0` = censored | `logrank_test: 'event_label' is required` / label-not-found error |
| `group_label` | string | - | same axis | yes | column defining the compared groups | `logrank_test: 'group_label' is required` / label-not-found error |
| `group_map` | object (or array) | none | `decoded label -> group name` | no | pools or renames groups before the test | `logrank_test: 'group_map' must be a dict, got <typename>` |
| `groups` | array of string | all present groups, sorted | subset of post-`group_map` names | no | restricts and orders the compared groups | `logrank_test: 'groups' must be a non-empty list` / `logrank_test: groups not found: [...]` |
| `pairwise` | boolean | `false` | `true`/`false` | no | adds one row per unordered pair when `G >= 3`; overall row is still emitted | none - silently ignored when `G < 3` |
| `output` | string | node id | any unique name in the graph | no | name under which the Form is registered; consumed by the graph compiler, not by the schema | `输出名称 'X' 重复或为空，请为它设置独立名称。` (`operon/planning/graph_compiler.py:147-148`) |

`output` is not declared in the parameters schema (`additionalProperties: true` keeps it legal); the
graph compiler pops `output_parameter` before schema validation and then registers the Form under it
(`operon/planning/graph_compiler.py:135-143`). There is **no** `filename` parameter: this operator
writes no files.

### time_label / event_label

Same semantics as in `kaplan_meier`: times are in the units of the column, and only the literal codes
`1` and `0` participate (a row with event code `2` is treated as neither event nor censor).

### group_label

Decoded through `encoders` first, then passed through `group_map`. With a raw numeric column and no
encoder the decoded names are `"1"`, `"0"`, so `group_map` keys and `groups` entries must be strings.

### pairwise

Two behaviours are worth stating explicitly because they surprise users:

* the overall row is unconditional - `pairwise: true` never removes it;
* with two groups nothing is added, silently, because the guard is
  `if pairwise and len(group_order) >= 3` (`library/seed/src/task/step/steps/logrank_test.py:226`).

### groups

Fixes membership and order. Unknown names abort. Absent, the order is `sorted(by_group.keys())`.

## 4. Code logic

1. `run()` imports the two lifelines entry points inside a `try`, so a missing package produces a
   step error instead of an import crash (`library/seed/src/task/step/steps/logrank_test.py:78-89`).
2. Parameters are read with defaults for `group_map`, `groups`, `pairwise` and the output name
   (`:92-98`).
3. The three required labels are checked in a loop (`:100-106`), the Form must be 2-D (`:107-110`),
   and `group_map` must be a dict (`:112-120`).
4. Labels are resolved against the clinical axis, then columns are taken with `np.take`
   (`:122-140`).
5. Rows are filtered: finite time and event, `time >= 0`, decodable group; `group_map` is applied
   (`:151-164`). An empty result aborts (`:166-170`).
6. `groups` is validated (`:172-185`) and at least two strata are required
   (`:187-191`).
7. All rows are flattened into parallel `times`, `events`, `groups` arrays plus a per-group
   `{n, n_events}` summary (`:193-206`).
8. The overall test runs on the full arrays (`:213-215`); `df` is taken as `G - 1`, not from the test
   object (`:218`), and the `overall` row is appended (`:220-222`).
9. If `pairwise` and `G >= 3`, every unordered pair is tested separately (`:226-237`), the row label is
   `"<g1> vs <g2>"`, `df` is hard-coded to `1` (`:241`), and each record keeps `n_a`/`n_b` (`:242-249`).
10. Rows are stacked into a `float32` matrix, the two axes are labelled, and the Form is built
    (`:252-264`).

## 5. Mathematics

### 5.1 Observed and expected events

Order the pooled event times `t_1 < ... < t_m`. At `t_i` let `n_i` be the number at risk in the pooled
sample, `n_{ig}` the number at risk in group `g`, `d_i` the events at `t_i` and `d_{ig}` the events in
group `g`. With `G` groups:

```
O_g = sum_i d_ig                      observed events in group g
E_g = sum_i d_i * n_ig / n_i          expected events under H0 (identical hazard)
```

Under the null hypothesis the group label of each of the `d_i` events is a draw without replacement
from the `n_i` at risk, i.e. multivariate hypergeometric with

```
E[d_ig] = d_i * n_ig / n_i
Var[d_ig] = d_i * (n_i - d_i) / (n_i - 1) * p_ig * (1 - p_ig),      p_ig = n_ig / n_i
Cov[d_ig, d_ih] = - d_i * (n_i - d_i) / (n_i - 1) * p_ig * p_ih
```

Summing over event times gives `V`, the `G x G` covariance matrix of `O - E`.

### 5.2 Test statistic

```
chi2 = (O - E)' V^- (O - E)          df = G - 1
```

where `V^-` is a generalised inverse because `V` is singular (the group deviations sum to zero). This
is exactly what `multivariate_logrank_test` computes, and the operator reports `df = len(group_order) - 1`
(`library/seed/src/task/step/steps/logrank_test.py:218`) so the printed degrees of freedom match the
rank of `V` by construction.

For two groups this collapses to the familiar scalar form

```
chi2 = (O_1 - E_1)^2 / V_11,    V_11 = sum_i d_i (n_i - d_i) n_i1 n_i2 / (n_i^2 (n_i - 1)),   df = 1
```

The verifying run is this two-group case: **chi-square 7.9817, df 1, P 0.004725** - consistent with a
`chi2` with one degree of freedom (`P = 1 - F_chi2(7.9817; 1) = 0.0047`), which is a useful sanity
check when reading the output.

### 5.3 Pairwise comparisons

Each pair is a separate two-sample log-rank test on the same pooled data, `df = 1` per row. There is
**no multiplicity control**: the operator performs no Bonferroni, Holm or FDR adjustment and reports no
adjusted column. With `G = 4` that is six unadjusted p-values; at `alpha = 0.05` the family-wise error
rate is roughly `1 - 0.95^6 = 26%`. Either pre-specify a single comparison, or adjust downstream, or
read the overall test as the primary result and the pairwise rows as descriptive.

### 5.4 Assumptions

| assumption | consequence of violation |
| --- | --- |
| proportional hazards between groups (the test is most powerful then) | the test is still valid but loses power; crossing curves can hide a real difference |
| independent censoring, censoring non-informative | biased comparison |
| event codes exactly `1`/`0` | other codes are dropped from both numerator and denominator, silently changing both observed and expected counts |
| groups defined a priori, not by a post-hoc cut of a continuous variable | inflated type-I error; the p-value no longer means what it prints |
| independent samples | clustered or repeated observations need a different variance |

### 5.5 Interpretation

The null hypothesis is equality of the survival functions across groups, i.e. `H0: S_1 = ... = S_G`.
A small `P` says the observed event timing differs more than hypergeometric sampling would explain; it
does **not** say which groups differ (use the pairwise rows descriptively), does not estimate an effect
size (use `cox_regression` for a hazard ratio), and does not adjust for covariates.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| `lifelines` importable | raises the install hint |
| input 2-D numeric Form | 1-D raises; non-numeric rejected by contract validation |
| three required names present | required-name error |
| the three labels exist in the clinical axis | label error listing available names |
| `group_map` is a mapping | non-dict raises |
| `groups` non-empty list of existing names | empty or unknown raises |
| at least two strata after filtering | raises |
| `time >= 0`, finite time/event, decodable group | rows dropped silently |
| event codes exactly `0`/`1` | SILENT: other codes are excluded from both events and censoring |
| `pairwise: true` with fewer than three groups | SILENT: flag ignored, only the overall row is emitted |
| multiplicity control | SILENT: none is applied and none is reported |
| `output` unique in the graph | duplicate name rejected by the graph compiler, not by the operator |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `logrank_test: lifelines is required. Install with: pip install lifelines` | package missing in the execution environment | install `lifelines>=0.30,<0.31` or run in `core` with the library dependencies present |
| `logrank_test: 'time_label' is required` | required name missing | supply the label |
| `logrank_test: input must be 2D, got ndim=1` | vector wired in | wire a clinical table |
| `logrank_test: time_label='OS_TIME' not in dim 'feature'. Available: [...]` | typo or wrong axis | copy a label from the list |
| `logrank_test: 'group_map' must be a dict, got list` | array given | pass an object |
| `logrank_test: 'groups' must be a non-empty list` | empty selection | omit the parameter |
| `logrank_test: groups not found: ['Stage V']. Available: ['Stage I', 'Stage II']` | names not produced by the mapping | align `group_map` values with `groups` |
| `logrank_test: no samples with valid time, event and group values` | all rows filtered out | clean the table |
| `logrank_test: need at least 2 groups, got 1` | single stratum after filtering | check `group_label`/`group_map` |
| `输出名称 'logrank_result' 重复或为空，请为它设置独立名称。` | two nodes share an output name | give each node a unique `output` |

## 7. Complexity and resources

Let `n` be the retained samples, `G` the groups and `P = G(G-1)/2` the pair count.

| phase | cost |
| --- | --- |
| row filtering and flattening | `O(n)` time, `O(n)` memory |
| overall multivariate test | `O(n log n)` sorting of event times plus `O(n G)` accumulation and an `O(G^3)` solve |
| pairwise rows | `P` two-sample tests, each `O(n)` after a shared ordering, i.e. `O(P n)` |
| output | `O((1 + P) * 3)` floats |

Worst case `O(G^2 n + G^3)`, memory `O(n)` for the flattened arrays plus `O(G^2)`. The operator keeps
Python lists per row, so constant factors are large relative to a pure NumPy pipeline. Contract:
`memory_modes: ["full"]`, `supports_cuda: false`, one input port against the graph cap of 20.

## 8. Environment and dependencies

| item | value |
| --- | --- |
| environment | `core` |
| declared dependencies | `lifelines<0.31,>=0.30` |
| import guard | both lifelines imports happen inside `run()`, so the failure is a step error |
| other imports | NumPy |
| preparation | none; if `core` lacks lifelines the step fails with the install hint |

The upper bound `lifelines<0.31` matters: `multivariate_logrank_test` signature and the `summary`
column names used by the survival family are pinned to the 0.30 line.

## 9. Recommended usage

Minimal valid graph: the clinical source feeds the test, and the resulting Form is consumed by a
tabular viewer or a report node. The reference validated graph wires `logrank_test_2` into `describe_5`
with `pairwise: true` and four pooled stages
(`verification/five-layer-8.0.1/L5_survival_validate.json`).

```json
{
  "schema_version": 2,
  "name": "logrank-demo",
  "base_dir": ".",
  "nodes": [
    {"id": "clinical", "kind": "source", "operator": null, "title": "clinical",
     "position": {"x": 70.0, "y": 100.0}, "params": {}, "context_params": {},
     "source": {"reader": "TsvReader", "path": "input/clinical.tsv",
                "dims": ["sample", "feature"], "labels": {"feature": "builtin"},
                "args": {"header": true, "reader": "csv", "sep": "\t"}},
     "input_count": 1, "route": null},
    {"id": "logrank_1", "kind": "operator", "operator": "logrank_test", "title": "Log-rank",
     "position": {"x": 360.0, "y": 100.0}, "params": {
        "time_label": "OS_Time_nature2012",
        "event_label": "OS_event_nature2012",
        "group_label": "AJCC_Stage_nature2012",
        "group_map": {"Stage IA": "Stage I", "Stage IB": "Stage I", "Stage IIA": "Stage II"},
        "groups": ["Stage I", "Stage II"],
        "pairwise": false, "output": "logrank_result"},
     "context_params": {}, "source": null, "input_count": 1, "route": null},
    {"id": "describe_2", "kind": "operator", "operator": "describe", "title": "summary",
     "position": {"x": 650.0, "y": 100.0}, "params": {}, "context_params": {},
     "source": null, "input_count": 1, "route": null}
  ],
  "edges": [
    {"id": "clinical-logrank_1-0", "source": "clinical", "target": "logrank_1",
     "sourceHandle": "out", "targetHandle": "in-0", "adaptation": null},
    {"id": "logrank_1-describe_2-0", "source": "logrank_1", "target": "describe_2",
     "sourceHandle": "out", "targetHandle": "in-0", "adaptation": null}
  ],
  "memory": {"enabled": false}, "params": {}, "runtime": {}
}
```

Proving job: `exec-3ab43c63220948f3949245351d9441de`, task `T05-GEO-differential-expression`, step
`surv.s3` (status `ok`), overall chi-square `7.9817`, `df 1`, `P 0.004725`.

| do | don't |
| --- | --- |
| read `P` and `chi2` by their real labels | ask for a column called `p` or `statistic` |
| use the overall row as the primary result | treat six unadjusted pairwise p-values as six findings |
| encode groups upstream, map display names with `group_map` | cut a continuous variable into groups to get a small p-value |
| reuse the same clinical Form as `kaplan_meier` and `cox_regression` | feed a pre-aggregated summary table |
| check `df` equals `G - 1` | compare a `df = 3` statistic with a `df = 1` critical value |

## 10. Pitfalls

1. **Looking for a `p` column.** Symptom: label resolution error downstream. Root cause: the statistic
   labels are `chi2`, `df`, `P` (`library/seed/src/task/step/steps/logrank_test.py:40`). Fix: use `P`.
2. **`pairwise: true` produced no pairwise rows.** Symptom: a single output row. Root cause: pairwise
   requires at least three groups (`:226`). Fix: keep three or more strata, or accept the overall test.
3. **`pairwise: true` produced more rows than expected.** Symptom: `1 + G(G-1)/2` rows. Root cause: the
   overall row is always emitted first. Fix: slice from row 1 when you only want pairs.
4. **Two-group table, `df` printed as 1 but statistic looks small.** Symptom: apparent inconsistency
   with a `df = G - 1` reading. Root cause: `df` is set from the group count, not from the test object
   (`:218`); for `G = 2` they coincide, for `G > 2` the reported `df` is what the covariance rank is.
   Fix: none; it is correct by construction.
5. **Event code `2` hides events.** Symptom: fewer events than the table suggests, larger p-value. Root
   cause: only `e == 1` is an event. Fix: recode competing-risk codes before the test.
6. **Duplicate output name.** Symptom: graph fails to compile with the Chinese message. Root cause: two
   nodes register the same `output`. Fix: unique `output` per node.
7. **Comparing p-values across runs with different `group_map`.** Symptom: p-values move a lot. Root
   cause: pooling changes `G` and therefore `df` and the covariance. Fix: freeze the mapping.

## 11. Pre-submit checklist

- [ ] input is the clinical table with samples on axis 0.
- [ ] `time_label`, `event_label`, `group_label` exist and are spelled exactly.
- [ ] event column contains only `0`/`1`.
- [ ] groups are encoded upstream; `group_map` keys are the decoded text.
- [ ] `pairwise` only if you really want unadjusted pair tests, and `G >= 3`.
- [ ] the downstream node reads `chi2`/`df`/`P`, not `p`.
- [ ] `output` is unique in the graph.
- [ ] `lifelines` is available in the target environment.

## 12. Evidence

| evidence | value |
| --- | --- |
| descriptor | `docs/ops-sop/_generated/descriptors/logrank_test.json` |
| registered source | `docs/ops-sop/_generated/sources/logrank_test.py` (stub); canonical `library/seed/src/task/step/steps/logrank_test.py` |
| statistic labels | `library/seed/src/task/step/steps/logrank_test.py:40` |
| output name guard | `operon/planning/graph_compiler.py:147-148` |
| verifying job | `exec-3ab43c63220948f3949245351d9441de`, step `surv.s3`, status `ok` |
| verifying task | `T05-GEO-differential-expression` |
| observed result | overall chi-square `7.9817`, `df = 1`, `P = 0.004725` (two-group test) |
| validated reference graph | `verification/five-layer-8.0.1/L5_survival_validate.json` (nodes `logrank_test_2`, edge to `describe_5`) |

Not verifiable from this checkout: the exact `lifelines` build string inside the execution environment
(only the declared pin is visible), and the persisted output Form of the proving job (no run
directories are present). The `P` value above is the number recorded for that run; it is consistent
with a one-degree-of-freedom chi-square of `7.9817`.

---
id: kaplan_meier
kind: operator
title: KM
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.kaplan_meier:KaplanMeierStep
category: 可视化
env: core
verified_verdict: careful
sop_version: 1
verified_jobs:
  - exec-3ab43c63220948f3949245351d9441de
verified_tasks:
  - T05-GEO-differential-expression
updated: 2026-11-29
---

# kaplan_meier - grouped Kaplan-Meier survival curves

## 0. Contract

`kaplan_meier` consumes exactly one 2-D numeric Form whose rows are samples and whose columns are
clinical variables (`time`, `event`, and at least one grouping column), and it produces **no data
output at all**: the operator's output contract is `{"mode": "none"}`, so it emits one figure
(`figures/<filename stem>.png`, `.pdf` and `.svg` plus a `.figure.json` sidecar) and a step report
JSON, and it can never be wired to another node. Anything that expects a survival table or a CSV from
this operator will wait forever; the numbers live only inside the step report and the figure.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `kaplan_meier` |
| kind | `operator` |
| title | `KM` |
| version | `1.0.0` (library implementation version `1.0.4`) |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.kaplan_meier:KaplanMeierStep` |
| canonical source | `library/seed/src/task/step/steps/kaplan_meier.py` |
| generated mirror | `docs/ops-sop/_generated/sources/kaplan_meier.py` |
| provider | `operon-plots` |
| category | `可视化` |
| environment | `core` |
| contract source | `docs/ops-sop/_generated/descriptors/kaplan_meier.json` |

The operator is pure NumPy plus Matplotlib; it does **not** import `lifelines` and does not depend on
`logrank_test` or `cox_regression`. Its class definition and `run()` entry are at
`library/seed/src/task/step/steps/kaplan_meier.py:73`.

## 2. Ports, forms and metadata

There is one input port and no passable output port.

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D: axis 0 = samples, axis 1 = clinical variables. The contract declares `dims: []`, so axis names are not fixed by the operator and are read from the incoming Form. | none required; `time_label`, `event_label`, `group_label` must each exist in the label set of axis 1 | `form` (numeric `true`) | yes, arity exactly 1 | `Step 'kaplan_meier' expects 1 inputs, got N` (`src/task/runner.py:215-225`) |
| `out` | - | - | **none**: figure files only, no Form, `output_parameter: null` | n/a | `kaplan_meier contract: report operator cannot register a Form` (`src/task/runner.py:137-148`) |

Because `output_parameter` is `null`, the runner computes `required_outputs = []` for this operator, so
the absence of a registered Form is legal and no "declared output was not registered" error is raised
(`src/task/runner.py:131-140`).

Files produced per invocation:

| artifact | path | notes |
| --- | --- | --- |
| figure | `<run_dir>/figures/<stem>.png`, `.pdf`, `.svg` | one `<filename>` yields three formats; dpi from `figure_dpi`; collision counter appends `-2`, `-3` ... |
| figure sidecar | `<run_dir>/figures/<stem>.figure.json` | list of `{id, title, format, path, filename, width_mm, height_mm, dpi}` for every written format (`library/seed/src/task/step/steps/_plot_helpers.py:96-97`) |
| step report | `<run_dir>/steps/<NN>_kaplan_meier.json` | `step.export(ctx)` payload: `kind`, `filename`, `path`, `labels`, `group_map`, `n_samples`, `groups`, `curves` (per group `n`, `n_events`, `n_censored`, `median_survival`, `time`, `survival`, `at_risk`, `censor_times`) |

In a job view the composite path is re-prefixed `stages/<index>/`, with index 0 for a single local
execution stage (`src/web/execution.py:1248`).

Metadata read from the incoming Form:

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `encoders` | the reader that built the table (e.g. `TsvReader`) | no | `{dim: {label: {code: text}}}` inverse map; `kaplan_meier` uses `form.info["encoders"][feature_dim][group_label]` to turn integer codes back into group labels (`library/seed/src/task/step/steps/kaplan_meier.py:141-144`). Without it, codes are decoded as numbers. |
| `missing_code` | reader | no | not consulted by this operator; missingness is detected with `np.isfinite` on the time, event and group columns |

The operator writes **no** info keys on any Form (it has none) and records its summary under
`ctx.metadata[self.name]` keyed by filename (`library/seed/src/task/step/steps/kaplan_meier.py:263-267`).

## 3. Parameters

All parameters are optional at the schema level except the four in the `required` list. Only
`time_label`, `event_label`, `group_label`, `group_map`, `groups`, `filename`, `title`, `xlabel`,
`ylabel`, `xlim`, `show_censors`, `show_ci`, `figure_dpi` and `figure_font_size` are read by the
code; the two millimetre overrides are consumed by the shared figure writer.

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `time_label` | string | - | must be a label of the clinical-variable axis | yes | column holding follow-up time; units are the units of that column | `kaplan_meier: 'time_label' is required` / `kaplan_meier: time_label='X' not in dim 'feature'. Available: [...]` |
| `event_label` | string | - | same axis | yes | column holding the event indicator: `1` = event, `0` = censored | `kaplan_meier: 'event_label' is required` / label-not-found error |
| `group_label` | string | - | same axis | yes | column whose values define the strata | `kaplan_meier: 'group_label' is required` / label-not-found error |
| `group_map` | object (or array) | none | mapping `decoded label -> legend label` | no | relabels group values before stratification; keys are the **decoded** text of the column | `kaplan_meier: 'group_map' must be a dict, got <typename>` |
| `groups` | array of string | all present groups, sorted | subset of post-`group_map` names | no | selects and orders the strata drawn | `kaplan_meier: 'groups' must be a non-empty list` / `kaplan_meier: groups not found: [...]` |
| `filename` | string | `kaplan_meier.png` | basename with suffix in `.png/.pdf/.svg/.jpg/.jpeg/.tif/.tiff/.webp`; no path separators | yes | figure file name inside `figures/` | `ValueError: Figure filename must be an image/PDF inside the figures directory` |
| `title` | string | none | free text | no | axes title | - |
| `xlabel` | string | `Time` | free text | no | x-axis label | - |
| `ylabel` | string | `Survival probability` | free text | no | y-axis label | - |
| `xlim` | array of number | none | exactly `[min, max]` | no | x-axis limits | `kaplan_meier: xlim must be [min, max], got <value>` |
| `show_censors` | boolean | `true` | `true`/`false` | no | draw `+` ticks at censoring times, interpolated onto the step curve | - |
| `show_ci` | boolean | `false` | `true`/`false` | no | **declared but ineffective** - the confidence band is gated on `ci_low is not None`, and `_km_estimate` always returns `None` | none - silent no-op |
| `figure_width_mm` | number | none | `> 0` | no | figure width in mm; height is rescaled proportionally | `ValueError: Figure dimensions and DPI must be positive` |
| `figure_height_mm` | number | none | `> 0` | no | figure height in mm, applied after the width rule | same |
| `figure_dpi` | integer | `300` | `>= 72` (schema) | no | raster resolution | same |
| `figure_font_size` | number | `8` | `> 0` | no | base font size for all rcParams | - |

### time_label

The single column that supplies follow-up time. Nothing rescales it: days stay days, months stay
months. The reference validated graph uses TCGA BRCA with `OS_Time_nature2012` in days and an explicit
`xlabel` of `Time (days)` (`verification/five-layer-8.0.1/L5_survival_validate.json`), while the
GSE11121 run behind the proving job used months. Always set `xlabel` to the real unit; the axis is
otherwise unlabelled as to unit.

### event_label

Only the literal values `1` and `0` are meaningful. `1` is an event, `0` is a censor. Any other
numeric code (for example a competing-risk code `2`) is **neither** an event nor a censor: it never
appears in `unique_event_times` and never in `censor_times`, yet it stays in the risk-set denominator
(`library/seed/src/task/step/steps/kaplan_meier.py:286-298`). Recode to `0/1` before the operator.

### group_label

Values are decoded through `encoders` when present, then passed through `group_map`. With no encoder
the decoded label of a numeric column is the number formatted as text (`1`, `0`, `1.5`), so
`group_map` keys must be strings such as `"1"` and `"0"`, never numbers.

### group_map

Applied per row before grouping, so `groups` and the legend see the mapped names. Several source
values may collapse into one stratum, which is the intended way to pool stages (for example
`{"Stage IA": "Stage I", "Stage IB": "Stage I"}`).

### groups

When present it fixes both membership and draw order; unknown names abort the step instead of being
dropped. When absent the order is `sorted(by_group.keys())`, i.e. lexicographic, not clinical order.

### filename

The suffix decides the first format; the writer always adds `png`, `pdf` and `svg`
(`library/seed/src/task/step/steps/_plot_helpers.py:70`). A value without an allowed suffix is
rejected before anything is written.

### show_ci

Must be documented as inert. See section 5.3: no variance estimator exists, `ci_low`/`ci_high` are
hard-coded to `None` (`library/seed/src/task/step/steps/kaplan_meier.py:324-325`), and the band code
is unreachable (`library/seed/src/task/step/steps/kaplan_meier.py:206-210`).

### xlim

`[min, max]` only; a tuple, a two-element dict, or a three-element list fails the length/type check.

## 4. Code logic

1. `run()` reads `inputs[0]` and the parameter block, applying defaults for `xlabel`, `ylabel`,
   `show_censors` and `show_ci` (`library/seed/src/task/step/steps/kaplan_meier.py:79-92`).
2. `setup_style(ctx)` applies the shared rcParams (DejaVu Sans, 7-colour cycle, spines off, dpi 300)
   and honours `figure_font_size` (`library/seed/src/task/step/steps/_plot_helpers.py:19-46`).
3. The four required names are checked by looping over `("time_label", "event_label", "group_label",
   "filename")` (`library/seed/src/task/step/steps/kaplan_meier.py:94-101`), then the Form is required
   to be 2-D (`:102-105`).
4. The three column labels are verified against the label set of the second axis, worst case listing
   every available label (`:119-128`).
5. Columns are extracted with `np.take(..., axis=form.dims.index(feature_dim))`, so the sample axis is
   `form.dims[0]` and the clinical axis is `form.dims[1]` (`:130-135`).
6. Times and events are cast to float; the group column is decoded through the encoder map when one
   exists (`:137-147`).
7. A row loop keeps only rows with finite time, finite event, `time >= 0` and a decodable group name,
   then applies `group_map` (`:150-165`). Empty result is an error (`:167-171`).
8. `groups`, when supplied, is validated against the surviving strata (`:173-183`); otherwise the
   order is the sorted key order (`:186`).
9. Each stratum is summarised by `_km_estimate` (`:188-193`).
10. Plotting: `figsize=(5.5, 4.5)`, one tab10 colour per stratum, `ax.step(where="post")` at
    linewidth 1.5, legend labels `"<group> (n=<n>)"` (`:195-205`); optional censor ticks are
    interpolated onto the curve with `np.interp` (`:211-218`); y-limits are fixed to `-0.02 .. 1.02`
    (`:222`).
11. `save_figure` resolves `figures/` under the run directory, writes every format, writes the
    sidecar, and closes the figure (`library/seed/src/task/step/steps/_plot_helpers.py:49-95`).
12. `export()` returns the curve payload wrapped by `figure_report`, which folds the sidecar in as
    `figures` (`library/seed/src/task/step/steps/kaplan_meier.py:250-278`).

## 5. Mathematics

### 5.1 Product-limit estimator

For a stratum with ordered distinct event times `t_1 < t_2 < ... < t_m`, let `n_i` be the number at
risk at `t_i` and `d_i` the number of events at `t_i`. The Kaplan-Meier estimator is

```
S(t) = prod_{i : t_i <= t} ( 1 - d_i / n_i )
```

implemented literally: `s *= 1.0 - d_i / at_risk if at_risk > 0 else 1.0`
(`library/seed/src/task/step/steps/kaplan_meier.py:297-299`). The curve starts at `(0.0, 1.0)` and is
drawn with `where="post"`, matching the right-continuous step function.

Guards and conventions actually used:

* Risk set: `n_i = #{T >= t_i}`, so a subject censored exactly at `t_i` is still counted at risk at
  `t_i`; this is the standard convention.
* `d_i = #{T == t_i and E == 1}`, i.e. only code `1` counts; other event codes are invisible
  (section 5.4).
* If `n_i == 0` the factor is skipped rather than dividing by zero.
* No continuity correction, no tie-breaking beyond the `(t == ti) & (e == 1)` mask.

### 5.2 Median survival

`median = min{t_i : S(t_i) <= 0.5}`, scanned in increasing time order
(`library/seed/src/task/step/steps/kaplan_meier.py:308-311`). If the curve never reaches 0.5 the value
is reported as `n/a` by `_fmt`.

### 5.3 Greenwood variance and the log-log interval - NOT IMPLEMENTED

The textbook companion to 5.1 is Greenwood's formula

```
Var[S(t)] = S(t)^2 * sum_{i : t_i <= t} d_i / ( n_i * (n_i - d_i) )
```

with the complementary log-log interval

```
sigma^2 = ( 1 / (log S(t))^2 ) * sum_i d_i / ( n_i * ( n_i - d_i ) )
CI = exp( -exp( log(-log S(t)) +- z_{1-alpha/2} * sigma ) )
```

This operator computes none of it. `_km_estimate` hard-codes `"ci_low": None` and `"ci_high": None`
(`library/seed/src/task/step/steps/kaplan_meier.py:324-325`), and the band is drawn only when those
values are non-`None` (`library/seed/src/task/step/steps/kaplan_meier.py:206-210`). Consequently
`show_ci: true` changes nothing in the output; the setting is accepted silently. Any confidence
statement about these curves must come from another tool.

### 5.4 Assumptions and what breaks them

| assumption | consequence of violation |
| --- | --- |
| independent (non-informative) censoring | the product-limit estimator is biased; censoring must not depend on future survival |
| event indicator is `1`/`0` | other codes are neither events nor censors, inflating the risk set and flattening the curve |
| follow-up time is non-negative and in consistent units | negative times are dropped; mixed units silently mis-scale the axis |
| strata are defined by a categorical column | a continuous `group_label` produces one stratum per distinct value and an unreadable plot |
| no competing risks | the complement `1 - S(t)` is not the cumulative incidence of the event of interest |

### 5.5 Interpretation

`S(t)` estimates the probability of surviving beyond `t`. Differences between strata are **not**
tested here: a visual gap is not a p-value, and overlapping curves with different censoring can still
be significantly different. Use `logrank_test` on the same table for inference and `cox_regression`
for covariate-adjusted effects.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| input is 2-D numeric Form | 1-D input raises; non-numeric input is rejected by contract validation before `run()` |
| `time_label`, `event_label`, `group_label`, `filename` present | missing name raises the required-name error |
| the three labels exist in the clinical axis | raises with the sorted list of available labels |
| `group_map` is a mapping | non-dict raises |
| `groups` is a non-empty list of existing names | empty list or unknown name raises |
| ``xlim`` is a 2-element sequence | otherwise raises |
| `time >= 0`, finite time/event, decodable group | those rows are dropped silently; if all rows drop, the step raises |
| at least one stratum survives | otherwise raises "no samples with valid time, event and group values" |
| event codes are exactly `0`/`1` | SILENT: other codes are ignored, no warning |
| `show_ci: true` | SILENT: no band is produced |
| `filename` carries an allowed image suffix | otherwise `ValueError` before writing |
| consumers expect a Form | SILENT: output mode is `none`, nothing can be wired onward |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `kaplan_meier: 'time_label' is required` | required name absent or empty | supply the column label |
| `kaplan_meier: input must be 2D, got ndim=1` | 1-D vector wired in | wire a table with a clinical-variable axis |
| `kaplan_meier: time_label='OS_TIME' not in dim 'feature'. Available: ['OS_Time_nature2012', ...]` | label typo or wrong axis | copy the label from the available list |
| `kaplan_meier: 'group_map' must be a dict, got list` | array given where a map is expected | use an object `{old: new}` |
| `kaplan_meier: 'groups' must be a non-empty list` | empty selection | omit the parameter or list real strata |
| `kaplan_meier: groups not found: ['Stage V']. Available: ['Stage I', 'Stage II']` | names not produced by the mapping | check `group_map` output names |
| `kaplan_meier: no samples with valid time, event and group values` | all rows non-finite, negative-time or undecodable | clean the table upstream |
| `kaplan_meier: xlim must be [min, max], got (0, 100, 2)` | wrong arity | pass a two-element list |
| `Figure filename must be an image/PDF inside the figures directory` | suffix missing/unsupported or a path separator in `filename` | use a plain basename ending in `.png` |
| `Figure dimensions and DPI must be positive` | non-positive millimetres or dpi | use positive numbers |
| `kaplan_meier contract: report operator cannot register a Form` | an attempt to give this operator a passable output | remove the downstream node; the figure is terminal |

## 7. Complexity and resources

Let `n` be the number of retained samples, `u` the number of distinct event times in a stratum and `k`
the number of strata.

| phase | cost |
| --- | --- |
| column extraction | `O(n)` per column |
| per stratum sort | `O(n_k log n_k)` |
| risk-set scan | `O(n_k)` for each distinct event time, i.e. `O(n_k * u_k)`, worst case `O(n_k^2)` |
| plotting | `O(u)` step vertices, plus one interpolation per censored subject |
| file writing | three raster/vector renders per call |

Total worst case `O(sum_k n_k^2)`, memory `O(n)` for the table plus `O(u)` per curve. The operator
is single-pass over the table and does not copy it; it holds six per-row Python lists
(`sample`, `time`, `event`, `group`) built in the row loop, so peak memory is dominated by the input
Form. The execution contract declares `memory_modes: ["full"]`, `supports_cuda: false`, and the graph
port cap is 20 while this operator uses exactly one input port.

## 8. Environment and dependencies

| item | value |
| --- | --- |
| environment | `core` (no isolated environment, no preparation step) |
| declared dependencies | none (`kaplan_meier` has no `dependencies` key in its descriptor) |
| runtime imports | NumPy, Matplotlib (Agg backend) |
| lifelines | **not** required, not imported |
| fonts / backend | DejaVu Sans, `pdf.fonttype 42`, `svg.fonttype none` (`library/seed/src/task/step/steps/_plot_helpers.py:19-46`) |

No network access, no reference data, no GPU. Because there is no dependency pin, this operator runs
in any environment that satisfies the library's core requirements.

## 9. Recommended usage

Minimal valid graph: one source node, one terminal `kaplan_meier` node. The shape below is the
validated schema-2 form used by the reference route (node/edge field names match
`verification/five-layer-8.0.1/L5_survival_validate.json`).

```json
{
  "schema_version": 2,
  "name": "km-demo",
  "base_dir": ".",
  "nodes": [
    {"id": "clinical", "kind": "source", "operator": null, "title": "clinical",
     "position": {"x": 70.0, "y": 100.0}, "params": {}, "context_params": {},
     "source": {"reader": "TsvReader", "path": "input/clinical.tsv",
                "dims": ["sample", "feature"], "labels": {"feature": "builtin"},
                "args": {"header": true, "reader": "csv", "sep": "\t"}},
     "input_count": 1, "route": null},
    {"id": "km_1", "kind": "operator", "operator": "kaplan_meier", "title": "KM",
     "position": {"x": 360.0, "y": 100.0}, "params": {
        "time_label": "OS_Time_nature2012",
        "event_label": "OS_event_nature2012",
        "group_label": "AJCC_Stage_nature2012",
        "group_map": {"Stage IA": "Stage I", "Stage IB": "Stage I", "Stage IIA": "Stage II"},
        "groups": ["Stage I", "Stage II"],
        "filename": "km_stage.png", "xlabel": "Time (days)",
        "title": "Overall survival by stage"},
     "context_params": {}, "source": null, "input_count": 1, "route": null}
  ],
  "edges": [
    {"id": "clinical-km_1-0", "source": "clinical", "target": "km_1",
     "sourceHandle": "out", "targetHandle": "in-0", "adaptation": null}
  ],
  "memory": {"enabled": false}, "params": {}, "runtime": {}
}
```

Proving job: `exec-3ab43c63220948f3949245351d9441de`, task `T05-GEO-differential-expression`, step
`surv.s2` (status `ok`). The same job also ran the log-rank (`surv.s3`) and Cox (`surv.s4`) steps on
the same table, which is the cheapest way to keep one clinical table for all three analyses.

| do | don't |
| --- | --- |
| keep all survival nodes fed by the **same** clinical Form so labels match | chain `kaplan_meier` into another node - it has no Form output |
| encode string group labels once, upstream, and use `group_map` for display names | put raw string labels in a numeric column and hope for decoding |
| set `xlabel` to the true unit of the time column | assume the axis is in days |
| use `groups` to fix clinical ordering | rely on the default, which is alphabetical |
| treat the figure as the deliverable and read numbers from the step report | wait for a CSV export of the curve |

## 10. Pitfalls

1. **Waiting for a data output.** Symptom: downstream node or script never receives a table.
   Root cause: `output.mode = none` and `output_parameter = null`; the operator cannot register a Form
   (`src/task/runner.py:137-148`). Fix: treat the figure as terminal and read `curves` from the step
   report if you need the numbers.
2. **`show_ci: true` produces no band.** Symptom: identical figures with the flag on and off. Root
   cause: `ci_low`/`ci_high` are always `None` (`library/seed/src/task/step/steps/kaplan_meier.py:324-325`).
   Fix: do not advertise confidence bands; compute Greenwood intervals elsewhere.
3. **Event code `2` treated as censoring.** Symptom: curve too flat, event count lower than expected.
   Root cause: only `e == 1` counts. Fix: recode to `0/1` upstream.
4. **`group_map` keys never match.** Symptom: `groups not found`. Root cause: keys must equal the
   *decoded* label text; an unencoded numeric column decodes to `"1"`, `"0"`, not to `1`, `0`.
   Fix: quote the keys as strings.
5. **Three files, one name.** Symptom: unexpected `.pdf`/`.svg` siblings. Root cause: the writer always
   adds `png`, `pdf`, `svg` (`library/seed/src/task/step/steps/_plot_helpers.py:70`). Fix: expect all
   three, or read the `figures` list from the step report.
6. **Name collision inside one run.** Symptom: `km-2.png`. Root cause: the writer bumps the counter when
   any sibling exists. Fix: unique `filename` per node.
7. **Rows silently disappearing.** Symptom: `n` smaller than the table. Root cause: non-finite time or
   event, negative time, undecodable group name are dropped in the row loop
   (`library/seed/src/task/step/steps/kaplan_meier.py:150-165`). Fix: validate the table first.
8. **Legend order looks arbitrary.** Symptom: `Stage III` before `Stage II`. Root cause: default order
   is `sorted(by_group.keys())`. Fix: pass `groups` explicitly.

## 11. Pre-submit checklist

- [ ] input is the 2-D clinical table, not a transposed matrix (rows = samples).
- [ ] `time_label`, `event_label`, `group_label` exist in the clinical-variable axis and are spelled
      exactly as in the source.
- [ ] event column contains only `0`/`1`.
- [ ] string strata are encoded upstream; `group_map` keys are the decoded text.
- [ ] `groups` lists exactly the post-mapping names, in the intended order.
- [ ] `filename` is a plain basename ending in `.png` and is unique in the graph.
- [ ] `xlabel` states the unit of the time column.
- [ ] no node consumes this operator's output.
- [ ] `show_ci` is left at `false` unless a band is genuinely not expected.

## 12. Evidence

| evidence | value |
| --- | --- |
| descriptor | `docs/ops-sop/_generated/descriptors/kaplan_meier.json` |
| registered source | `docs/ops-sop/_generated/sources/kaplan_meier.py`; canonical `library/seed/src/task/step/steps/kaplan_meier.py` |
| figure writer | `library/seed/src/task/step/steps/_plot_helpers.py` |
| contract enforcement | `src/task/runner.py` |
| verifying job | `exec-3ab43c63220948f3949245351d9441de`, step `surv.s2`, status `ok` |
| verifying task | `T05-GEO-differential-expression` |
| validated reference graph | `verification/five-layer-8.0.1/L5_survival_validate.json`, readiness `ready`, blocked `0`, fingerprint `2c25ae5d0691f2c6e91f02589e6de564994d2be7d64e21a8d4dc1e54ade02e69`, checked_at `2026-11-10T18:50:31` |
| real run values | the proving run's table is GSE11121 with follow-up in **months**; its KM step reported per-group `n`, events, censored and medians in the step report |

Not verifiable from this checkout: the on-disk `runs/<run_id>/figures/` tree of the proving job (no run
directories are present), and therefore the exact figure filenames that job wrote. Paths above are
derived from `library/seed/src/task/step/steps/_plot_helpers.py:49-97`, `operon/run_log.py:23` and
`src/web/execution.py:1248`, not from a sample artifact.

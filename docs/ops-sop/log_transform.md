---
id: log_transform
kind: operator
title: Log
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.log_transform:LogTransformStep
category: 数据整理
env: core
verified_jobs: [exec-3a5bbe13e1ef4c058c246e9f92f3a186]
verified_tasks: [T05]
verified_verdict: full
sop_version: 1
updated: 2026-11-29
---

# log_transform — element-wise logarithm with a pseudocount

## 0. Contract in one paragraph

`log_transform` applies `log_b(x + c)` element-wise to any numeric form, preserving its
dimensions, labels and axis metadata, and writes the result as a new form tagged with the
`log_transform` representation. `base` selects `2`, `10` or `e` (default `2`) and
`pseudocount` (default `1`) is added before the logarithm so that zeros remain finite. The
operator does not decide whether the input is already on a log scale, does not clip or
re-standardise, and does not check that the result is statistically sensible; that judgement
belongs to the caller, and the exported before/after distribution statistics exist precisely
to support it. Missing values stay missing, but values at or below `-pseudocount` become
`NaN` without an error.

## 1. Identity and provenance

- Kind `operator`, id `log_transform`, version `1.0.0`, code sha
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- Entry point `src.task.step.steps.log_transform:LogTransformStep`; declaring module
  `library/seed/src/task/step/steps/log_transform.py` (171 lines).
- Documentation sidecar `log_transform.LogTransformStep.md` (descriptor
  `documentation.status = generated`), parameter sidecar
  `log_transform.parameters.json` (`library/seed/src/task/step/steps/log_transform.py:31`).
- Shipped by `operon-expression` (`library/seed/src/task/step/steps/log_transform.py:30`);
  NumPy only, protocol revision 3.7, single input, no arity options.
- Related operators: `quantile_normalize` changes the distribution across samples before
  logging; `zscore` standardises after logging; `clr` is the compositional alternative for
  microbiome counts; `expm1`-style back-transformation is not provided, so keep `base` and
  `pseudocount` in the report.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | any: 0-D/1-D/2-D/N-D, no declared dims (`dims: []`) | preserved unchanged | dense numeric (`form` representation is accepted) | yes | `inputs_arity: 1`, engine arity check; `run()` indexes `inputs[0]` directly (`library/seed/src/task/step/steps/log_transform.py:60`) |
| out-0 | identical to in-0 | identical to in-0 | `log_transform` (declared output representation) | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | reader/upstream | no (output sets `NaN`) | input side: values equal to the code are located before the transform and restored as `NaN` afterwards (`library/seed/src/task/step/steps/log_transform.py:74-84`) |
| `representation` | `log_transform` | no | set to the literal `"log_transform"` on the output (`library/seed/src/task/step/steps/log_transform.py:88`) |
| `derived` | `project_metadata` | no | marks the output metadata as derived from the input (`library/seed/src/task/step/steps/log_transform.py:87`) |

Info keys read: `missing_code` only. Dims and labels are copied verbatim, so a downstream
`limma_de`, `pca` or `heatmap` sees exactly the same axes as before.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `base` | untyped (number or string) | `2` | `2`, `10`, `"e"`; any numeric `> 0` and `!= 1` is accepted by the resolver | no | logarithm base: `log(x + c) / log(base)` | `log_transform: base string must be 'e', '2' or '10', got 'x'`; `log_transform: base must be > 0 and != 1, got 0` |
| `pseudocount` | number | `1` | any float, but the code requires `> 0` | no | added before the logarithm: `log(x + c)` | `log_transform: pseudocount must be > 0, got 0.0` |
| `output` | string | none | valid step name | no | output form name | engine duplicate-name error |

### base

Resolved by `_resolve_base` (`library/seed/src/task/step/steps/log_transform.py:152-171`):
`"e"` maps to `math.e`, the strings `"2"`/`"10"` map to floats, and numbers pass through
after a positivity check. The descriptor advertises the enum `[2, 10, "e"]`; the resolver is
more permissive and accepts e.g. `3`, so a non-enum base is not an error.

### pseudocount

Read as `float(...)` and rejected unless strictly positive
(`library/seed/src/task/step/steps/log_transform.py:66-70`). This contradicts the descriptor's
`minimum: 0`: a schema-valid `pseudocount: 0` fails at runtime. With `c = 1` a zero becomes
`log(1) = 0` for every base, which is the usual reason the default is `1`.

### output

Engine-level output name; without it the form is written under `self.name`
(`library/seed/src/task/step/steps/log_transform.py:63`).

## 4. Code logic (step by step)

1. Resolve `base`, `pseudocount` and the output name
   (`library/seed/src/task/step/steps/log_transform.py:61-63`).
2. Normalise the base and reject a non-positive pseudocount
   (`library/seed/src/task/step/steps/log_transform.py:65-70`).
3. Copy the data to float64 and build the missing mask from `info["missing_code"]`, using
   `isnan` when the code is `NaN` and equality otherwise
   (`library/seed/src/task/step/steps/log_transform.py:72-78`).
4. Add the pseudocount and compute `log(x + c) / log(base)` under
   `np.errstate(invalid="ignore", divide="ignore")`
   (`library/seed/src/task/step/steps/log_transform.py:80-82`). The `errstate` is why a
   negative input produces `NaN` with no warning.
5. Restore the missing positions as `NaN`, cast to float32, and rebuild the form with the
   same dims and labels, setting `missing_code: NaN` and
   `representation: "log_transform"` (`library/seed/src/task/step/steps/log_transform.py:84-95`).
6. Compute before/after finite statistics (`min`, `max`, `mean`, `std`, quartiles) for the
   export (`library/seed/src/task/step/steps/log_transform.py:97-116`).
7. Export `base`, `base_input`, `pseudocount`, a human-readable `formula`, `n_valid`,
   `n_missing`, and the before/after statistics
   (`library/seed/src/task/step/steps/log_transform.py:118-127`).

**Contract disagreement (first-class finding).** The descriptor allows `pseudocount: 0`
(`minimum: 0`) but the code rejects it (`library/seed/src/task/step/steps/log_transform.py:66-70`),
and the descriptor types `base` as untyped/null while the resolver accepts arbitrary numeric
bases. Both are schema-versus-code gaps; pass `pseudocount >= 1` unless the science demands
otherwise.

## 5. Mathematics

**Transform.** For base `b > 0`, `b != 1`, pseudocount `c > 0`, and each element `x`:

$$y = \log_b(x + c) = \frac{\ln(x + c)}{\ln b}.$$

The implementation computes exactly this (`library/seed/src/task/step/steps/log_transform.py:80-82`).
For `c = 1` and `b = 2`, `x = 0` maps to `0`, `x = 1` to `1`, `x = 3` to `2`.

**Assumptions.** The input is on a linear, non-negative scale (counts, CPM, intensity).
The transform is monotone and variance-stabilising for positive right-skewed data; the
pseudocount makes zeros finite but compresses them toward the minimum, and for very small
counts the choice of `c` materially changes the fold changes computed downstream. Adding `c`
is not the same as `log1p` for bases other than `e`: `log_b(x + 1) != log1p(x)/log(b)` when
`b != e` — the pseudocount is added, not multiplied.

**Domain detection (already-log data).** There is no automatic check. Use the export's
`before` statistics to decide:

- If `before.min >= 0` and `before.max` is small (< 30) with `before.q50` around 5-12 and a
  near-symmetric distribution, the data are probably already `log2`: do **not** log again.
- If `before.max` is in the hundreds/thousands, or the distribution is strongly right-skewed
  with `before.min == 0` and `before.q50` far below `before.max`, the data are linear and a
  log is appropriate.
- After transforming, `after.max` should land in a biologically plausible range (roughly
  5-20 for log2 expression). An `after.max < 3` after a `before.max > 100` is a warning that
  the input was already log-scaled.
- In the T05 route, GSE10072 is distributed already log2 and was not re-logged, while
  GSE2034 and Golub are linear and used `log2(1 + x)`
  (`docs/ops-sop/_generated/verified_usage.json` → `log_transform`).

**Guards.** `x <= -c` makes `x + c <= 0`, so the logarithm is undefined and NumPy returns
`NaN` (or `-inf` at exactly zero, which the mask does not include); the `errstate` at
`library/seed/src/task/step/steps/log_transform.py:81` suppresses the warning, so this is a
silent boundary. Because the transform is element-wise there is no df, no correction and no
p-value; the meaningful outputs are the finite count and the before/after ranges.

**Interpretation.** Differences after the transform are log ratios only when `c = 0`; with a
pseudocount, `y_i - y_j = log_b((x_i + c)/(x_j + c))`, which is a shrunk log ratio. State the
base and pseudocount whenever the transformed values are compared with literature values.

## 6. Boundaries and failure modes

Preconditions:

| precondition | violated behaviour |
| --- | --- |
| numeric form | `astype` failure or object-dtype error |
| `pseudocount > 0` | `StepError` |
| `base` numeric, `> 0`, `!= 1`, or one of the accepted strings | `StepError` |
| at least one finite value | empty `before` stats become `NaN` (no error) |
| `x > -pseudocount` | `NaN` at that element, no error |

Verbatim errors:

| error message | cause | fix |
| --- | --- | --- |
| `log_transform: pseudocount must be > 0, got 0.0` | `pseudocount: 0` (schema-valid, code-invalid) | use `1` or a positive value |
| `log_transform: base string must be 'e', '2' or '10', got 'ln'` | unsupported string | use a number or one of the three strings |
| `log_transform: base must be a number or 'e', got 'log2'` | non-numeric, non-accepted string | pass `2` |
| `log_transform: base must be > 0 and != 1, got 1.0` | base 1 | choose another base |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — `x <= -pseudocount` yields `NaN`; a single negative value disappears from
   the finite statistics with no diagnostic.
2. **SILENT** — the operator cannot tell linear from already-log data; applying it twice
   produces a monotone but meaningless scale.
3. **SILENT** — a large pseudocount (e.g. `1e6`) compresses everything toward a constant;
   the export's `after.std` will be small but nothing fails.
4. **SILENT** — a numeric `missing_code` sentinel is masked only if it survives the addition;
   values within the sentinel's neighbourhood are transformed before masking, and a sentinel
   of `NaN` behaves differently from `0`.

## 7. Complexity and resources

- Time: `O(N)` for `N` elements, plus `O(N)` for the before/after statistics
  (`library/seed/src/task/step/steps/log_transform.py:97-116`), which sort a copy for the
  quartiles.
- Space: two dense float64 copies during the transform plus the float32 result, i.e. about
  `12 N` bytes at peak.
- Practical limits: fine to `10^8` elements; the transform itself is vectorised NumPy.
- GPU: none.

## 8. Environment, dependencies, resources

- Environment `core`; full-memory mode; no CUDA, no downloads.
- NumPy only. No SciPy, no statsmodels, no optional binaries.
- No prepare/repair step; `operon_workflow_check_environment` reports `core` ready.
- Degradation: none beyond a missing core environment.

## 9. Recommended usage (verified recipes)

Canonical fragment (from `library/seed/routes/rnaseq_de/task.yaml`):

```yaml
steps:
  - name: log_transform
    inputs: [counts_cpm]
    parameters_file: log_transform.parameters.json
    params: {base: 2, pseudocount: 1, output: counts_log}
  - name: heatmap
    inputs: [counts_log]
    params: {dim: gene, other_dim: sample, select: variance, standardize: row,
             top_n: 50, filename: top50_heatmap.png}
```

Verified job: `exec-3a5bbe13e1ef4c058c246e9f92f3a186` (T05 step s5) applied
`log2(1 + x)` to the linear datasets; the already-log2 GSE10072 matrix was left on its own
scale after inspecting its range.

| do | don't |
| --- | --- |
| record `base` and `pseudocount` in the report | compare transformed values without them |
| check `before.max`/`after.max` before trusting the scale | log a matrix twice |
| keep zeros at `c = 1` if they mean "absent" | use `pseudocount: 0` (rejected) |
| re-check axis dims after the transform | assume the operator sorts or renames axes |

Reader before / exporter after: any numeric reader; `export_results` supports both TSV
(2-D) and NPY, so even 1-D forms survive. The transform is a pure element-wise map, so the
exporter should normally be applied to the *original* if only the scale changed.

## 10. Pitfalls

1. **Symptom:** `log_transform: pseudocount must be > 0, got 0.0`.
   **Root cause:** the descriptor's `minimum: 0` does not match the code's strict check
   (`library/seed/src/task/step/steps/log_transform.py:66-70`).
   **Fix:** pass `1` (or any positive value).
2. **Symptom:** all values collapse to a narrow band around 0-2.
   **Root cause:** the input was already log2 and got logged again.
   **Fix:** inspect `before.max` in the export; skip the step for log-domain data.
3. **Symptom:** new `NaN`s after the transform.
   **Root cause:** negative values at or below `-pseudocount` (`np.log` domain).
   **Fix:** shift the data or fix the negatives upstream; the operator will not warn.
4. **Symptom:** `after.max` is around 1 while the input max was 50000.
   **Root cause:** base `10` with pseudocount `1` gives a compressed range; or double-log.
   **Fix:** prefer base `2` for expression and check the export stats.
   **`zh:`** 先把数据判断为线性或已取对数，再决定是否调用本算子。

## 11. Pre-submit checklist

- `operon_validate` passes with one input.
- Input scale confirmed linear; `before.max` / `before.q50` inspected in a dry run.
- `base` and `pseudocount` recorded for the report.
- Expected shape identical to the input; labels and dims unchanged.
- Sanity: `n_valid + n_missing` equals the element count; `after.min >= -40` for base 2;
  `after.max` within a plausible log range.
- Export the transformed form and compare `before`/`after` statistics from the run report.

## 12. Evidence

- `exec-3a5bbe13e1ef4c058c246e9f92f3a186` — T05 step s5, complete; GSE2034 was linear
  and became `log_2(x + 1)`, while GSE10072 was already log2 and was not re-logged.
- Workspace root `<workspace>/T05-GEO-differential-expression`:
  - `results/req-a5046cc89c4d672fe9668c1b/results/runs/20261129T104719-c502a84cd4b3/steps/01_log_transform.json`
    — 524 B, md5 `9790aa5c359f4d2ec8553a4bfbc99d7a`: `base = 2.0`,
    `pseudocount = 1.0`, `formula = "log_2(x + 1)"`, `n_valid = 6372938`,
    `n_missing = 0`.
  - `results/req-c56c4aed39c2f5d3a4a6351f/results/runs/20261129T104746-e8bdd6bac6c4/steps/01_log_transform.json`
    — 534 B, md5 `9536239b9318d0c39712b484936c8d48`: `n_valid = 328560`,
    `n_missing = 104400` (Affymetrix absent calls, preserved as missing, not imputed).
  - Downstream DE tables that consumed the transformed matrices:
    `results/req-a5046cc89c4d672fe9668c1b/results/artifacts/exports/19a419859fca48fb91e076dbb2ba9e3d/t05_de_gse2034_log2.csv`
    (3,184,060 B, md5 `498821f62b970730105a4e955af635bc`) and
    `results/req-c56c4aed39c2f5d3a4a6351f/results/artifacts/exports/6df1c7fe8581430bb5e6c1ee96e355fb/t05_de_golub_log2.csv`
    (1,170,198 B, md5 `65c4acbb74b194f8a926a724f1ca3267`).
- The already-log2 domain is documented by the input value range 4.53–11.80 for
  GSE10072 (no re-transform applied); both records above are on the `x + 1` scale and
  stay non-negative.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `log_transform`.

---
id: ttest_paired
kind: operator
title: Paired t-test
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.ttest_paired:TTestPairedStep
category: Statistics
env: core
verified_jobs: [exec-c4cb71cbd22f469f93a0a2946bfa81e5]
verified_tasks: [T03]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

# ttest_paired — paired Student t-test per feature

## 0. Contract in one paragraph

`ttest_paired` tests, for every feature, whether the mean within-sample difference between
two paired conditions is zero. The declared shape is two inputs: a
`[feature_dim, sample_dim]` matrix and a `[sample_dim, group_dim]` metadata table whose
`group_label` column names exactly two groups; samples are paired by their order inside
each group after alignment to the metadata, the two groups must have equal size, and the
result is a `[feature_dim, statistic]` matrix with labels `T` (index 0) and `P` (index 1)
holding Student's t statistic and its two-sided p-value on `n - 1` degrees of freedom. A
second, undocumented mode accepts any two forms that are 1-D or single-column, pairs them
by position, and returns the 1-D vector `t, p, n, mean_diff`. The caller guarantees paired
measurements, numeric data, and exactly two groups; the operator does not adjust for
multiple testing, does not test blocking factors, and does not verify that the sample
alignment across the two ports is biologically correct.

## 1. Identity and provenance

- Kind `operator`, id `ttest_paired`, version `1.0.0`, code sha
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- Entry point `src.task.step.steps.ttest_paired:TTestPairedStep`; declaring module
  `library/seed/src/task/step/steps/ttest_paired.py` (171 lines).
- Documentation sidecar `ttest_paired.TTestPairedStep.md` (descriptor
  `documentation.status = generated`), parameter sidecar
  `ttest_paired.TTestPairedStep.parameters.json`
  (`library/seed/src/task/step/steps/ttest_paired.py:16`).
- Shipped by `operon-core` (provider tag at
  `library/seed/src/task/step/steps/ttest_paired.py:15`); depends on `scipy>=1.11`
  (`library/seed/src/task/step/steps/ttest_paired.py:48`), protocol revision 3.7.
- Related operators: `limma_de` is the moderated-t alternative for two independent
  groups and adds empirical-Bayes variance shrinkage and FDR; `correlation` measures
  association rather than a paired mean shift; `rank_test` is the non-parametric
  signed-rank alternative.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[feature_dim, sample_dim]` in matrix mode; any 1-D or `n x 1` form in vector mode | feature names on `feature_dim` become output row labels; `sample_dim` labels are not compared with in-1 | dense numeric | yes | engine arity check requires 2 ports; `run()` indexes `inputs[0]`/`inputs[1]` directly (`library/seed/src/task/step/steps/ttest_paired.py:59`) |
| in-1 | `[sample_dim, group_dim]` in matrix mode; any 1-D or `n x 1` form in vector mode | the `group_label` column carries the two group codes | dense numeric or categorical column | yes | same |
| out-0 | matrix mode `[feature_dim, statistic]`; vector mode `[statistic]` | matrix: `T` at 0, `P` at 1; vector: `t` at 0, `p` at 1, `n` at 2, `mean_diff` at 3 | dense float32 | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | readers/upstream | no (output sets `NaN`) | input side: a value equal to the code is not explicitly masked by this operator; `scipy` propagates `NaN` into `t` and `p` |
| `mode` | `ttest_paired`, vector mode | no | literal `"vectors"` |
| `n_pairs` | `ttest_paired`, vector mode | no | number of finite pairs used |
| `mean_difference` | `ttest_paired`, vector mode | no | mean of (first port minus second port) |

Info keys read: none besides the framework's `missing_code` convention. The group column is
read through `group_values`, which accepts either a parallel vector on `sample_dim` or a
column named `group_label` on the other axis
(`library/seed/src/task/step/steps/_ext_common.py:66-91`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `feature_dim` | string | `feature` | any dimension name on the matrix input | no | names the feature axis in matrix mode | `metadata: ...`/`expected dims` errors from `_matrix_common.matrix` |
| `sample_dim` | string | `sample` | any dimension name on both inputs | no | names the sample axis used to align matrix and metadata | `expected dims 'sample' and 'feature', got (...)` |
| `group_dim` | string | `sample` | any dimension name on the metadata input | no | selects which axis of the metadata table is parallel to `sample_dim` | `metadata: group column 'group' is not parallel to 'sample'` |
| `group_label` | string | none | column name present on the metadata | yes in practice (not marked `required` in the schema) | picks the two-level grouping column | `KeyError: 'group_label'` at `library/seed/src/task/step/steps/ttest_paired.py:63` |
| `alternative` | string | `two-sided` | `two-sided`, `less`, `greater` | no | passed straight to `scipy.stats.ttest_rel`; an unknown string raises `ValueError`, which the per-feature `except` converts to `t = p = NaN` | no operator-level error: the whole statistic column becomes `NaN` silently |
| `output` | string | none | any valid step name | no | overrides the output form name | engine-level duplicate step-name error |

### feature_dim, sample_dim, group_dim

All three are plain names resolved against the incoming forms; matrix mode requires the
matrix to carry `feature_dim` and `sample_dim`, and the metadata to carry `sample_dim` and
the group column. The implementation passes the same `feature_dim`/`sample_dim` to
`grouped(...)` (`library/seed/src/task/step/steps/ttest_paired.py:64`), which validates the
names with `require_dims`-style messages from `_matrix_common.matrix`
(`library/seed/src/task/step/steps/_matrix_common.py:10-26`).

### group_label

Read with a direct dictionary access at
`library/seed/src/task/step/steps/ttest_paired.py:63`, so an omitted parameter raises a
`KeyError` rather than a curated `StepError`. This is the single most common failure: the
descriptor lists `group_label` without a default and without `required`, but the code is
unconditionally dependent on it.

### alternative

Passed to `scipy.stats.ttest_rel(..., alternative=...)`
(`library/seed/src/task/step/steps/ttest_paired.py:73-76`). `less` tests
`mean(first - second) < 0`, `greater` tests `> 0`; the sign follows the **first** port.

### output

Engine-level output name override; the operator writes to `ctx[self.name]` otherwise.

## 4. Code logic (step by step)

1. If **all** inputs are vectors, divert to the vector path and return
   (`library/seed/src/task/step/steps/ttest_paired.py:56-58`). `_is_vector` means a Form
   with `ndim == 1`, or `ndim == 2` with a singleton axis
   (`library/seed/src/task/step/steps/ttest_paired.py:145-151`).
2. Otherwise unpack `data, meta = inputs` and resolve the three dimension names and
   `group_label` (`library/seed/src/task/step/steps/ttest_paired.py:59-63`).
3. Build per-group sample × feature column blocks with
   `grouped(data, meta, sample_dim, feature_dim, group_dim, group_label)`
   (`library/seed/src/task/step/steps/ttest_paired.py:64`), which imputes missing matrix
   values by the per-feature column mean before splitting
   (`library/seed/src/task/step/steps/_matrix_common.py:23`).
4. Require exactly two groups and equal group sizes
   (`library/seed/src/task/step/steps/ttest_paired.py:65-68`); this is what makes the test
   paired rather than independent.
5. For each feature call `scipy.stats.ttest_rel(values[0], values[1], alternative=...)`
   (`library/seed/src/task/step/steps/ttest_paired.py:70-76`); a `ValueError` degrades to
   `(NaN, NaN)` for that feature only
   (`library/seed/src/task/step/steps/ttest_paired.py:77-78`).
6. Assemble the float32 `[n_features, 2]` matrix, label the statistic axis
   `{"T": 0, "P": 1}`, and set output `missing_code` to `NaN`
   (`library/seed/src/task/step/steps/ttest_paired.py:80-89`).
7. Vector path: read both ports with `_vector_values`, require equal lengths, drop
   non-finite pairs, require at least two pairs, then call `ttest_rel` once
   (`library/seed/src/task/step/steps/ttest_paired.py:93-118`).
8. Emit the 1-D `[statistic]` form with `t, p, n, mean_diff` and the vector-mode info keys
   (`library/seed/src/task/step/steps/ttest_paired.py:119-136`).

**Contract disagreement (first-class finding).** The descriptor declares in-0 as
`[feature_dim, sample_dim]` and in-1 as `[sample_dim, group_dim]`, and it leaves
`group_label` out of `required`. In reality (a) `group_label` is mandatory because it is
read with `ctx.step_params["group_label"]`, and (b) any two 1-D or single-column forms
bypass the declared shape logic entirely and are paired positionally. A two-port wiring of
two equally shaped vectors therefore validates and runs even though the declared contract
describes a matrix plus a metadata table. The workaround used in the field is to feed the
two condition vectors as single-column forms (for example through a `TxtReader` whose
declared shape names match), which produces the 1-D `t, p, n, mean_diff` output instead of
the matrix.

## 5. Mathematics

**Matrix mode.** For feature `g`, let `x_{g,1..n}` and `y_{g,1..n}` be the paired values in
the two groups, paired by position within each group's sample order (which follows the
metadata order after the shared-sample filter). With differences `d_{g,i} = y_{g,i} - x_{g,i}`:

$$\bar d_g = \frac{1}{n}\sum_{i=1}^{n} d_{g,i}, \qquad
s_{d_g} = \sqrt{\frac{1}{n-1}\sum_{i=1}^{n}\left(d_{g,i} - \bar d_g\right)^2}, \qquad
t_g = \frac{\bar d_g}{s_{d_g}/\sqrt{n}},$$

with `n - 1` degrees of freedom. The two-sided p-value is
`2 * Pr(T_{n-1} >= |t_g|)`; the one-sided alternatives use the corresponding tail. Because
the test is computed on differences, any constant per-sample offset cancels and the test is
the same as a one-sample test on `d`. Both groups must therefore have the same `n`, and the
sample ordering must encode the pairing; the operator checks the size but cannot check that
the pairing is biologically correct.

**Vector mode.** Same statistic on the raw port values, `d_i = first_i - second_i`, with
`n` equal to the number of finite pairs; `n` is reported in the output so the degrees of
freedom are recoverable. `mean_diff` is `mean(d)` in the same first-minus-second
orientation. The p-value uses `n - 1` degrees of freedom.

**Assumptions.** Independent sample pairs, normally distributed differences (or large
`n`), and one measurement per feature per condition. Equal group sizes are enforced
because the implementation pairs by position; unequal sizes are rejected rather than
truncated. There is no Welch correction, no blocking factor, no repeated-measures
covariance, and no multiple-testing adjustment: the p-value column is per feature and the
caller must correct it (for example with `p_adjust`).

**Guards and effect on the result.** A feature whose SciPy call raises `ValueError`
(typically because a group is constant and SciPy's internal check fires) gets `NaN` for both
`t` and `p`, silently. Matrix `NaN` values are replaced by the column mean before the split,
so a missing measurement becomes the feature's average rather than a dropped pair. In
vector mode, fewer than two finite pairs is an error, and `n = 2` yields a t statistic with
one degree of freedom rather than `NaN`.

**What is deliberately not computed:** no confidence interval, no effect size (Cohen's
`d`), no FDR, no rank-based fallback, no test of variance equality.

## 6. Boundaries and failure modes

Preconditions:

| precondition | violated behaviour |
| --- | --- |
| exactly two input ports | `IndexError` when fewer reach `run()` |
| `group_label` set and present on the metadata | `KeyError` (not a `StepError`) |
| matrix mode: both inputs 2-D with the declared dims | `_matrix_common` `StepError` |
| matrix mode: exactly two groups | `StepError` |
| matrix mode: both groups the same size | `StepError` |
| vector mode: each port 1-D or single-column 2-D | `StepError` |
| vector mode: equal lengths and at least 2 finite pairs | `StepError` |
| SciPy importable | `ImportError`/`StepError`; the module imports SciPy at top level |

Verbatim errors:

| error message | cause | fix |
| --- | --- | --- |
| `ttest_paired needs exactly two groups` | metadata column has three or more levels | filter to two groups upstream |
| `ttest_paired requires equal paired group sizes` | unpaired design or missing samples in one group | drop incomplete pairs or use `limma_de` |
| `only 3 shared samples between data and metadata` | sample labels do not overlap enough (`_matrix_common.py:52`) | reconcile sample names |
| `group case has fewer than two samples` | group with one sample after filtering (`_matrix_common.py:62`) | fix the metadata |
| `expected a 2D form, got ndim=1` | matrix mode reached with a vector | use vector mode deliberately or reshape |
| `expected dims 'sample' and 'feature', got ('sample',)` | metadata form missing an axis | check the reader's declared dims |
| `ttest_paired: the two vectors carry 76 and 72 values; paired input requires equal lengths` | vector mode with misaligned lengths | align by label upstream |
| `ttest_paired: at least 2 paired finite values are required, got 1` | almost all values missing | lengthen or repair the vectors |
| `ttest_paired: input 1 must be a 1-D vector or a single column, got shape (76, 4)` | a multi-column form reached vector mode | project one column per port |
| `metadata: group column 'group' not found` | `group_label` names a column the metadata does not have | correct the spelling |
| `metadata: group column 'group' is not parallel to 'sample'` | group vector length differs from `sample_dim` | rebuild the metadata |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — matrix `NaN` values are imputed with the per-feature column mean before the paired test (`library/seed/src/task/step/steps/_matrix_common.py:23`), shrinking the variance and biasing `t`.
2. **SILENT** — pairing is by position within each group, never by sample label; two correctly shaped tables with shuffled sample order produce a valid-looking but meaningless test.
3. **SILENT** — a per-feature `ValueError` becomes `(NaN, NaN)` without a warning (`library/seed/src/task/step/steps/ttest_paired.py:77-78`), so a constant feature simply disappears from downstream filters.
4. **SILENT** — in vector mode `metric`-style options do not exist and the sign convention is first minus second; swapping the ports flips the sign of `t` and `mean_diff` while leaving a two-sided `p` unchanged.
5. **SILENT** — `alternative` values are not validated by the operator. SciPy raises `ValueError` for an unknown string and the per-feature handler turns it into `NaN` (`library/seed/src/task/step/steps/ttest_paired.py:72-78`), so a typo such as `two_sided` produces a complete `T`/`P` column of `NaN` with no error. The one-sided direction is also easy to invert by swapping the ports.

## 7. Complexity and resources

- Time: `O(F * n)` for `F` features and `n` paired samples, dominated by the per-feature
  SciPy call at `library/seed/src/task/step/steps/ttest_paired.py:70-76`; vector mode is
  a single `O(n)` call.
- Space: one dense `F x n` matrix plus a float32 `F x 2` result; matrix mode materialises
  the per-group blocks.
- Practical limits: tens of thousands of features are fine; the per-feature Python loop is
  the limiting factor, not memory.
- GPU: none.

## 8. Environment, dependencies, resources

- Environment `core`; full-memory mode; no CUDA, no downloads.
- Python dependency `scipy>=1.11` (declared at
  `library/seed/src/task/step/steps/ttest_paired.py:48`); NumPy is implicit.
- Environment check: `operon_workflow_check_environment` reports the resolved `core`
  environment; there is no prepare action specific to this operator.
- Degradation: without SciPy the step cannot import and fails before `run()`.

## 9. Recommended usage (verified recipes)

Canonical matrix-mode fragment (two independent groups with paired samples):

```yaml
sources:
  expr:
    reader: TxtReader
    path: input/expr.tsv
    dims: [feature, sample]
    labels: {feature: {sample: 0}, sample: builtin}
    location: {kind: local}
  meta:
    reader: TxtReader
    path: input/meta.tsv
    dims: [sample, group]
    labels: {sample: builtin}
    location: {kind: local}
steps:
  - name: ttest_paired
    inputs: [expr, meta]
    parameters_file: ttest_paired.TTestPairedStep.parameters.json
    params: {feature_dim: feature, sample_dim: sample, group_dim: sample, group_label: group, alternative: two-sided, output: paired}
  - name: export_results
    inputs: [paired]
    params: {filename: paired_t.tsv, format: tsv}
```

Verified vector-mode workaround: two single-column `TxtReader` outputs with matching shape
names, wired as `in-0`/`in-1`; the result is the 1-D `t, p, n, mean_diff` form and must be
exported with `format: npy`.

Proving job: `exec-c4cb71cbd22f469f93a0a2946bfa81e5`, T03 step s9 `ttest_paired`, recorded
successful in `docs/ops-sop/_generated/verified_usage.json`.

| do | don't |
| --- | --- |
| keep the two conditions in the same sample order | sort one side independently |
| verify `group_label` exists in the metadata | rely on the schema's missing `required` flag |
| use vector mode for a single pre/post pair of vectors | use vector mode when per-feature FDR is needed |
| export the matrix as TSV if `[feature, statistic]` is 2-D | assume the vector output can be written as CSV |

Reader before / exporter after: a delimited reader for the matrix and a metadata reader
with a group column; `export_results` afterwards with `tsv` for matrix mode and `npy` for
vector mode.

## 10. Pitfalls

1. **Symptom:** `KeyError: 'group_label'`.
   **Root cause:** direct dictionary access at
   `library/seed/src/task/step/steps/ttest_paired.py:63`; the schema does not mark it
   required.
   **Fix:** always set `group_label`.
2. **Symptom:** `ttest_paired requires equal paired group sizes`.
   **Root cause:** the test pairs by position within group
   (`library/seed/src/task/step/steps/ttest_paired.py:67-68`).
   **Fix:** drop incomplete pairs before the step.
3. **Symptom:** plausible `t` values but no significance anywhere.
   **Root cause:** mean imputation of missing values inflated the denominator, or the
   pairing is wrong.
   **Fix:** impute explicitly upstream and verify sample order.
4. **Symptom:** a `[76, 2]` matrix appears where a five-value summary was expected.
   **Root cause:** only one non-vector port, so matrix mode ran.
   **Fix:** wire two single-column ports.
5. **Symptom:** `ttest_paired: input 1 must be a 1-D vector or a single column, got shape (76, 4)`.
   **Root cause:** a four-column form reached vector mode
   (`library/seed/src/task/step/steps/ttest_paired.py:167-170`).
   **Fix:** project one column per port.
   **`zh:`** 双向量模式只接受一维或单列形式，多列输入要先投影。

## 11. Pre-submit checklist

- `operon_validate` passes with exactly two input ports.
- `group_label` present on the metadata and exactly two levels.
- Both groups have the same number of samples and the pairing order is documented.
- Expected matrix shape `[n_features, 2]`, labels `T` and `P`, dtype float32.
- Expected vector shape `[4]`, labels `t, p, n, mean_diff`.
- Sanity: `|t|` roughly equals `|mean_diff| / (sd/√n)`; `0 <= p <= 1`; `n` equals the
  finite pair count.
- Export matrix as `tsv`, vector as `npy`.

## 12. Evidence

- `exec-c4cb71cbd22f469f93a0a2946bfa81e5` — T03 step s9 `ttest_paired`, success in
  vector mode (two 1-D pLDDT profiles, paired by residue position). Workspace root
  `<workspace>/T03-AlphaFold2-pLDDT-confidence`; the record is
  `results/req-ac0bf17f8651bdb436d0112e/runs/20261127T130014-f11d8475244f/steps/01_ttest_paired.json`
  — 243 B, md5 `8d1bc393bea2777a0ea8ba8d43372508`: `n_pairs = 76`,
  `statistic = -32.203064623798404`, `p_value = 1.1562130512400424e-45`,
  `mean_diff = -46.695789889285436` (single-structure minus MSA pLDDT, per residue).
- The 1-D `statistic` output could not be exported as CSV (same constraint as §6), so the
  values above are the step record, not a table.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `ttest_paired`.

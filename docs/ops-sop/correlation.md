---
id: correlation
kind: operator
title: Correlation
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.correlation:CorrelationStep
category: 统计分析
env: core
verified_jobs: [exec-c4cb71cbd22f469f93a0a2946bfa81e5, exec-ae165b679107429a9140b0c921189df5]
verified_tasks: [T03, T04]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

# correlation — pairwise association between positions of one axis

## 0. Contract in one paragraph

`correlation` measures association between the `P` positions of one named axis. In
**matrix mode** (one input port) the named axis `dim` supplies the `P` positions, every
other axis is flattened into one observation vector per position, and the operator
returns a dense symmetric `P x P` float32 matrix with labels copied from the input on
both axes and diagonal exactly `1.0`. In **vector mode** (two input ports) each port must
be a 1-D form or an `n x 1` 2-D form, positions are matched by label when both sides carry
labels and by position otherwise, and the operator returns a 1-D `[metric]` form with
exactly `pearson_r, pearson_p, spearman_r, spearman_p, n`. The caller guarantees numeric
data, at least two positions on `dim`, and a declared `dim`; the operator does not compute
Kendall, cosine, Jaccard, or overlap in vector mode even if `metric` asks for them, and it
never computes p-values in matrix mode. Use `ttest_paired` when the question is a paired
mean difference rather than association, and `compare_groups` when the axis must be split
by a group label first.

## 1. Identity and provenance

- Kind `operator`, id `correlation`, version `1.0.0`, code sha
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- Entry point `src.task.step.steps.correlation:CorrelationStep`; declaring module
  `library/seed/src/task/step/steps/correlation.py` (446 lines).
- Documentation sidecar `correlation.CorrelationStep.md` (descriptor
  `documentation.status = generated`), parameter sidecar
  `correlation.parameters.json` (`library/seed/src/task/step/steps/correlation.py:75`).
- Shipped by the `operon-microbiome` library bundle (provider tag at
  `library/seed/src/task/step/steps/correlation.py:74`); protocol revision 3.7.
- Related operators: `ttest_paired` asks whether a paired difference is non-zero, not
  whether two positions co-vary; `compare_groups` splits samples by a metadata label
  before testing; `heatmap` is the natural consumer of this operator's square matrix.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[dim]`; `dim` is resolved from the parameter, so the axis name is data-dependent | optional; when present they are copied onto both output axes | dense numeric form | yes (matrix mode), or two ports (vector mode) | `correlation: expects one matrix input or two vectors, got {len(inputs)} inputs` |
| in-1 | `[dim]` for a second vector | optional; used for label intersection alignment | dense numeric 1-D or `n x 1` | only in vector mode | same arity message |
| out-0 | matrix mode `[dim, dim_b]`; vector mode `[metric]` | matrix: input labels on both axes; vector: fixed index map | dense float32 | — | — |

Vector-mode statistic index labels: `pearson_r` at 0, `pearson_p` at 1, `spearman_r` at 2,
`spearman_p` at 3, `n` at 4 (`library/seed/src/task/step/steps/correlation.py:271-283`).

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | readers or upstream steps | no (default `NaN`) | a value equal to the code is treated as missing; `NaN` uses `np.isnan`, any other code uses exact equality |
| `n_positions` | `correlation` export metadata | no | number of positions taken from `dim` |
| `mode` | `correlation`, vector mode | no | literal `"vectors"` |
| `alignment` | `correlation`, vector mode | no | `"labels"` or `"position"` |
| `aligned_labels` | `correlation`, vector mode | no | labels after intersection, in left-input order |
| `n_pairs` | `correlation`, vector mode | no | number of jointly finite pairs actually used |
| `representation` | `correlation`, vector mode | no | literal `"correlation"` |

Info keys read: only `missing_code`
(`library/seed/src/task/step/steps/correlation.py:169`). The operator writes no other
input metadata.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `dim` | string | none | any dimension name present on the input form | yes for matrix mode (not marked `required` in the schema) | selects the axis whose positions become the matrix axes | `correlation: 'dim' is required`; `correlation: dim '{dim}' not present. Available: {form.dims}` |
| `metric` | string | `pearson` | `pearson`, `spearman`, `kendall`, `cosine`, `jaccard`, `overlap` | no | chooses the pairwise estimator in matrix mode; ignored in vector mode | `correlation: metric must be one of ['pearson', 'spearman', 'kendall', 'cosine', 'jaccard', 'overlap'], got 'kendall_tau'` |
| `min_valid` | integer | `3` | `>= 2` | no | minimum number of jointly valid observations for a pair to receive a value | `correlation: min_valid must be >= 2, got {min_valid}` |
| `max_positions` | integer or null | `null` | `>= 1` when set | no | opt-in cap on `P` before the dense `P x P` matrix is allocated; `null` means no cap | `correlation: max_positions must be >= 1, got {max_positions}`; `correlation: dim '{dim}' has {n_positions} positions, which would produce a {n_positions}x{n_positions} dense matrix. Raise 'max_positions' explicitly if you need this.` |

### dim

Resolved once at `library/seed/src/task/step/steps/correlation.py:120`; the contract
declares it symbolically as `{'param': 'dim', 'default': None}`
(`library/seed/src/task/step/steps/correlation.py:89-94`). If a workflow omits it, the
engine cannot resolve the port shape and the contract check fails with
`correlation input 1 (<name>) contract: 需要维度 （待设置）` before `run()` is reached.
The operator's own `correlation: 'dim' is required` guard at
`library/seed/src/task/step/steps/correlation.py:128-129` only fires when a form arrives
without a resolvable axis.

### metric

Membership is checked against `_METRICS`
(`library/seed/src/task/step/steps/correlation.py:63-66`) at
`library/seed/src/task/step/steps/correlation.py:135-139`. In vector mode the parameter is
read at `library/seed/src/task/step/steps/correlation.py:121` but never referenced again;
the two-port output is always Pearson plus Spearman.

### min_valid

Counts observations where **both** positions are non-missing, not the number of positions
in the axis (`library/seed/src/task/step/steps/correlation.py:320-323`). A pair with fewer
jointly valid observations stays `NaN`.

### max_positions

The guard is conditional on the parameter being set
(`library/seed/src/task/step/steps/correlation.py:153-159`); with the default `null`
there is no cap and the full `P x P` matrix is always materialised. Set it explicitly for
axes with many thousands of positions.

## 4. Code logic (step by step)

1. Dispatch on port count: exactly two ports take the vector path, everything else takes
   the matrix path (`library/seed/src/task/step/steps/correlation.py:110-118`). Two ports
   therefore win over a matrix interpretation even when the caller intended matrix mode.
2. Resolve `dim`, `metric`, `min_valid`, `max_positions`, and the output name at
   `library/seed/src/task/step/steps/correlation.py:120-126`; the output name falls back
   to the step name and can be overridden by an `output` key even though `output` is not
   in the parameter schema.
3. Validate in a fixed order: `dim` presence, `dim` membership, metric membership,
   `min_valid`, `max_positions`, then the size guards
   (`library/seed/src/task/step/steps/correlation.py:128-164`).
4. Move `dim` to axis 0 and flatten every remaining axis into one observation vector per
   position: `flat = moved.reshape(n_positions, -1)`
   (`library/seed/src/task/step/steps/correlation.py:166-167`). For an input
   `[species, sample]` with `dim = sample`, each sample is described by its species
   profile.
5. Build the missing mask from `missing_code`
   (`library/seed/src/task/step/steps/correlation.py:169-174`): `NaN` codes use
   `np.isnan`, all other codes use equality, so a genuine zero can be declared missing.
6. Fill the matrix only for `j > i` and only when the pair has at least `min_valid`
   jointly valid observations, assigning both `[i, j]` and `[j, i]`
   (`library/seed/src/task/step/steps/correlation.py:311-335`).
7. Symmetrise with `0.5 * (corr + corr.T)` and force the diagonal to `1.0`
   (`library/seed/src/task/step/steps/correlation.py:181-183`). The diagonal is written
   unconditionally, including for constant, empty, or binarised vectors.
8. Emit the matrix with dims `[dim, f"{dim}_b"]`, labels copied from the input on both
   axes, dtype float32
   (`library/seed/src/task/step/steps/correlation.py:185-198`).
9. Vector path: read each port through `_numeric_vector`
   (`library/seed/src/task/step/steps/correlation.py:226-247`), which accepts 1-D forms
   and 2-D forms with one singleton axis and rejects everything else.
10. Align: start with positional alignment; if both sides carry label lists with at least
    two shared labels, subset both vectors to the intersection in left-input order and
    record `alignment = "labels"`
    (`library/seed/src/task/step/steps/correlation.py:239-247`).
11. Drop pairs where either side is non-finite, require at least two pairs, then compute
    both statistics only when there are at least three pairs and both vectors have
    non-zero range (`library/seed/src/task/step/steps/correlation.py:253-270`).
12. Emit the five-value 1-D form
    (`library/seed/src/task/step/steps/correlation.py:271-283`) and export pair counts and
    the alignment decision (`library/seed/src/task/step/steps/correlation.py:285-296`).

**Contract disagreement (first-class finding).** The descriptor declares one input with
symbolic dims and `inputs_arity: "*"`, but the implementation gives any two-port call a
completely different code path that ignores `metric`, `min_valid`, and `max_positions`
(`library/seed/src/task/step/steps/correlation.py:110-113`). The declared numeric output
with `info_open` hides the fact that vector mode never computes Kendall, cosine, Jaccard,
or overlap. Both behaviours are real; a workflow that needs those metrics must use matrix
mode with `dim` set to the axis of interest.

## 5. Mathematics

**Matrix mode.** Let position `i` have observation vector `x_i` over the flattened
remaining axes, and let `V_i` be the set of non-missing observation indices. For a pair
`(i, j)` with `n_ij = |V_i ∩ V_j| >= min_valid`, all statistics are computed on the
sub-vectors restricted to `V_i ∩ V_j`.

- **Pearson** (`metric = pearson`): with `x = x_i|V`, `y = x_j|V`, `x_c = x - mean(x)`,
  `y_c = y - mean(y)`,

  $$r = \frac{x_c \cdot y_c}{\lVert x_c \rVert \, \lVert y_c \rVert}.$$

  If either centred norm is below `1e-12` the value is `NaN`
  (`library/seed/src/task/step/steps/correlation.py:340-347`). This is a constant-vector
  guard, not an error.
- **Spearman** (`metric = spearman`): average ranks are computed by a stable argsort and
  equal-value runs receive the mean of their 1-based ranks
  (`library/seed/src/task/step/steps/correlation.py:389-406`); Pearson's formula is then
  applied to the ranks (`library/seed/src/task/step/steps/correlation.py:349-358`). Ties
  are handled by average ranking, so a fully tied vector has zero rank variance and
  yields `NaN`. The matrix-mode estimator has no p-value at all, so no tie-corrected
  variance approximation is involved.
- **Kendall** (`metric = kendall`): delegated to `scipy.stats.kendalltau`, i.e. tau-b,
  which is the tie-corrected concordance coefficient
  (`library/seed/src/task/step/steps/correlation.py:409-418`). For `n0 = n(n-1)/2`,
  `n1 = sum_t t(t-1)/2` over ties in `x`, `n2` the same over `y`,

  $$\tau_b = \frac{C - D}{\sqrt{(n_0 - n_1)(n_0 - n_2)}}.$$

  If SciPy cannot be imported the operator raises
  `correlation/kendall: scipy is required.` The p-value SciPy also returns is discarded. Vector mode has its own message: `correlation: scipy is required to correlate two vectors`.
- **Cosine** (`metric = cosine`): `x · y / (||x|| ||y||)` on the raw (uncentred) values,
  `NaN` when either norm is zero
  (`library/seed/src/task/step/steps/correlation.py:363-368`). Cosine is a similarity of
  magnitudes and is not invariant to a shift of the profile.
- **Jaccard** (`metric = jaccard`): both vectors are binarised at `> 0` before the pair
  loop (`library/seed/src/task/step/steps/correlation.py:315-329`); with `I = sum(x*y)`
  and `U = sum((x + y) > 0)`, the value is `I / U`, and `NaN` when `U = 0`
  (`library/seed/src/task/step/steps/correlation.py:370-375`). This measures shared
  presence, not abundance.
- **Overlap** (`metric = overlap`): same binarisation, `I / min(sum(x), sum(y))`, `NaN`
  when the smaller set is empty
  (`library/seed/src/task/step/steps/correlation.py:377-382`). Overlap is asymmetric in
  principle; the implementation divides by the smaller count, so it is symmetric by
  construction.

After filling, the matrix is symmetrised by averaging and the diagonal is set to `1.0`
(`library/seed/src/task/step/steps/correlation.py:181-183`); the values are cast to
float32 on output. The diagonal therefore claims perfect self-correlation even when the
off-diagonal entries are undefined.

**Vector mode.** With `n` jointly finite aligned pairs, Pearson's `r` is computed by
`scipy.stats.pearsonr` and Spearman's `rho` by `scipy.stats.spearmanr`
(`library/seed/src/task/step/steps/correlation.py:264-270`). The two-sided p-value of
Pearson's `r` under the null of no linear association is

$$t = r\sqrt{\frac{n-2}{1-r^{2}}}, \qquad p = 2\,\Pr(T_{n-2} \ge |t|),$$

with `n - 2` degrees of freedom. Spearman's p-value is SciPy's large-sample
approximation, also expressed as a t statistic with `n - 2` degrees of freedom; when
ranks are heavily tied (zero-inflated abundance, discrete scores) this approximation is
optimistic and the p-value should be read as indicative. For `n < 3`, or when either
vector has zero range, all four statistics are left `NaN` even though the pair count is
valid (`library/seed/src/task/step/steps/correlation.py:262-270`): two points always lie
on a line, so the correlation is not identified. `n` is still reported.

**Assumptions and interpretation.** Matrix-mode Pearson assumes roughly linear,
homoscedastic relationships and independent observations across the flattened axes;
Spearman only assumes monotonicity; Kendall is the most robust to ties and outliers but is
`O(n^2)` per pair in SciPy's implementation. Cosine and the two binary metrics change the
question from "co-vary" to "point in the same direction" and "co-occur". Microbiome
profiles are compositional, so raw Pearson/Spearman values are biased by the closure
constraint; the matrix mode is intended for descriptive ordination rather than
inference, which is why it computes no p-values.

**What is deliberately not computed:** no p-values or confidence intervals in matrix mode;
no Kendall, cosine, Jaccard, or overlap in vector mode; no partial correlation, no
distance transformation, no multiple-testing correction.

## 6. Boundaries and failure modes

Preconditions:

| precondition | violated behaviour |
| --- | --- |
| exactly one or two input ports | StepError with the arity message |
| `dim` declared on the workflow and present on the form | engine contract failure when unresolved; StepError when the name is absent |
| at least two positions on `dim` | StepError |
| numeric dtype | NumPy cast/aggregation error surfaces from `float64` conversion |
| vector ports are 1-D or single-column 2-D | StepError from `_numeric_vector` |
| aligned vectors have equal length, or share at least two labels | StepError |
| SciPy importable for `kendall` and for vector mode | StepError |

Verbatim errors:

| error message | cause | fix |
| --- | --- | --- |
| `correlation: expects one matrix input or two vectors, got 3 inputs` | more than two ports wired | wire exactly one or two |
| `correlation: 'dim' is required` | form reached `run()` with no `dim` parameter | set `dim` |
| `correlation: dim 'taxon' not present. Available: ('species', 'sample')` | wrong axis name | use one of the listed names |
| `correlation: metric must be one of ['pearson', 'spearman', 'kendall', 'cosine', 'jaccard', 'overlap'], got 'kendall_tau'` | misspelled metric | use an allowed value |
| `correlation: min_valid must be >= 2, got 1` | `min_valid` below 2 | raise it |
| `correlation: max_positions must be >= 1, got 0` | non-positive cap | use `null` or a positive integer |
| `correlation: dim 'sample' has 5000 positions, which would produce a 5000x5000 dense matrix. Raise 'max_positions' explicitly if you need this.` | cap set and exceeded | raise `max_positions` or reduce the axis |
| `correlation: dim 'sample' has only 1 position(s)` | degenerate axis | fix the input shape |
| `correlation: the two vectors carry 76 and 72 positions and share no usable labels; align them by position with equal lengths` | unequal vectors without shared labels | align by label or pad |
| `correlation: at least 2 paired finite values are required, got 1` | too few finite pairs | lengthen the vectors |
| `correlation: input 1 must be a 1-D vector or a single column, got shape (76, 4)` | two-column form in vector mode | project a single column first |
| `correlation/kendall: scipy is required.` | SciPy unavailable | install SciPy or use another metric |
| `correlation: no implementation for 'foo'` | defensive branch | report a bug; the enum check should have caught it |
| `correlation: scipy is required to correlate two vectors` | SciPy unavailable in vector mode | install SciPy |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — the diagonal is `1.0` even for zero-variance positions, empty valid sets, or binarised all-zero vectors (`library/seed/src/task/step/steps/correlation.py:182-183`). A downstream clustering that trusts the diagonal will treat a constant feature as perfectly self-similar.
2. **SILENT** — vector mode ignores `metric`: asking for `kendall` returns Pearson and Spearman columns with no warning (`library/seed/src/task/step/steps/correlation.py:110-113`).
3. **SILENT** — with exactly two finite pairs, vector mode returns `n = 2` and `NaN` for both correlations rather than an error (`library/seed/src/task/step/steps/correlation.py:262-270`).
4. **SILENT** — a `missing_code` other than `NaN` is matched by equality, so a legitimate `0` in a sparse matrix declared with `missing_code: 0` is removed from every pair.
5. **SILENT** — matrix values are stored as float32 (`library/seed/src/task/step/steps/correlation.py:193`), so near-singular pairs can differ in the last digits from a float64 recomputation.
6. **SILENT** — `min_valid` is a count of observations, not of positions; a `76 x 4` matrix with `dim` on the 76 side has 4 observations per position, so `min_valid = 20` yields an all-`NaN` matrix without complaint.

## 7. Complexity and resources

- Time, matrix mode: `O(P^2 * d)` pairwise operations for `P` positions and `d` flattened
  observations, dominated by the double loop at
  `library/seed/src/task/step/steps/correlation.py:311-335`; Kendall is `O(d log d)` inside
  SciPy but with a large constant.
- Space: two dense `P x P` float64 temporaries plus the float32 output; `P = 5000` is
  already 100 MB per copy, which is why `max_positions` exists.
- Time, vector mode: `O(n log n)` for ranking and `O(n)` for the products, plus SciPy's
  `kendalltau` if it were reachable (it is not).
- Materialisation: the full matrix is always built in memory; there is no streaming or
  sparse path. Practical limit is a few thousand positions on a workstation.

## 8. Environment, dependencies, resources

- Environment `core`; full-memory mode only; no CUDA, no declared downloads or resources.
- Requires NumPy and, for `kendall` or vector mode, SciPy. SciPy is imported lazily inside
  the branches (`library/seed/src/task/step/steps/correlation.py:409-418` and the vector
  path), so a Pearson-only matrix run succeeds without it.
- No environment preparation step is needed beyond the standard `core` environment.
- Degradation: without SciPy, `kendall` fails with the explicit message above; vector mode
  fails at the SciPy call rather than silently returning NaNs.

## 9. Recommended usage (verified recipes)

Matrix mode, the canonical microbiome shape (mirrors
`library/seed/routes/microbiome/task.yaml:179-185`):

```yaml
sources:
  samples_by_species:
    reader: CsvReader
    path: input/otu_rarefied.csv
    dims: [species, sample]
    labels: {species: {sample: 0}, sample: builtin}
    location: {kind: local}
steps:
  - name: correlation
    inputs: [samples_by_species]
    parameters_file: correlation.parameters.json
    params: {dim: sample, metric: spearman, min_valid: 20, output: sample_corr}
  - name: export_results
    inputs: [sample_corr]
    params: {filename: sample_correlation.npy, format: npy}
```

Vector mode, two single-column forms:

```yaml
steps:
  - name: correlation
    inputs: [plddt_vector, burial_vector]
    params: {metric: pearson, output: plddt_vs_burial}
  - name: export_results
    inputs: [plddt_vs_burial]
    params: {filename: plddt_vs_burial.npy, format: npy}
```

Proving jobs: `exec-c4cb71cbd22f469f93a0a2946bfa81e5` (T03 step s8) and
`exec-ae165b679107429a9140b0c921189df5` (T04 step s8, where a 72-residue PF00240 profile
was projected onto the 76-residue 1UBQ structure and correlated with burial). Both are
recorded as successful in `docs/ops-sop/_generated/verified_usage.json`.

| do | don't |
| --- | --- |
| set `dim` explicitly; the contract cannot infer it | rely on a default axis name — there is none |
| export the 1-D vector result as `.npy` | try CSV/TSV: `export_results: CSV/TSV requires two dimensions; use NPY or reshape explicitly` |
| set `min_valid` from the real joint coverage | set `min_valid` above the number of flattened observations |
| use matrix mode for Kendall/cosine/Jaccard/overlap | ask vector mode for those metrics |
| set `max_positions` when `P` is large | assume a default cap protects memory |

Reader before / exporter after: any reader that declares the chosen `dim` (for example a
`[species, sample]` CSV) works; the square output must go to `export_results` with
`format: npy` because a 1-D vector cannot be written as CSV/TSV.

## 10. Pitfalls

1. **Symptom:** `correlation input 1 (c_ubq_s) contract: 需要维度 （待设置）`.
   **Root cause:** `dim` is a symbolic contract parameter with no default
   (`library/seed/src/task/step/steps/correlation.py:89-94`).
   **Fix:** add `dim` to the step parameters.
2. **Symptom:** a `76 x 76` matrix appears when a five-number summary was expected.
   **Root cause:** one port wired to a two-axis form takes the matrix path
   (`library/seed/src/task/step/steps/correlation.py:110-113`).
   **Fix:** wire two single-column ports for vector mode.
3. **Symptom:** `export_results` rejects the vector output.
   **Root cause:** vector mode emits `[metric]`, one dimension
   (`library/seed/src/task/step/steps/correlation.py:271-275`).
   **Fix:** export `.npy`, or reshape explicitly before CSV.
4. **Symptom:** all off-diagonal values are `NaN` with `min_valid: 20`.
   **Root cause:** `min_valid` counts jointly valid observations, not positions, and a
   `[species, sample]` input has one observation per pair.
   **Fix:** lower `min_valid` or add observations on the flattened axes.
   **`zh:`** `min_valid` 统计的是共同有效观测数，不是位置数。
5. **Symptom:** `metric: jaccard` behaves like abundance-weighted similarity.
   **Root cause:** binarisation happens inside the pair loop
   (`library/seed/src/task/step/steps/correlation.py:315-329`).
   **Fix:** pre-threshold the matrix; the operator binarises at `> 0` only.
6. **Symptom:** a strong negative correlation and a strong positive one produce the same
   Jaccard/overlap value.
   **Root cause:** both metrics are presence/absence only
   (`library/seed/src/task/step/steps/correlation.py:370-382`).
   **Fix:** use Pearson/Spearman when direction matters.
7. **Symptom:** `correlation: input 1 must be a 1-D vector or a single column, got shape (76, 4)`.
   **Root cause:** a multi-column form reached vector mode.
   **Fix:** select one column upstream, or use matrix mode with `dim`.

## 11. Pre-submit checklist

- `operon_validate` passes; `operon_workflow_check_environment` reports `core` ready.
- One port (matrix mode) or exactly two ports (vector mode); no third port.
- `dim` present on the input form and set in the step parameters.
- Expected matrix shape `[P, P]` with `P` equal to the input's `dim` length, both axes
  labelled identically, diagonal `1.0`.
- Expected vector shape `[5]` with labels `pearson_r, pearson_p, spearman_r, spearman_p, n`.
- Sanity: every value in `[-1, 1]`; the matrix is symmetric; `n` equals the number of
  finite pairs after alignment.
- Export path ends in `.npy` for vector mode.

## 12. Evidence

- `exec-ae165b679107429a9140b0c921189df5` — T04 (protein-family conservation), step s8
  `correlation`, complete. Workspace root
  `<workspace>/T04-protein-family-conservation`:
  - `tables/table3_conservation_burial_per_residue.csv` — 7,604 B, md5
    `63733d37adbda85457cc1f1faa6d9993` (per-residue conservation and burial inputs;
    the projection keeps 72 of the 76 1UBQ residues).
  - `tables/table4_conservation_burial_correlation.csv` — 201 B, md5
    `468838a5c438f44e195fd541b82f4224`; recorded `pearson_r_sasa = -0.57516879`
    (p = `1.2606779e-07`), `spearman_r_sasa = -0.62337393` (p = `4.9610271e-09`),
    n = 72.
  - `figures/fig3_structure_conservation.png` — 397,143 B, md5
    `a6e58106b21320ae47a5f4d9be31bf08`.
- `exec-c4cb71cbd22f469f93a0a2946bfa81e5` — T03 (AlphaFold2 confidence), step s8
  `correlation`, success. Workspace root
  `<workspace>/T03-AlphaFold2-pLDDT-confidence`; two-port record
  `results/req-9a304921018652895d6ef5fc/runs/20261127T124442-bc797e104e6f/steps/13_correlation.json`
  — 292 B, md5 `f39e884fd32ccb06c01e686338e4f599`, `alignment: "labels"`,
  `pearson_r = -0.3012706095970391` (p = `0.008177854688016541`),
  `spearman_r = -0.19801086856638161` (p = `0.08641276456123922`), `n_pairs = 76`;
  the sibling `14_correlation.json` is 290 B, md5 `5184cdbe241286d6fca242c620fa567a`.
- The T04 job exported the 1-D `metric` vector as `.npy` (the CSV exporter refused it,
  §6); the T03 jobs died at the same export step, so their numbers above are read from
  the step records rather than from a table.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `correlation`.

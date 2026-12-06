---
id: limma_de
kind: operator
title: Moderated t differential analysis
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.limma_de:LimmaDeStep
category: Omics
env: core
verified_jobs: [exec-1ddcddfec6744f6984034fb14ae8fce3, exec-a8acf9cd75774b859236120ad8de79e1]
verified_tasks: [T05]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

# limma_de — two-group moderated t-test with empirical-Bayes variance shrinkage

## 0. Contract in one paragraph

`limma_de` compares two groups of samples feature by feature on a `[feature_dim, sample_dim]`
expression matrix plus a `[sample_dim, ...]` metadata form that carries a `group_label`
column, selecting samples whose group code equals `group_a` and `group_b` by string
comparison. It computes per-feature means, pooled residual variance with
`df_residual = n_a + n_b - 2`, optionally shrinks that variance with an empirical-Bayes
prior estimated from the collection of features (or a fixed `prior_df`), forms the
moderated t statistic, and returns a `[feature_dim, statistic]` table with labels `logFC`,
`mean_a`, `mean_b`, `t`, `P_VALUE`, `Q_VALUE`, `df_residual`, `df_prior`. The sign convention
is `logFC = mean_b - mean_a`, so a positive value means the feature is higher in group B.
The caller guarantees a numeric matrix, sample labels shared with the metadata, at least
two samples per selected group, and the biological meaning of "A" and "B"; the operator does
not fit covariates, blocks, weights, or contrasts, and does not verify that `group_a` and
`group_b` were not swapped.

## 1. Identity and provenance

- Kind `operator`, id `limma_de`, version `1.0.0`, code sha
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- Entry point `src.task.step.steps.limma_de:LimmaDeStep`; declaring module
  `library/seed/src/task/step/steps/limma_de.py` (191 lines).
- Documentation sidecar `limma_de.LimmaDeStep.md` (descriptor
  `documentation.status = generated`), parameter sidecar
  `limma_de.LimmaDeStep.parameters.json`
  (`library/seed/src/task/step/steps/limma_de.py:75`).
- Shipped by `operon-expression` (`library/seed/src/task/step/steps/limma_de.py:74`);
  NumPy and SciPy `special` are required, and `statsmodels` supplies the p-value
  adjustment (`library/seed/src/task/step/steps/_ext_common.py:36-48`).
- Related operators: `ttest_paired` is the unmoderated paired analogue; `p_adjust`
  can re-adjust the `P_VALUE` column with another method; `gsea` and `enrichment_plot`
  consume the output table directly; `ma_plot` and `volcano` plot it.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[feature_dim, sample_dim]`, 2-D numeric | feature names on `feature_dim`; sample names on `sample_dim` | dense numeric | yes | `values must be 2D, got ndim=1` or `values: dim 'protein' not in (...)` |
| in-1 | `[sample_dim]` (one axis) or `[sample_dim, group_dim]`, 2-D | a column named `group_label` on either axis | dense/categorical | yes | `metadata must be 2D, got ndim=...`; `metadata: dim 'sample' not in (...)` |
| out-0 | `[feature_dim, statistic]`, 2-D float32 | `logFC, mean_a, mean_b, t, P_VALUE, Q_VALUE, df_residual, df_prior` | dense numeric | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | readers (`CsvReader`, `TxtReader`, `GctReader`, ...) | no (the output sets `NaN`) | not interpreted by this operator: only genuine `NaN` is skipped by `nanmean`/`nanvar`, so a numeric sentinel is averaged as if it were data |
| `encoder` (label metadata) | readers that encode categories (`ClsReader`) | no | used by `group_values` to decode integer group codes back to level names before the string comparison |

Info keys read: `group_values` reads the `group_label` column from the metadata labels — on
`sample_dim` as a parallel vector or on the other axis as a column — and decodes a stored
encoder when present (`library/seed/src/task/step/steps/_ext_common.py:66-91`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `feature_dim` | string | `protein` | dimension present on in-0 | no | names the feature axis of the matrix and of the output | `values: dim 'protein' not in ('gene', 'sample')` |
| `sample_dim` | string | `sample` | dimension present on both inputs | no | names the shared sample axis used to reorder the matrix | `values: dim 'sample' not in (...)` / `metadata: dim 'sample' not in (...)` |
| `group_label` | string | none | column on in-1 | yes | selects the two-level grouping column | `metadata: group column 'group' not found` |
| `group_a` | string or number | none | a level of `group_label` | yes | reference/baseline group; `mean_a` | no dedicated message: a group with <2 samples gives `limma_de: each group needs at least two samples` |
| `group_b` | string or number | none | a level of `group_label` | yes | comparison group; `mean_b`, sign of `logFC` | same |
| `prior_df` | integer | none | `>= 0` | no | `0` disables moderation; a positive integer fixes the prior degrees of freedom; omitted triggers empirical-Bayes estimation | engine schema validation (`minimum: 0`) |
| `correction` | string | `fdr` | `fdr`, `bonferroni`, `holm`, `hommel`, `fdr_by` | no | method passed to `correct(...)` for `Q_VALUE` | `limma_de: unknown correction 'x'` |
| `output` | string | none | valid step name | no | output form name | engine duplicate-name error |

### group_a, group_b and the sign convention

Samples are selected with `str(group) == str(group_a)` and `str(group) == str(group_b)`
(`library/seed/src/task/step/steps/limma_de.py:138-139`), so `0` and `"0"` match, while
`1` and `"1.0"` do not. `logFC` is computed as `mb - ma`
(`library/seed/src/task/step/steps/limma_de.py:160`): **positive means higher in B**, negative
means higher in A. This is easy to invert by swapping `group_a` and `group_b`; the table
itself carries no record of which group is which beyond `mean_a`/`mean_b`.

### prior_df

Resolved at `library/seed/src/task/step/steps/limma_de.py:124` and dispatched at
`library/seed/src/task/step/steps/limma_de.py:149-152`. `None` (omitted) estimates the prior
from the data; `0` sets `df_prior = 0` and `s2_prior = median(s2)` so `s2_post = s2` and the
test reduces to the ordinary pooled two-sample t; a positive value fixes the prior degrees of
freedom and uses the median residual variance as `s2_prior`
(`library/seed/src/task/step/steps/limma_de.py:55-58`).

### correction

Mapped to `statsmodels.stats.multitest.multipletests` methods
`fdr -> fdr_bh`, `bonferroni`, `holm`, `hommel`, `fdr_by`
(`library/seed/src/task/step/steps/_ext_common.py:36-48`). Non-finite p-values stay `NaN` in
the adjusted column.

## 4. Code logic (step by step)

1. Read the five dimension/group parameters, with direct indexing for
   `group_label`, `group_a`, `group_b`
   (`library/seed/src/task/step/steps/limma_de.py:119-123`) — a missing required parameter
   raises `KeyError`.
2. Validate shapes and dimension names on both inputs with `require_dims`
   (`library/seed/src/task/step/steps/limma_de.py:127-128`), then reject unknown correction
   methods (`library/seed/src/task/step/steps/limma_de.py:129-130`).
3. Read metadata sample labels and group codes (`group_values`), read the matrix sample
   labels in axis order, and map metadata names into matrix columns
   (`library/seed/src/task/step/steps/limma_de.py:131-134`).
4. Reject the run if any metadata sample is absent from the matrix
   (`library/seed/src/task/step/steps/limma_de.py:135-137`).
5. Build the A and B column indices by string equality and require at least two samples in
   each (`library/seed/src/task/step/steps/limma_de.py:138-141`).
6. Reorder the matrix to `[feature, sample]`, take feature labels, and slice the two group
   blocks (`library/seed/src/task/step/steps/limma_de.py:142-144`).
7. Per feature, compute group means with `np.nanmean` and group variances with `np.nanvar(ddof=1)`,
   then the pooled variance with `df = n_a + n_b - 2`
   (`library/seed/src/task/step/steps/limma_de.py:145-148`).
8. Estimate or apply the prior (`_prior`), shrink the variance
   `s2_post = (d0*s0^2 + d*s^2)/(d0 + d)` and add the degrees of freedom
   `total_df = d + d0` only when `df_prior > 0`
   (`library/seed/src/task/step/steps/limma_de.py:149-158`).
9. Compute `se = sqrt(s2_post * (1/n_a + 1/n_b))`, `logFC = mean_b - mean_a`, the moderated
   `t`, the two-sided p-value on `total_df`, and the adjusted `Q_VALUE`
   (`library/seed/src/task/step/steps/limma_de.py:159-164`).
10. Stack the eight label columns, cast to float32, and emit the `[feature_dim, statistic]`
    form (`library/seed/src/task/step/steps/limma_de.py:165-172`).
11. Export a per-feature result list plus `n_a`, `n_b`, `df_residual`, `df_prior`,
    `s2_prior` and the count of features with `Q_VALUE < 0.05`
    (`library/seed/src/task/step/steps/limma_de.py:174-190`).

**Contract disagreement (first-class finding).** The descriptor calls this "moderated t
differential analysis", which suggests a full limma linear-model fit. The implementation is
not a design-matrix fit: it hard-codes a two-group comparison, computes the pooled variance
directly, and never builds contrasts, block factors, spot weights, or a
`duplicateCorrelation` term. The only empirical-Bayes element is the scalar prior on the
residual variance. A workflow that needs covariates or paired blocking must not use this
operator.

Second disagreement: the descriptor marks `group_a`/`group_b` as `[string, number]` and
`group_label,group_a,group_b` as required, but the code's error path for an unknown
`group_a` is not a curated message — the group simply selects zero samples and the run fails
with `limma_de: each group needs at least two samples`.

## 5. Mathematics

**Per-feature model.** For feature `g` and sample `i` in group `k in {A, B}`,

$$y_{gi} = \mu_{gk} + \varepsilon_{gi}, \qquad \varepsilon_{gi} \sim N(0, \sigma_g^2),$$

with a common variance across the two groups. The group means are
`\bar y_{gA}`, `\bar y_{gB}` (computed with `nanmean`), and the pooled residual variance is

$$s_g^2 = \frac{(n_A - 1)v_{gA} + (n_B - 1)v_{gB}}{n_A + n_B - 2}, \qquad
v_{gk} = \frac{1}{n_k - 1}\sum_{i \in k}(y_{gi} - \bar y_{gk})^2,$$

with residual degrees of freedom `d = n_A + n_B - 2`
(`library/seed/src/task/step/steps/limma_de.py:147-148`). The effect is
`\widehat{logFC}_g = \bar y_{gB} - \bar y_{gA}`
(`library/seed/src/task/step/steps/limma_de.py:160`). This is the ordinary two-sample t-test
computed per feature when no moderation is applied.

**Empirical-Bayes variance moderation.** When `prior_df` is omitted, `_prior` estimates a
prior from the empirical distribution of `log s_g^2` across features
(`library/seed/src/task/step/steps/limma_de.py:54-70`). Let `z_g = log s_g^2`,
`e = \psi(d/2) - \log(d/2)` (the mean of `log(chi^2_d/d)`), and
`\operatorname{Var}(z_g) = v_z` computed with `ddof=1`. Then

$$v_{\text{prior}} = v_z - \psi_1(d/2), \qquad d_0 = 2\,\psi_1^{-1}(v_{\text{prior}}),$$

where `\psi_1` is the trigamma function and `\psi_1^{-1}` is obtained by bisection on
`[1e-6, 1e6]` for 80 iterations (`library/seed/src/task/step/steps/limma_de.py:41-51`). The
prior variance is

$$s_0^2 = \exp\left(\overline{z} - \left[\psi(d_0/2) - \log(d_0/2)\right]\right),$$

so that `E[s_g^2] = s_0^2` under the prior. If `v_z <= \psi_1(d/2)` the between-feature
spread is no larger than the sampling noise; the code then sets `d_0 = 0` and keeps
`s_0^2 = exp(mean(z) - e)` (`library/seed/src/task/step/steps/limma_de.py:66-67`), which
disables moderation. With fewer than three finite positive variances the prior is also
disabled (`library/seed/src/task/step/steps/limma_de.py:59-61`).

**Moderated statistic.** With `d_0 > 0`,

$$\tilde s_g^2 = \frac{d_0 s_0^2 + d\, s_g^2}{d_0 + d}, \qquad
t_g = \frac{\widehat{logFC}_g}{\sqrt{\tilde s_g^2\left(\frac{1}{n_A} + \frac{1}{n_B}\right)}},$$

and the p-value is `2 * Pr(T_{d + d_0} >= |t_g|)`
(`library/seed/src/task/step/steps/limma_de.py:153-164`). The reported `df_residual` column is
`d`, the reported `df_prior` column is `d_0`; the p-value uses their sum. When moderation is
off, `t_g` is the pooled two-sample t and the p-value uses `d` only.

**Multiple testing.** `Q_VALUE = BH(P_VALUE)` by default, computed over all features
including those with `NaN` statistics (which stay `NaN`); `bonferroni`, `holm`, `hommel`
and `fdr_by` are available. The adjustment is over the full feature set, not over a
pre-filtered subset, so filtering features before this step changes the FDR.

**Assumptions and interpretation.** Normal residuals, equal variance between the two groups,
independent samples, and a variance prior that is shared across features. Moderation helps
when many features have small `n` and noisy variances; it shrinks large `s_g^2` downward and
small ones upward, so effect sizes stay the same but `t` and `p` change. `logFC` is on the
scale of the input matrix: if the input is `log2`, `logFC` is a log2 fold change; if the
input is linear, `logFC` is a difference of means.

**What is deliberately not computed:** no covariates, no paired/blocked design, no
`duplicateCorrelation`, no weights, no confidence intervals, no shrinkage of `logFC`
itself, no independent filtering, no fold-change threshold.

## 6. Boundaries and failure modes

Preconditions:

| precondition | violated behaviour |
| --- | --- |
| both inputs 2-D with declared dims | `StepError` from `require_dims` |
| a `group_label` column exists | `metadata: group column ... not found` |
| every metadata sample exists in the matrix | `StepError` with the missing count |
| at least two samples per selected group | `StepError` |
| `correction` in the five names | `StepError` |
| no NaN-only feature | feature keeps `NaN` t/p/q (no error) |
| numeric matrix | `float32` cast may raise or silently produce inf for huge values |

Verbatim errors:

| error message | cause | fix |
| --- | --- | --- |
| `limma_de: 48 metadata samples are absent from values` | metadata/label mismatch (the T05 `ClsReader` case: S1..S48 positions vs GCT sample names) | reconcile sample names or build a derived group table |
| `limma_de: each group needs at least two samples` | `group_a`/`group_b` misspelled, numeric-vs-string mismatch, or a group with one sample | inspect the distinct values of the group column |
| `limma_de: unknown correction 'bh'` | unsupported method name | use `fdr` |
| `values must be 2D, got ndim=1` | matrix wired as a vector | transpose/reshape upstream |
| `values: dim 'protein' not in ('gene', 'sample')` | wrong `feature_dim` | set the actual dimension name |
| `metadata: group column 'group' not found` | `group_label` absent from the metadata labels | add the column or fix the name |
| `metadata: group column 'group' is not parallel to 'sample'` | group vector length differs from the sample axis | rebuild the metadata |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — `NaN` matrix entries are dropped per group by `nanmean`/`nanvar`; if the
   two groups then have different effective sizes the variance is computed on fewer
   observations than `df_residual` claims, making `p` anti-conservative.
2. **SILENT** — extra matrix samples not present in metadata are ignored; the check is
   one-directional (`library/seed/src/task/step/steps/limma_de.py:135-137`).
3. **SILENT** — more than two groups in the metadata is not an error; only A and B are
   compared.
4. **SILENT** — swapping `group_a`/`group_b` flips the sign of `logFC` and swaps
   `mean_a`/`mean_b` with no warning.
5. **SILENT** — the `prior_df` estimate is data-driven and can be `0`, silently degenerating
   to the unmoderated t-test (`library/seed/src/task/step/steps/limma_de.py:66-67`).
6. **SILENT** — `Q_VALUE` is `NaN` whenever `P_VALUE` is `NaN`, and `Q_VALUE < 0.05` counts
   drop those features without reporting that they were untestable.

## 7. Complexity and resources

- Time: `O(F * n)` for `F` features and `n` samples, plus `O(F log F)` for the p-value
  adjustment; the empirical-Bayes step is `O(F)` with an 80-iteration bisection
  (`library/seed/src/task/step/steps/limma_de.py:68`).
- Space: the full `F x n` matrix is materialised plus an `F x 8` float32 output and a
  per-feature Python list in the export (`library/seed/src/task/step/steps/limma_de.py:180-186`),
  which is the memory peak for large `F`.
- Practical limits: 50k features x 100 samples is fine; the export list dominates for
  `F > 10^6`.
- GPU: none.

## 8. Environment, dependencies, resources

- Environment `core`; full-memory mode; no CUDA, no downloads.
- NumPy, SciPy (`special.digamma`, `special.polygamma`), and `statsmodels` for
  `multipletests`; all present in `core`.
- No prepare/repair step is operator-specific; `operon_workflow_check_environment`
  validates `core` after the graph is prepared.
- Degradation: without `statsmodels` the p-value adjustment import fails; without SciPy
  the prior estimation fails.

## 9. Recommended usage (verified recipes)

Canonical fragment (from `library/seed/routes/proteomics_limma/task.yaml`, parameters in
`library/seed/routes/proteomics_limma/parameters.json`):

```yaml
steps:
  - name: limma_de
    inputs: [normalized, meta]
    parameters_file: limma_de.LimmaDeStep.parameters.json
    params:
      feature_dim: protein
      sample_dim: sample
      group_label: group
      group_a: ctrl
      group_b: case
      prior_df: 0
      correction: fdr
      output: de_table
  - name: ma_plot
    inputs: [de_table]
    params: {dim: protein, stat_dim: statistic, lfc_label: logFC, p_label: P_VALUE,
             mean_a_label: mean_a, mean_b_label: mean_b, filename: ma.png}
```

Verified jobs: `exec-1ddcddfec6744f6984034fb14ae8fce3` (T05 step s6, three datasets
successful) and `exec-a8acf9cd75774b859236120ad8de79e1` (T05 extra; the `ClsReader` attempt
failed on sample-name mismatch and succeeded after building a derived group table).

| do | don't |
| --- | --- |
| state the direction of `group_a`/`group_b` in the report | infer significance direction from `logFC` sign alone |
| keep the matrix on a log scale and log2 fold changes | mix linear and log2 inputs across datasets |
| treat `prior_df: 0` as "ordinary t-test" | assume moderation always happens |
| adjust over the full feature set | pre-filter features and then interpret `Q_VALUE` |

Reader before / exporter after: any expression reader producing `[feature, sample]`
(`TxtReader`, `GctReader`, `CsvReader`) plus a metadata source with a group column; export
with `export_results` as TSV — the output is 2-D and CSV/TSV-safe.

## 10. Pitfalls

1. **Symptom:** `limma_de: 48 metadata samples are absent from values`.
   **Root cause:** the metadata names were generated independently of the matrix names
   (the T05 `ClsReader` positions `S1..S48` vs the GCT sample names).
   **Fix:** derive the group table from the matrix's own sample labels.
2. **Symptom:** all `logFC` signs look inverted.
   **Root cause:** `logFC = mean_b - mean_a`
   (`library/seed/src/task/step/steps/limma_de.py:160`).
   **Fix:** swap `group_a`/`group_b` or relabel A/B in the report.
3. **Symptom:** identical results with and without `prior_df`.
   **Root cause:** the estimated prior was `0` because the between-feature variance did not
   exceed trigamma noise.
   **Fix:** inspect `df_prior` in the export; it is reported per run.
4. **Symptom:** `limma_de: each group needs at least two samples`.
   **Root cause:** group codes compared as strings, e.g. `1` vs `"1.0"`.
   **Fix:** use exact level strings from the metadata.
5. **Symptom:** p-values much smaller than an equivalent `ttest_paired`.
   **Root cause:** variance moderation with `df_prior > 0` uses `d + d_0` degrees of freedom.
   **Fix:** compare `df_residual` and `df_prior`; use `prior_df: 0` for the unmoderated test.
   **`zh:`** 调节 t 检验的自由度是残差自由度加先验自由度，不能与普通 t 检验直接比 p 值。

## 11. Pre-submit checklist

- `operon_validate` passes; both inputs are 2-D with matching `sample_dim`.
- `group_label` exists; `group_a`/`group_b` match actual levels exactly.
- Expected output `[n_features, 8]` with labels
  `logFC, mean_a, mean_b, t, P_VALUE, Q_VALUE, df_residual, df_prior`.
- Sanity: `mean_b - mean_a == logFC`; `df_residual == n_a + n_b - 2`;
  `df_prior` is `0` or positive; `0 <= P_VALUE <= 1`; `Q_VALUE >= P_VALUE` for BH.
- Sanity check on a known marker: its `logFC` sign must match the documented direction.
- Export as TSV and confirm the eight columns survive.

## 12. Evidence

- `exec-1ddcddfec6744f6984034fb14ae8fce3` — T05 step s6 `limma_de`, success on three
  datasets (GSE10072 probes, GSE2034 probes, Golub genes).
- `exec-a8acf9cd75774b859236120ad8de79e1` — T05 extra: failed `ClsReader` alignment
  (`limma_de: 48 metadata samples are absent from values`), rerun after deriving the
  group table. No artifacts were kept for the failed attempt.
- Workspace root `<workspace>/T05-GEO-differential-expression`;
  engine exports under `results/req-*/results/artifacts/exports/<hash>/`:
  - `results/req-2e0f9802cf4f2e00f1ed6dc0/results/artifacts/exports/862d13d5c2384321ba44991104df84db/t05_de_gse10072.csv`
    — 3,183,342 B, md5 `38b237c1f7b74b32a5af1fb88ab6116f`; `n_a = 58`, `n_b = 49`,
    `df_residual = 105`, `significant = 10721` (Q < 0.05).
  - `results/req-00c3e46317047c35eeb8a30d/results/artifacts/exports/cbdd9ee32e2149e6af9f5e28a8b6bd0b/t05_de_gse2034.csv`
    — 3,120,213 B, md5 `9d25cf6faed5922b7113ed7b2f2d986a`; `n_a = 69`, `n_b = 217`,
    `df_residual = 284`, `significant = 5874`.
  - `results/req-c56c4aed39c2f5d3a4a6351f/results/artifacts/exports/6df1c7fe8581430bb5e6c1ee96e355fb/t05_de_golub_log2.csv`
    — 1,170,198 B, md5 `65c4acbb74b194f8a926a724f1ca3267`; `n_a = 24`, `n_b = 24`,
    `df_residual = 46`, `significant = 3882`.
  - Curated top-100 tables: `tables/table_gse10072_de_top100.csv` (11,175 B, md5
    `5f6c250c3f6b67311e3ce7c3cbe1dd02`), `tables/table_gse2034_de_top100.csv`
    (14,605 B, `54ccb4da44056c70ca148c28f7761cc0`), `tables/table_golub_de_top100.csv`
    (13,266 B, `38aed344d205f4bfae2c56a5cde3e98a`).
- All three records carry `df_prior = 2000000.0`, the ceiling of the trigamma-inverse
  bracket (§5): for these tables the empirical-Bayes shrinkage was effectively nil, so
  the moderated t is numerically close to the pooled-variance t.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `limma_de`.

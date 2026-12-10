---
id: ma_plot
kind: operator
title: MA plot
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.ma_plot:MaPlotStep
category: 可视化
env: core
verified_jobs: [exec-1ddcddfec6744f6984034fb14ae8fce3]
verified_tasks: [T05]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

# ma_plot — MA scatter of log fold change against mean expression

## 0. Contract in one paragraph

`ma_plot` takes one 2-D `[feature, statistic]` table — typically a differential-expression
result — and draws the log fold change (`lfc_label`, y) against
`A = log2((mean_a + mean_b)/2 + 1)` (`mean_a_label`, `mean_b_label`, x), colouring points by
`p_label < p_threshold`. All four labels are contract labels on the statistic axis and must
exist; the defaults (`log2FC`, `mean_a`, `mean_b`, `P`) do **not** match `limma_de`'s output
(`logFC`, `mean_a`, `mean_b`, `P_VALUE`), so a `limma_de` table needs the labels passed
explicitly. The operator writes a figure and a report dict, has no data output, and its
complementary-log `+1` is invisible in the descriptor and in the module docstring.

## 1. Identity and provenance

- Kind `operator`, id `ma_plot`, version `1.0.0`, code sha
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- Entry point `src.task.step.steps.ma_plot:MaPlotStep`; declaring module
  `library/seed/src/task/step/steps/ma_plot.py` (250 lines).
- Documentation sidecar `ma_plot.MaPlotStep.md` (descriptor
  `documentation.status = generated`), parameter sidecar `ma_plot.parameters.json`
  (`library/seed/src/task/step/steps/ma_plot.py:42`).
- Shipped by `operon-plots` (`library/seed/src/task/step/steps/ma_plot.py:41`); Matplotlib.
- Related operators: `limma_de` (usual source), `volcano` (same table, x = logFC, y =
  −log10 P), `heatmap`, and `export_results` for the numeric table itself.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[dim, stat_dim]`, 2-D numeric | feature names on `dim`; statistic labels on `stat_dim`, including `lfc_label`, `mean_a_label`, `mean_b_label`, `p_label` | dense numeric | yes | `ma_plot: dim 'gene' not present. Available: ('protein', 'statistic')` |
| out-0 | — | — | report only (no form) | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | readers/upstream | no | not interpreted: validity is decided by `np.isfinite` on the four columns |
| label maps | `limma_de` / readers | yes (feature names) | used for `significant_labels` and `annotated_labels`; a missing map yields positions instead of names |

Info keys read: label maps for `dim` and `stat_dim`. The four contract labels are resolved on
`stat_dim` and must exist; there is no positional fallback.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `dim` | string | `gene` | a dimension of the input | no | feature axis | `ma_plot: dim 'gene' not present. Available: (...)` |
| `stat_dim` | string | `statistic` | a dimension of the input | no | statistic axis | same message |
| `lfc_label` | string | `log2FC` | label on `stat_dim` | no (contract label) | y coordinates | `ma_plot: lfc_label='log2FC' not in dim 'statistic'. Available: [...]` |
| `mean_a_label` | string | `mean_a` | label on `stat_dim` | no (contract label) | part of x coordinates | same pattern |
| `mean_b_label` | string | `mean_b` | label on `stat_dim` | no (contract label) | part of x coordinates | same pattern |
| `p_label` | string | `P` | label on `stat_dim` | no (contract label) | colour threshold | same pattern |
| `filename` | string | none | image name inside `figures/` | **yes** | output file | `ma_plot: 'filename' is required` |
| `title` | string | none | any | no | figure title | — |
| `xlabel` | string | `log2 mean` | any | no | x-axis label | — |
| `ylabel` | string | `lfc_label` value | any | no | y-axis label | — |
| `p_threshold` | number | `0.05` | `0 < p <= 1` | no | significance colour cut | `ma_plot: p_threshold must be in (0, 1], got 0.0` |
| `point_size` | number | `8` | `>= 1` | no | marker area | engine schema validation |
| `alpha` | number | `0.7` | `[0, 1]` | no | marker opacity | engine schema validation |
| `label_top` | integer | `0` | `>= 0` | no | annotate the N smallest-p points | engine schema validation |
| `figure_width_mm` | number | none | `> 0` | no | width override | `Figure dimensions and DPI must be positive` |
| `figure_height_mm` | number | none | `> 0` | no | height override | same |
| `figure_dpi` | integer | `300` | `>= 72` | no | resolution | same |
| `figure_font_size` | number | `8` | `> 0` | no | base font size | — |

### filename

Mandatory (`library/seed/src/task/step/steps/ma_plot.py:98-99`); passed to `save_figure`,
which requires a relative image path under `figures/` and writes the requested format plus
`png`, `pdf`, `svg` (`library/seed/src/task/step/steps/_plot_helpers.py:54-91`).

### lfc_label, mean_a_label, mean_b_label, p_label

The four labels are checked one by one; the first missing one raises
`ma_plot: {name}='{label}' not in dim '{stat_dim}'. Available: {sorted(stat_labels)}`
(`library/seed/src/task/step/steps/ma_plot.py:119-129`). Because `limma_de` emits `logFC` and
`P_VALUE`, a wired `limma_de → ma_plot` needs
`{lfc_label: logFC, mean_a_label: mean_a, mean_b_label: mean_b, p_label: P_VALUE}`.
The trajectory-verified T05 job used exactly that set.

### label_top

Annotates the `label_top` points with the smallest p-value
(`library/seed/src/task/step/steps/ma_plot.py:196-207`), not the largest |logFC|; labels come
from the feature label map and overlap when points are dense.

## 4. Code logic (step by step)

1. Import Matplotlib, call `setup_style(ctx)`, and read the eighteen parameters with their
   defaults (`library/seed/src/task/step/steps/ma_plot.py:78-96`); `ylabel` defaults to
   whatever `lfc_label` is.
2. Guard `filename` and `p_threshold` (`library/seed/src/task/step/steps/ma_plot.py:98-104`).
3. Require 2-D and both dimension names (`library/seed/src/task/step/steps/ma_plot.py:105-114`),
   then all four statistic labels (`library/seed/src/task/step/steps/ma_plot.py:119-129`).
4. Extract the four columns in that order and map features to names
   (`library/seed/src/task/step/steps/ma_plot.py:131-148`).
5. Compute `A` under `np.errstate` and assemble the validity mask
   (`library/seed/src/task/step/steps/ma_plot.py:150-159`).
6. Fail when nothing is plottable; otherwise split significant vs not at
   `p < p_threshold` (`library/seed/src/task/step/steps/ma_plot.py:160-173`).
7. Scatter non-significant in grey (`#BFBFBF`) and significant in red (`#D62728`), draw the
   `M = 0` line, optionally annotate the smallest-p points, set labels/title/legend, and save
   (`library/seed/src/task/step/steps/ma_plot.py:178-215`).
8. Export counts, the significant feature names and the annotated names, register the figure
   in `ctx.metadata`, and print a summary
   (`library/seed/src/task/step/steps/ma_plot.py:217-248`).

**Contract disagreement (first-class finding).** The module docstring
(`library/seed/src/task/step/steps/ma_plot.py:4-5`) and the descriptor prose describe the x
axis as `(mean_a + mean_b)/2`; the code computes
`a = np.log2((mean_a + mean_b) / 2.0 + 1.0)`
(`library/seed/src/task/step/steps/ma_plot.py:150-151`). The `+1` compresses low-expression
points toward zero and is not exposed as a parameter. A second disagreement: the descriptor
defaults for `lfc_label`/`p_label` (`log2FC`, `P`) do not match the labels emitted by the
sibling `limma_de` operator, so the defaults only work with an upstream that uses those exact
names.

## 5. Mathematics

With per-feature group means `\bar x_a, \bar x_b` and log fold change `M` taken **directly**
from the table (the operator never recomputes it):

$$A_i = \log_2\!\left(\frac{\bar x_{a,i} + \bar x_{b,i}}{2} + 1\right), \qquad M_i = \mathrm{lfc}_i,$$

and a point is drawn when `A`, `M` and `p` are finite and `0 < p <= 1`
(`library/seed/src/task/step/steps/ma_plot.py:153-159`). Points are split by
`p_i < p_{\text{threshold}}` (`library/seed/src/task/step/steps/ma_plot.py:173`); the
comparison is strict, so `p = 0.05` is **not** significant at the default threshold.

**Scale note.** If the upstream means are already `log2` values (GSE10072 in T05 is log2),
then `A` is `log2((log2 x_a + log2 x_b)/2 + 1)`, not a mean expression on the log scale —
the `+1` makes the coordinate monotone but not equal to the usual MA-plot `A`. With linear
means, `A` approximates `log2(mean)` for means well above 1 and shrinks toward 0 below it.

**Sign convention.** `M = logFC = mean_b - mean_a` in `limma_de`, so positive `M` means
higher in group **B**. The operator adds no direction logic; the y axis inherits the upstream
convention. Labels and colours never test `|M|`, so a significant but tiny fold change is red.

**Assumptions.** Independent features, p-values that are comparable across rows, and means on
a common scale. The plot is descriptive: it performs no multiple-testing correction, no
thresholding on `|M|`, no shrinkage, and no density estimation. Overplotting is controlled
only by `alpha` and `point_size`.

**What is deliberately not computed:** no `M`/`A` recomputation from raw counts, no
`-log10(p)` axis, no significance-count test, no loess fit, no confidence bands, no
per-group variance.

## 6. Boundaries and failure modes

Preconditions:

| precondition | violated behaviour |
| --- | --- |
| `filename` given | `StepError` |
| `0 < p_threshold <= 1` | `StepError` |
| input 2-D | `StepError` |
| `dim` and `stat_dim` exist | `StepError` |
| all four labels exist on `stat_dim` | `StepError` listing available labels |
| at least one finite `(A, M, p)` point | `StepError` |
| `filename` inside `figures/` with an image suffix | `ValueError` from `save_figure` |

Verbatim errors:

| error message | cause | fix |
| --- | --- | --- |
| `ma_plot: 'filename' is required` | missing output name | pass `filename: ma.png` |
| `ma_plot: p_threshold must be in (0, 1], got 0.0` | zero threshold | use `0.05` or similar |
| `ma_plot: input must be 2D, got ndim=1` | vector wired in | use the DE table |
| `ma_plot: dim 'gene' not present. Available: ('protein', 'statistic')` | wrong feature dim | set `dim: protein` |
| `ma_plot: lfc_label='log2FC' not in dim 'statistic'. Available: ['P_VALUE', 'Q_VALUE', 'logFC', 'mean_a', 'mean_b', 't']` | default label vs `limma_de` output | `lfc_label: logFC` |
| `ma_plot: p_label='P' not in dim 'statistic'. Available: [...]` | same | `p_label: P_VALUE` |
| `ma_plot: no finite points in (x=log2 mean, y=logFC, p=P_VALUE)` | all rows masked | fix upstream NaNs |
| `Figure filename must be an image/PDF inside the figures directory` | absolute/odd suffix | relative `.png` |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — `+1` inside the log means `A` is not the plain mean-expression coordinate;
   plots from linear and log2 inputs are not comparable.
2. **SILENT** — the sign of `M` follows upstream (`limma_de`: B − A); a table with the
   opposite convention produces a vertically mirrored plot with no warning.
3. **SILENT** — `p = 0` is accepted and counted as significant, while `p > 1` rows are dropped
   by the validity mask rather than reported.
4. **SILENT** — significance ignores `|M|`; with a large `n`, tiny fold changes dominate the
   red set and the plot is visually misleading about biological relevance.
5. **SILENT** — `label_top` annotates by smallest p, not by largest effect; overlapping labels
   are not displaced.

## 7. Complexity and resources

- Time: `O(n)` for the validity mask and the two scatters over `n` features, plus `O(n log n)`
  for the optional top-p annotation sort (`library/seed/src/task/step/steps/ma_plot.py:196`).
- Space: the four extracted columns and a boolean mask; Matplotlib holds the rendered figure.
- Practical limits: tens of thousands of points render acceptably; above that, reduce
  `point_size`, raise `alpha`, or pre-filter; `label_top` above ~20 labels overlaps.
- GPU: none.

## 8. Environment, dependencies, resources

- Environment `core`; full-memory mode; no CUDA, no downloads.
- Matplotlib with the Agg backend, NumPy; `setup_style`/`save_figure` from
  `library/seed/src/task/step/steps/_plot_helpers.py`.
- No operator-specific prepare step; `operon_workflow_check_environment` validates `core`.
- Degradation: without Matplotlib the run fails at import; a missing `filename` fails before
  any drawing.

## 9. Recommended usage (verified recipes)

Canonical fragment (from `library/seed/routes/proteomics_limma/task.yaml`):

```yaml
steps:
  - name: limma_de
    inputs: [normalized, meta]
    params: {feature_dim: protein, sample_dim: sample, group_label: group,
             group_a: ctrl, group_b: case, prior_df: 0, correction: fdr, output: de}
  - name: ma_plot
    inputs: [de]
    params: {dim: protein, stat_dim: statistic, lfc_label: logFC,
             mean_a_label: mean_a, mean_b_label: mean_b, p_label: P_VALUE,
             filename: ma.png, xlabel: log2 mean, p_threshold: 0.05,
             point_size: 8, alpha: 0.7, label_top: 0, figure_dpi: 300,
             figure_font_size: 8}
```

Verified job: `exec-1ddcddfec6744f6984034fb14ae8fce3` (T05 s8, ok).

| do | don't |
| --- | --- |
| pass all four labels for a `limma_de` table | rely on `log2FC`/`P` defaults |
| read the y sign from the upstream convention | assume positive means group A |
| combine with a `|M|` filter in the table | read red points as biologically important |
| keep `filename` relative to `figures/` | use an absolute path |
| state whether means are linear or log2 | interpret `A` as absolute expression |

Reader before / exporter after: the table comes from `limma_de`; there is no data output, so
export the DE table separately with `export_results` if the numbers must be archived.

## 10. Pitfalls

1. **Symptom:** `ma_plot: lfc_label='log2FC' not in dim 'statistic'`.
   **Root cause:** defaults vs `limma_de` labels (`logFC`)
   (`library/seed/src/task/step/steps/ma_plot.py:119-129`).
   **Fix:** set all four labels explicitly.
2. **Symptom:** `ma_plot: 'filename' is required`.
   **Root cause:** mandatory output name (`library/seed/src/task/step/steps/ma_plot.py:98-99`).
   **Fix:** pass `filename: ma.png`.
3. **Symptom:** x positions look compressed near zero.
   **Root cause:** `+1` pseudocount inside `log2`
   (`library/seed/src/task/step/steps/ma_plot.py:151`).
   **Fix:** document the scale; if a true log-mean is needed, precompute `A` and plot it with a
   generic scatter operator.
4. **Symptom:** every point is red.
   **Root cause:** `p_threshold` too high, or the `p_label` column is not a p-value.
   **Fix:** check the column and lower the threshold.
5. **Symptom:** labels overlap into an unreadable blob.
   **Root cause:** `label_top` points chosen by smallest p, no repel
   (`library/seed/src/task/step/steps/ma_plot.py:196-207`).
   **Fix:** use `label_top: 0`–`10`, or annotate a curated gene list separately.
   **`zh:`** 默认标签不匹配 limma_de 的 logFC/P_VALUE，必须显式传入。

## 11. Pre-submit checklist

- `operon_validate` passes; input 2-D with `dim` and `stat_dim` present.
- All four labels exist; for `limma_de`: `logFC, mean_a, mean_b, P_VALUE`.
- Expected report fields: `n_total >= n_valid = n_significant + n_ns`, plus
  `significant_labels`, `annotated_labels`.
- Sanity: `n_valid` equals the number of finite rows; `M = 0` line present; red count matches
  `p < p_threshold`.
- `filename` relative and image-suffixed; `p_threshold` in `(0, 1]`.
- Record whether upstream means are linear or log2.

## 12. Evidence

- `exec-1ddcddfec6744f6984034fb14ae8fce3` — T05 step s8 `ma_plot`, ok, on the
  `limma_de` table with `lfc_label: "logFC"`, `p_label: "P_VALUE"`,
  `mean_a_label: "mean_a"`, `mean_b_label: "mean_b"`, `p_threshold: 0.05`.
- Workspace root `<workspace>/T05-GEO-differential-expression`:
  - `figures/fig5_ma_gse10072.png` — 1,039,229 B, md5
    `e46f7f6a346222ce6cd35588f7da83ff` (byte-identical to the engine
    `results/req-2e0f9802cf4f2e00f1ed6dc0/results/figures/t05_ma_gse10072.png`).
  - `figures/fig6_ma_gse2034_log2.png` — 452,432 B, md5
    `100d3c9544d6e61aa9f1bd743bced634` (engine `t05_ma_gse2034_log2.png`, same md5).
  - `figures/fig7_ma_golub_log2.png` — 657,035 B, md5
    `c27971d28969d63f9f2a2599f999505d` (engine `t05_ma_golub_log2.png`, same md5).
- Recorded counts: GSE10072 `n_total = 22283`, `n_valid = 21096`,
  `n_significant = 10371`, `n_ns = 10725`; GSE2034 (log2) `n_total = 22283`,
  `n_valid = 22279`, `n_significant = 4855`; Golub (log2) `n_total = 9020`,
  `n_valid = 7905`, `n_significant = 4370`.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `ma_plot`.

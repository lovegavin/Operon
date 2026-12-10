---
id: heatmap
kind: operator
title: Heatmap
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.heatmap:HeatmapStep
category: 可视化
env: core
verified_jobs: [exec-1ddcddfec6744f6984034fb14ae8fce3]
verified_tasks: [T05]
verified_verdict: full
sop_version: 1
updated: 2026-11-29
---

# heatmap — matrix heatmap with row selection and average-linkage ordering

## 0. Contract in one paragraph

`heatmap` renders one 2-D numeric matrix (`[dim, other_dim]`, typically `[feature, sample]`):
it selects rows (top-N by variance, an explicit label list, or all), optionally z-scores rows
or columns, orders rows and columns by hierarchical clustering, and draws the matrix with
`imshow`, colour limits at the 2%/98% quantiles, and a colourbar. It writes an image under
`figures/` and a report dict; it has no data output, does not draw a dendrogram, does not
cluster with anything but average linkage/euclidean distance, and its z-score uses the
population standard deviation (`ddof = 0`). The caller must provide the matrix in the intended
orientation and know whether the values are already normalised or log-transformed.

## 1. Identity and provenance

- Kind `operator`, id `heatmap`, version `1.0.0`, code sha
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- Entry point `src.task.step.steps.heatmap:HeatmapStep`; declaring module
  `library/seed/src/task/step/steps/heatmap.py` (322 lines).
- Documentation sidecar `heatmap.HeatmapStep.md` (descriptor
  `documentation.status = generated`), parameter sidecar `heatmap.parameters.json`
  (`library/seed/src/task/step/steps/heatmap.py:54`).
- Shipped by `operon-plots` (`library/seed/src/task/step/steps/heatmap.py:53`); Matplotlib,
  NumPy and SciPy (`scipy.cluster.hierarchy.linkage`, `leaves_list`).
- Related operators: `clustering` (dendrogram/ordering only), `pca` (sample-level structure),
  `limma_de` (source of a top-gene list for `select: label`), `log_transform`/normalisation
  operators that must run before a variance-based selection means anything.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[dim, other_dim]`, 2-D numeric | feature names on `dim`; sample names on `other_dim` | dense numeric | yes | `heatmap: input must be 2D, got ndim=1` |
| out-0 | — | — | report only (no form) | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | readers/upstream | no | **not** interpreted: only genuine `NaN` is treated as missing (for colour) and imputed to `0` for clustering |
| label maps | readers/upstream | yes | feature/sample names for tick labels and for `select: label`; a missing map raises `KeyError` |

Info keys read: `form.labels[dim]` and `form.labels[other_dim]`, both accessed directly
(`library/seed/src/task/step/steps/heatmap.py:152-153`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `dim` | string | `feature` | dimension of the input | no | row axis (features) | `heatmap: dim 'protein' not present. Available: ('gene', 'sample')` |
| `other_dim` | string | `sample` | dimension of the input | no | column axis (samples) | same with `other_dim` |
| `select` | string | `variance` | `variance`, `label`, `all` | no | row selection mode | `heatmap: select must be 'variance', 'label' or 'all', got 'top'` |
| `labels` | array of strings | none | labels on `dim` | only for `select: label` | explicit row list | `heatmap: select='label' requires 'labels'` |
| `standardize` | string | `none` | `none`, `row`, `col` | no | z-score direction | `heatmap: standardize must be 'row', 'col' or 'none', got 'z'` |
| `filename` | string | none | image name inside `figures/` | **yes** | output file | `heatmap: 'filename' is required` |
| `title` | string | none | any | no | figure title | — |
| `cmap` | string | `RdBu_r` | any Matplotlib colormap | no | colour map | `ValueError` from Matplotlib for unknown names |
| `nan_color` | string | `#DDDDDD` | any colour | no | colour for non-finite cells | Matplotlib colour parsing |
| `figsize` | object/array | none | `[width, height]` in inches | no | figure size override | `ValueError` if not unpackable |
| `top_n` | integer | `50` | `>= 1` | no | rows kept in `variance` mode | `heatmap: top_n must be >= 1, got 0` |
| `cluster_rows` | boolean | `true` | `true`/`false` | no | order rows by clustering | — |
| `cluster_cols` | boolean | `true` | `true`/`false` | no | order columns by clustering | — |
| `show_row_labels` | boolean | `false` | `true`/`false` | no | draw row tick labels | — |
| `show_col_labels` | boolean | `true` | `true`/`false` | no | draw column tick labels | — |
| `figure_width_mm` | number | none | `> 0` | no | width override | `Figure dimensions and DPI must be positive` |
| `figure_height_mm` | number | none | `> 0` | no | height override | same |
| `figure_dpi` | integer | `300` | `>= 72` | no | resolution | same |
| `figure_font_size` | number | `8` | `> 0` | no | base font size | — |

### select

`variance` keeps the `top_n` rows with the largest `nanvar(row)`; `label` keeps the rows in the
order given by `labels`; `all` keeps everything
(`library/seed/src/task/step/steps/heatmap.py:164-182`). In `variance` mode the sort is
`np.argsort(var)[::-1]`, so ties are broken by descending row index (the reverse of a stable
descending sort). `top_n` is ignored outside `variance` mode and reported as `None`.

### standardize

`row` computes `(x - nanmean_row) / nanstd_row` with `ddof = 0`; `col` does the same along
columns; standard deviations below `1e-12` are replaced by `1.0`
(`library/seed/src/task/step/steps/heatmap.py:191-203`). Constant rows therefore become exact
zeros rather than `NaN`.

### cluster_rows, cluster_cols

Hierarchical clustering with `scipy.cluster.hierarchy.linkage(..., method="average")` and the
SciPy default euclidean metric; Non-finite entries are replaced by `0.0` before the distance
computation, while the displayed matrix keeps `NaN` and paints it `nan_color`
(`library/seed/src/task/step/steps/heatmap.py:310-322`). No dendrogram is drawn and no
distance metric or linkage method can be selected.

## 4. Code logic (step by step)

1. Import Matplotlib, call `setup_style(ctx)`, and read the twenty parameters with defaults
   (`library/seed/src/task/step/steps/heatmap.py:86-109`).
2. Validate `filename`, 2-D input, both dimension names, `dim != other_dim`, `select`,
   `standardize`, the `labels` requirement and `top_n`
   (`library/seed/src/task/step/steps/heatmap.py:111-144`).
3. Orient the matrix to `[dim, other_dim]` with `moveaxis`, cast to float64, and build
   position→name maps (`library/seed/src/task/step/steps/heatmap.py:146-162`).
4. Select rows by variance, label list or all, then subset the matrix and names
   (`library/seed/src/task/step/steps/heatmap.py:164-189`).
5. Standardise rows or columns if requested
   (`library/seed/src/task/step/steps/heatmap.py:191-203`).
6. Compute row and column orders by average-linkage clustering unless disabled, and permute
   the matrix and the names (`library/seed/src/task/step/steps/heatmap.py:205-216`).
7. Require at least one finite value, then set colour limits at the 2% and 98% quantiles (with
   min/max and ±0.5 fallbacks for degenerate ranges)
   (`library/seed/src/task/step/steps/heatmap.py:218-229`).
8. Copy the colormap and set its bad colour to `nan_color`; compute an automatic figure size
   when `figsize` is absent; draw with `imshow(aspect="auto", interpolation="nearest")`;
   configure ticks, axis labels, title and colourbar
   (`library/seed/src/task/step/steps/heatmap.py:231-270`).
9. Save through `save_figure`, export the summary (including the post-clustering row/column
   order), register metadata, and print
   (`library/seed/src/task/step/steps/heatmap.py:272-304`).

**Contract disagreement (first-class finding).** The descriptor offers `figsize`
(`type: [object, array]`) but no shape/units, while the code unpacks it directly into
`plt.subplots(figsize=tuple(figsize))` (inches) and otherwise derives an automatic size from
the matrix shape (`library/seed/src/task/step/steps/heatmap.py:234-239`). The descriptor also
exposes no way to choose the clustering metric or linkage, although both affect the visible
order; the operator silently uses `average` + euclidean.

## 5. Mathematics

**Row score used for selection.**

$$\mathrm{var}_i = \frac{1}{m}\sum_{j=1}^{m}(x_{ij} - \bar x_i)^2 \quad (\text{NaN-aware, population form}),$$

and rows are ordered by `var` descending, keeping `top_n`
(`library/seed/src/task/step/steps/heatmap.py:165-170`). This is an unscaled variance: a row
on a larger numeric scale wins regardless of biological variability, which is why variance
selection is normally applied to a normalised/log matrix.

**Standardisation.**

$$z_{ij} = \frac{x_{ij} - \bar x_i}{s_i}, \qquad s_i = \sqrt{\frac{1}{m}\sum_j (x_{ij} - \bar x_i)^2}
\quad (ddof = 0),$$

with `s_i` replaced by `1` when `s_i <= 1e-12`; `standardize: col` applies the analogous
formula per column. Row z-scoring makes the colourbar read `"{dim} z-score"`; the column
variant reads `"{other_dim} z-score"`; no standardisation reads `"value"`
(`library/seed/src/task/step/steps/heatmap.py:264-270`).

**Ordering.** For a distance matrix `D` between rows, average linkage merges clusters `A, B`
at distance

$$d(A,B) = \frac{1}{|A|\,|B|}\sum_{a \in A}\sum_{b \in B} d(a,b),$$

using euclidean distances on the (NaN→0) standardised matrix; the display order is
`leaves_list(linkage(...))`. Columns are clustered on the transposed matrix. The ordering is
deterministic given the matrix, but it is **not** a stable ordering of similar rows: average
linkage can rotate branches, so two nearly identical matrices can display in different orders.

**Colour limits.** `vmin`/`vmax` are the 2% and 98% sample quantiles of all finite values
(`np.quantile`, linear interpolation); values outside are clipped by Matplotlib saturation, so
a few extreme cells do not wash out the rest. When the quantiles coincide, the min/max are
used, and when those coincide the limits become `min-0.5`/`max+0.5`
(`library/seed/src/task/step/steps/heatmap.py:224-229`).

**Interpretation.** The figure shows relative pattern, not absolute abundance unless
`standardize: none` and the input is already on a comparable scale. Colour saturation hides
outliers by design. Clustering is a display ordering only; it performs no statistical test and
no cluster-count selection.

**What is deliberately not computed:** no dendrogram, no silhouette/gap statistic, no
correlation distance, no Ward/complete linkage, no row/column annotation tracks, no
double-centering, no winsorisation.

## 6. Boundaries and failure modes

Preconditions:

| precondition | violated behaviour |
| --- | --- |
| `filename` given | `StepError` |
| input 2-D | `StepError` |
| `dim` and `other_dim` present and distinct | `StepError` |
| `select`/`standardize` in their enums | `StepError` |
| `labels` given for `select: label`, all present on `dim` | `StepError` listing up to five missing labels |
| at least one finite value after selection/standardisation | `StepError` |
| `filename` inside `figures/` with an image suffix | `ValueError` from `save_figure` |

Verbatim errors:

| error message | cause | fix |
| --- | --- | --- |
| `heatmap: 'filename' is required` | missing output name | pass `filename: heatmap.png` |
| `heatmap: input must be 2D, got ndim=1` | vector wired in | use the matrix |
| `heatmap: dim 'protein' not present. Available: ('gene', 'sample')` | wrong dimension name | set `dim`/`other_dim` |
| `heatmap: dim and other_dim are both 'sample'` | same axis twice | fix the pair |
| `heatmap: select must be 'variance', 'label' or 'all', got 'top'` | typo | use the enum |
| `heatmap: standardize must be 'row', 'col' or 'none', got 'z'` | typo | use the enum |
| `heatmap: select='label' requires 'labels'` | missing list | pass `labels` |
| `heatmap: labels not found in dim 'feature': ['GENE_X']` | label not on the axis | fix spelling/namespace |
| `heatmap: top_n must be >= 1, got 0` | invalid `top_n` | use `>= 1` |
| `heatmap: selected matrix is empty` | selection produced no rows | fix `labels` |
| `heatmap: no finite values in the selected matrix` | all `NaN` | fix upstream data |
| `Figure filename must be an image/PDF inside the figures directory` | absolute/odd suffix | relative `.png` |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — `missing_code` sentinels (e.g. `-999`) are not masked; they enter variance,
   z-scores and clustering as real values.
2. **SILENT** — clustering imputes `NaN` to `0.0` for distances while displaying it grey; a
   mostly-missing row still influences the order.
3. **SILENT** — variance selection is scale-dependent; without prior normalisation it selects
   high-intensity rows rather than high-variability rows.
4. **SILENT** — `ddof = 0` z-scores differ from the `ddof = 1` convention used by
   `limma_de`/`nanvar(ddof=1)` by a factor `sqrt((m-1)/m)`.
5. **SILENT** — colour limits at 2%/98% quantiles saturate the most extreme cells, so two
   matrices with different outliers look similarly scaled at the centre.
6. **SILENT** — `top_n` ties in variance are broken by descending row index, not by name.

## 7. Complexity and resources

- Time: `O(nm)` for selection/standardisation, `O(n^2 m)` and `O(m^2 n)` for the two distance
  matrices plus linkage, where `n` rows and `m` columns
  (`library/seed/src/task/step/steps/heatmap.py:209-212,310-322`). With `n = 2000` and
  `m = 100` the row distance matrix is the bottleneck.
- Space: the dense matrix plus two `float64` distance matrices; clustering is the memory peak.
- Practical limits: keep rows in the tens-to-low-hundreds (`top_n: 50` default) and columns in
  the low hundreds; thousands of samples make the column linkage slow and the image unreadable.
- GPU: none.

## 8. Environment, dependencies, resources

- Environment `core`; full-memory mode; no CUDA, no downloads.
- Matplotlib (Agg), NumPy, SciPy (`scipy.cluster.hierarchy`); `setup_style`/`save_figure` from
  `library/seed/src/task/step/steps/_plot_helpers.py`.
- No operator-specific prepare step; `operon_workflow_check_environment` validates `core`.
- Degradation: without SciPy the clustering branch fails at import; with
  `cluster_rows: false`/`cluster_cols: false` the operator still renders.

## 9. Recommended usage (verified recipes)

Canonical fragment (from `library/seed/routes/rnaseq_de/task.yaml:113-123`):

```yaml
steps:
  - name: log_transform
    inputs: [counts_cpm]
    params: {base: 2, pseudocount: 1, output: counts_log}
  - name: heatmap
    inputs: [counts_log]
    params: {dim: gene, other_dim: sample, select: variance, top_n: 50,
             standardize: row, cluster_rows: true, cluster_cols: true,
             filename: top50_heatmap.png}
```

For a curated gene list use `select: label` with `labels: [GENE1, GENE2, ...]`, and keep
`standardize: row` for expression data. Verified job:
`exec-1ddcddfec6744f6984034fb14ae8fce3` (T05 s9, ok).

| do | don't |
| --- | --- |
| normalise/log before variance selection | select top-variance genes on raw counts |
| use row z-scores for expression patterns | compare colour intensity across figures with different `vmin/vmax` |
| use `select: label` for a curated panel | hope `top_n` recovers a specific gene |
| mask sentinels to `NaN` upstream | rely on `missing_code` being honoured |
| treat the order as descriptive | infer clusters or significance from the picture |

Reader before / exporter after: a matrix reader (`TsvReader`/`TxtReader`/`GctReader`) or
`log_transform`; there is no data output, so archive the selected matrix separately with
`export_results` and the ordering in the run report (`row_order`, `col_order`).

## 10. Pitfalls

1. **Symptom:** the heatmap is a single saturated colour.
   **Root cause:** extreme outliers plus 2%/98% quantile limits
   (`library/seed/src/task/step/steps/heatmap.py:224-225`), or a sentinel value treated as data.
   **Fix:** mask sentinels, standardise rows, or pre-clip the matrix.
2. **Symptom:** `heatmap: labels not found in dim 'feature': [...]`.
   **Root cause:** identifiers differ from the matrix's labels
   (`library/seed/src/task/step/steps/heatmap.py:171-177`).
   **Fix:** match the namespace or use `select: variance`.
3. **Symptom:** the row order changes between runs of the same data.
   **Root cause:** average-linkage branch rotation, not randomness
   (`library/seed/src/task/step/steps/heatmap.py:310-322`).
   **Fix:** fix the input matrix/standardisation; treat order as descriptive.
4. **Symptom:** all-zero rows after `standardize: row`.
   **Root cause:** constant rows have `sd = 0`, replaced by `1`
   (`library/seed/src/task/step/steps/heatmap.py:196`).
   **Fix:** filter constant features first.
5. **Symptom:** clustering looks driven by missing values.
   **Root cause:** `NaN → 0.0` before `linkage`
   (`library/seed/src/task/step/steps/heatmap.py:318`).
   **Fix:** filter rows/columns with too many missing values, or disable clustering.
   **`zh:`** 聚类只用平均连接+欧氏距离，图上不画树状图；行 z-score 用总体标准差。

## 11. Pre-submit checklist

- `operon_validate` passes; input 2-D with `dim` and `other_dim` distinct and present.
- `filename` given and relative; `select`/`standardize` valid; `labels` present for
  `select: label`.
- Expected report fields: `n_rows`, `n_cols`, `row_order`, `col_order`, `vmin`, `vmax`,
  `top_n` (`null` outside variance mode).
- Sanity: `n_rows <= top_n` in variance mode; `vmin < vmax`; colourbar label matches the
  standardisation; scale of the input known (normalised/log or not).
- Decide whether clustering is meaningful with the amount of missing data.
- Archive `row_order`/`col_order` with the figure.

## 12. Evidence

- `exec-1ddcddfec6744f6984034fb14ae8fce3` — T05 step s9 `heatmap`, ok: top-50
  variance features, row standardisation, both dendrograms ordered by average linkage.
- Workspace root `<workspace>/T05-GEO-differential-expression`:
  - `figures/fig2_heatmap_lung_top50.png` — 273,713 B, md5
    `0620d3bbed5076954c8b88f6e18a7e7d` (byte-identical to the engine
    `results/req-2e0f9802cf4f2e00f1ed6dc0/results/figures/t05_heatmap_lung.png`);
    `n_rows = 50`, `n_cols = 107`, `vmin = -1.6800903372651477`,
    `vmax = 1.7552937034176432`.
  - `figures/fig3_heatmap_brca_log2.png` — 102,131 B, md5
    `88addb8586c660c4a652e74f5ef16613`; `n_cols = 286`, `vmin = -1.795077677404492`,
    `vmax = 2.105693615720482`.
  - `figures/fig4_heatmap_golub_log2.png` — 132,183 B, md5
    `aaa1fa82b858b6e2e66f3c7660e898fc`; `n_cols = 48`, `vmin = -2.1344179913708503`,
    `vmax = 1.4673329790037042`.
- All three records use `select = "variance"`, `top_n = 50`, `standardize = "row"`,
  `cluster_rows = true`, `cluster_cols = true`; their `n_rows = 50` confirms the
  variance selection ran before clustering.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `heatmap`.

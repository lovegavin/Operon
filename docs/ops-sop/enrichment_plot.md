---
id: enrichment_plot
kind: operator
title: enrichment_plot
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.enrichment_plot:EnrichmentPlotStep
category: visualization
env: core
verified_jobs: [exec-3ebdbcd33f6f478ab996e46633e8b96d]
verified_tasks: [T05]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

# enrichment_plot — horizontal −log10(Q) bar chart of an enrichment table

## 0. Contract in one paragraph

`enrichment_plot` takes one 2-D table of enrichment results whose rows are gene sets (or any
terms) and whose columns are statistics on a `statistic`-named axis, keeps the `top_n` rows
with the smallest `Q_VALUE`, and draws horizontal bars of length
`-log10(clip(Q, 1e-300, 1))`, coloured by the `n_hit` (or `size_column`) value. It writes a
figure under `figures/` and returns a report dict; it does **not** produce a data form, does
not recompute enrichment, does not sort by effect size, and does not know what `Q_VALUE`
means. The caller must supply a table that already has the requested columns on the
statistic axis (for `gsea` output that is `Q_VALUE` and `set_size`, not `n_hit`), and must
accept that identical Q values produce identical bars.

## 1. Identity and provenance

- Kind `operator`, id `enrichment_plot`, version `1.0.0`, code sha
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- Entry point `src.task.step.steps.enrichment_plot:EnrichmentPlotStep`; declaring module
  `library/seed/src/task/step/steps/enrichment_plot.py` (210 lines).
- Documentation sidecar `enrichment_plot.EnrichmentPlotStep.md` (descriptor
  `documentation.status = generated`), parameter sidecar
  `enrichment_plot.parameters.json`
  (`library/seed/src/task/step/steps/enrichment_plot.py:40`).
- Shipped by `operon-core`
  (`library/seed/src/task/step/steps/enrichment_plot.py:39`); Matplotlib only.
- Related operators: `gsea` (source table; its `set_size` column must be mapped to
  `size_column`), `heatmap`/`ma_plot` for other views, `export_results` for the underlying
  table, and `volcano` if the goal is a per-gene view rather than a per-set view.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | any 2-D `[term_dim, statistic_dim]`, numeric | term labels on `term_dim`; statistic labels on `statistic_dim` | dense numeric | yes | `enrichment_plot: input must be 2D, got ndim=1` |
| out-0 | — | — | report only (no form) | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `encoder` / label maps | readers and upstream operators | no | used only to turn integer positions back into term names (`pos_to_term`); a missing label map fails with `KeyError` |
| `missing_code` | readers | no | not consulted: only `np.isfinite(Q)` decides which rows are plottable |

Info keys read: label maps for `term_dim`; `Q_VALUE` non-finite rows are plotted nowhere but
are replaced by `1.0` for ordering, so they land at the end of the ranking rather than being
dropped.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `term_dim` | string | none | a dimension of the input | no (inferred if exactly one non-statistic dim) | names the row/term axis | `enrichment_plot: cannot infer term_dim from (...); specify 'term_dim'` |
| `statistic_dim` | string | `statistic` | a dimension of the input | no | names the column axis | `enrichment_plot: statistic_dim 'stat' not in (...)` |
| `q_column` | string | `Q_VALUE` | label on `statistic_dim` | no | column used for bar length | `enrichment_plot: column 'Q_VALUE' not in statistic labels [...]` |
| `size_column` | string | `n_hit` | label on `statistic_dim` | no | column used for bar colour | same message with `'n_hit'` |
| `top_n` | integer | `20` | `>= 1` | no | number of bars kept (smallest Q first) | `enrichment_plot: top_n must be >= 1, got 0` |
| `filename` | string | `enrichment.png` | image file name inside `figures/` | no | output name; formats `.png/.pdf/.svg/...` | `Figure filename must be an image/PDF inside the figures directory` |
| `title` | string | none | any | no | axes title | — |
| `figure_width_mm` | number | none | `> 0` mm | no | figure width override | `Figure dimensions and DPI must be positive` |
| `figure_height_mm` | number | none | `> 0` mm | no | figure height override | same |
| `figure_dpi` | integer | `300` | `>= 72` | no | raster resolution | same |
| `figure_font_size` | number | `8` | `> 0` | no | base font size (`setup_style`) | — |

### term_dim

`ctx.step_params.get("term_dim")` is `None` by default
(`library/seed/src/task/step/steps/enrichment_plot.py:72`). When unset, the operator takes the
dimensions other than `statistic_dim`; exactly one is required, otherwise it fails with
`enrichment_plot: cannot infer term_dim from (...); specify 'term_dim'`
(`library/seed/src/task/step/steps/enrichment_plot.py:89-96`). Set it explicitly for any table
with more than two dims.

### q_column, size_column

Both are checked against `form.labels[statistic_dim]`
(`library/seed/src/task/step/steps/enrichment_plot.py:103-109`). The T05 `gsea` output has
`ES, NES, P_VALUE, Q_VALUE, set_size, n_permutations` — there is **no** `n_hit`, so either pass
`size_column: set_size` or use another table with an `n_hit` column. This is the most common
failure for this operator.

### top_n

Rows are ordered by raw `Q_VALUE` ascending with a stable sort, then truncated to `top_n`
(`library/seed/src/task/step/steps/enrichment_plot.py:136-137`). The sort key is Q, not NES,
not ES, and not the absolute effect. Because `gsea` floors p-values at `1/(n_perm+1)`, several
leading sets can share the same Q, and their relative order is then merely the input row order.

## 4. Code logic (step by step)

1. Read the parameters with their defaults
   (`library/seed/src/task/step/steps/enrichment_plot.py:71-77`).
2. Require a 2-D form and resolve `statistic_dim`, then `term_dim` (explicit or inferred)
   (`library/seed/src/task/step/steps/enrichment_plot.py:79-101`).
3. Verify that both requested columns exist on the statistic axis
   (`library/seed/src/task/step/steps/enrichment_plot.py:103-109`) and that `top_n >= 1`
   (`library/seed/src/task/step/steps/enrichment_plot.py:111-114`).
4. Orient the table so rows are terms: transpose only when `term_dim` is not the first
   dimension (`library/seed/src/task/step/steps/enrichment_plot.py:116-119`).
5. Extract `Q` and sizes, map row positions back to term names, and require at least one
   finite Q (`library/seed/src/task/step/steps/enrichment_plot.py:121-132`).
6. Replace non-finite Q with `1.0` for ordering, sort ascending and keep `top_n`
   (`library/seed/src/task/step/steps/enrichment_plot.py:134-141`).
7. Compute `-log10(clip(Q, 1e-300, 1))` (`library/seed/src/task/step/steps/enrichment_plot.py:143`).
8. Normalise the kept sizes into `[0, 1]` (or `[0, 1]` fallback when all equal), colour with
   `viridis`, draw `barh`, invert the y axis so the smallest Q is on top, label the x axis
   `-log10(Q)`, add a size colourbar, and save through `save_figure`
   (`library/seed/src/task/step/steps/enrichment_plot.py:145-179`).
9. Export the plotted rows (`term`, `Q_VALUE`, `neg_log10_Q`, size) and the run metadata
   (`library/seed/src/task/step/steps/enrichment_plot.py:181-198`), then print a summary
   (`library/seed/src/task/step/steps/enrichment_plot.py:204-207`).

**Contract disagreement (first-class finding).** The descriptor declares
`output: {'mode': 'report'}` and `outputs: []`, so nothing can be wired downstream; the
figures are the only product. The default `size_column` is `n_hit`, which is the vocabulary of
an over-representation table, while the sibling `gsea` emits `set_size`; the two operators do
not agree on a column name, and the mismatch is a runtime `StepError`, not a schema error.

## 5. Mathematics

**Bar length.** For kept row `i`:

$$\ell_i = -\log_{10}\big(\min(\max(Q_i, 10^{-300}), 1)\big).$$

`Q_i = 1` gives `0`; `Q_i = 0` is clipped to `1e-300` and gives `300`; both ends are clipped,
so a negative `Q` also becomes `1e-300` (length 300) and `Q > 1` becomes `1.0` (length 0). No
`-log10(P)` variant, no effect-size scaling and no confidence interval are computed.

**Row selection.** `kept = argsort(Q)[:top_n]` with a stable sort, so the selected set is the
`top_n` smallest Q values and the display order is that ascending order. Non-finite Q is
treated as `1.0` for ordering only; such a row is still passed to `-log10` and becomes `NaN`
in `plotted_terms`, where the bar is simply invisible.

**Colour.** The kept sizes are min-max normalised,
`s'_i = (s_i - min s)/(max s - min s)`, with the degenerate case `min = max` mapped to
`Normalize(0, 1)`; the colour is `viridis(s'_i)` and the colourbar label is `size_column`.
Colour therefore encodes only relative size within the plotted top-N, not an absolute count.

**Interpretation.** A longer bar means a smaller Q (stronger adjusted significance), not a
larger effect. Because Q depends on the number of tested sets and on the permutation floor,
bar lengths are comparable only within the same run. Ties in Q produce identical bars; the
vertical order within a tie block is input order, which is why the checker T05 evidence
reports several leading pathways at `Q ≈ 0.00172` and recommends ordering by NES before
plotting.

**What is deliberately not computed:** no enrichment statistic, no p-value, no FDR, no
leading edge, no set-size correction, no ordering by NES/ES, no faceting by collection.

## 6. Boundaries and failure modes

Preconditions:

| precondition | violated behaviour |
| --- | --- |
| one 2-D input | `StepError` |
| `statistic_dim` exists | `StepError` listing dims |
| `term_dim` resolvable | `StepError` |
| `q_column` and `size_column` exist on the statistic axis | `StepError` listing labels |
| at least one finite Q | `StepError` |
| `filename` inside `figures/` with an image suffix | `ValueError` from the helper |
| positive figure dimensions/DPI | `ValueError` from the helper |

Verbatim errors:

| error message | cause | fix |
| --- | --- | --- |
| `enrichment_plot: column 'n_hit' not in statistic labels ['ES', 'NES', 'P_VALUE', 'Q_VALUE', 'n_permutations', 'set_size']` | default `size_column` on a `gsea` table | `size_column: set_size` |
| `enrichment_plot: column 'Q_VALUE' not in statistic labels [...]` | Q column renamed upstream | pass the real label |
| `enrichment_plot: cannot infer term_dim from ('gene_set', 'statistic'); specify 'term_dim'` | more than two dims | set `term_dim` |
| `enrichment_plot: term_dim 'pathway' not in ('gene_set', 'statistic')` | typo in the dimension | use an existing dim |
| `enrichment_plot: input must be 2D, got ndim=3` | tensor input | reduce to a table |
| `enrichment_plot: no finite Q values to plot` | all Q `NaN` | fix the upstream table |
| `enrichment_plot: top_n must be >= 1, got 0` | invalid `top_n` | use `>= 1` |
| `Figure filename must be an image/PDF inside the figures directory` | absolute path or `.txt` suffix | relative path with `.png` |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — a `Q_VALUE` column that is actually a raw p-value is plotted as if adjusted;
   the operator cannot tell the difference.
2. **SILENT** — tied Q values give identical bars and an arbitrary within-tie order.
3. **SILENT** — `Q = 0` and any negative Q are clipped to `1e-300` and drawn with length 300,
   which compresses every other bar visually; `Q > 1` is clipped to 1 and drawn at length 0.
4. **SILENT** — non-finite Q rows are assigned `1.0` for ordering, so a broken row can still
   consume a `top_n` slot and appear as an invisible bar.
5. **SILENT** — colour is min-max normalised within the plotted subset, so the same `n_hit`
   looks different in two figures with different top-N sets.

## 7. Complexity and resources

- Time: `O(m log m)` for the Q sort over `m` terms plus `O(top_n)` plotting; independent of
  the number of genes behind the enrichment.
- Space: the full 2-D input and the kept arrays; the figure is rendered in memory.
- Practical limits: `top_n` above ~50 makes the default `(8, height)` figure tall
  (`height = max(3.0, 0.4 * n + 1.0)`); long term names are not wrapped and are clipped.
- GPU: none. Rendering is Agg/Matplotlib, `save_figure` writes the requested format plus
  `png`, `pdf` and `svg` and a `.figure.json` manifest
  (`library/seed/src/task/step/steps/_plot_helpers.py:60-91`).

## 8. Environment, dependencies, resources

- Environment `core`; full-memory mode; no CUDA, no downloads.
- Matplotlib (Agg backend forced), NumPy; `setup_style`/`save_figure` from
  `library/seed/src/task/step/steps/_plot_helpers.py`.
- Output directory `figures/` inside the run directory; dejavu/arial font fallback is set by
  `setup_style`.
- No operator-specific prepare step; `operon_workflow_check_environment` validates `core`.
- Degradation: without Matplotlib the run fails at import; an out-of-tree `filename`
  (`../x.png`) is rejected by the helper.

## 9. Recommended usage (verified recipes)

Canonical fragment (from `library/seed/routes/rnaseq_de_enrichment/task.yaml`):

```yaml
steps:
  - name: gsea
    inputs: [de, sets]
    params: {rank_label: log2FC, n_permutations: 200, min_set_size: 3,
             max_set_size: 20, seed: 7, weight: 1.0, correction: fdr, output: gsea}
  - name: enrichment_plot
    inputs: [gsea]
    params: {term_dim: gene_set, statistic_dim: statistic, q_column: Q_VALUE,
             size_column: set_size, filename: gsea.png, top_n: 20,
             figure_dpi: 300, figure_font_size: 8}
```

Verified job: `exec-3ebdbcd33f6f478ab996e46633e8b96d` (T05 extra, ok).

| do | don't |
| --- | --- |
| map `size_column` to the real column (`set_size` for `gsea`) | assume `n_hit` exists |
| sort the table by NES before plotting if order matters | read the y order as effect size |
| treat bar length as `-log10(Q)` | label the axis as `-log10(P)` or as NES |
| keep `Q_VALUE` genuinely adjusted | feed raw p-values and call them Q |
| use `top_n` around 20–30 | plot 200 terms into a fixed-width figure |

Reader before / exporter after: the input normally comes from `gsea` (or an over-representation
table). There is no data output to export — the deliverable is the figure plus the run report;
export the input table with `export_results` if the numbers must be archived.

## 10. Pitfalls

1. **Symptom:** `enrichment_plot: column 'n_hit' not in statistic labels [...]`.
   **Root cause:** default `size_column` vs `gsea`'s `set_size`
   (`library/seed/src/task/step/steps/enrichment_plot.py:74,103-109`).
   **Fix:** `size_column: set_size`.
2. **Symptom:** several top bars have exactly the same length.
   **Root cause:** permutation floor in `gsea` plus BH step-up; Q ties
   (`library/seed/src/task/step/steps/enrichment_plot.py:136-137`).
   **Fix:** plot NES yourself or sort the input by NES and pass a table with NES on the x
   axis through a generic plotting path.
3. **Symptom:** the y-axis order looks alphabetical.
   **Root cause:** identical Q values → stable sort keeps input row order; the operator never
   sorts by name, but a name-sorted input produces a name-ordered tie block.
   **Fix:** pre-sort by NES/ES.
4. **Symptom:** a term with a tiny Q is missing from the plot.
   **Root cause:** more than `top_n` sets with smaller Q, or its Q is `NaN` and was ordered as
   `1.0`.
   **Fix:** raise `top_n`, fix the upstream Q.
5. **Symptom:** `Figure filename must be an image/PDF inside the figures directory`.
   **Root cause:** absolute path or non-image suffix
   (`library/seed/src/task/step/steps/_plot_helpers.py:54-57`).
   **Fix:** pass a bare file name such as `gsea.png`.
   **`zh:`** 条形长度是 −log10(Q)，Q 相同则长度相同，顺序没有意义。

## 11. Pre-submit checklist

- `operon_validate` passes; input is 2-D with a `statistic`-named axis.
- `q_column`/`size_column` exist on that axis (for `gsea`: `Q_VALUE`, `set_size`).
- Expected report fields: `n_plotted <= top_n`, `plotted_terms` with
  `Q_VALUE, neg_log10_Q, <size_column>`.
- Sanity: all bar lengths `>= 0`; smallest Q at the top; colourbar labelled with the size
  column.
- Filename relative and image-suffixed; figure dimensions positive.
- Record the number of tested sets, because Q is only comparable within one run.

## 12. Evidence

- `exec-3ebdbcd33f6f478ab996e46633e8b96d` — T05 `enrichment_plot` step, ok, fed by the
  same job's `gsea` table (`term_dim = "gene_set"`, `q_column = "Q_VALUE"`,
  `size_column = "set_size"`, `top_n = 20`, `n_plotted = 20`).
- Workspace root `<workspace>/T05-GEO-differential-expression`:
  - `results/req-4f504c1988099d8e6bd6377a/results/figures/t05_gsea_bar.png` — 245,597 B,
    md5 `e8d239fa1b49796e50f8fcbd156c3531`; the curated copy
    `figures/fig8_gsea_hallmark.png` is byte-identical. Bar length is −log10(Q), so the
    tied leading Q ≈ 0.00172 gives equal-length bars.
  - `results/req-7e8e8166a13dab0904c9d492/results/figures/t05_gsea_golub_self_bar.png` —
    238,039 B, md5 `a9301375e456921de088dbdea94b5a4b`: every Q sits at the permutation
    floor 1/1001, so all bars have the same length; kept as an audit trace only. The
    deliverable is `figures/fig10_gsea_self_ranking.png` (250,346 B, md5
    `d5038b3752f246f0ea3c4830171775eb`), a NES redraw from
    `tables/table_gsea_hallmark_self.csv`.
- `results/req-4f504c1988099d8e6bd6377a/results/artifacts/exports/94e7a5c533cd481c8777e582c765c9ea/t05_gsea_hallmark.csv`
  — 6,183 B, md5 `0ce43ec3d51339faf23d4b4231e86823` (the table the plot consumed).
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `enrichment_plot`.

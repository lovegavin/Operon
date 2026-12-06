---
id: gsea
kind: operator
title: Preranked GSEA
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.gsea:GseaStep
category: Omics
env: core
verified_jobs: [exec-3ebdbcd33f6f478ab996e46633e8b96d, exec-7806403ae030463bbb325833eff36cd5]
verified_tasks: [T05]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

# gsea — preranked gene-set enrichment with a weighted running sum

## 0. Contract in one paragraph

`gsea` performs preranked GSEA: it takes a `[gene, statistic]` ranking table, sorts genes by
one statistic column named by `rank_label` (descending, stable), and a
`[gene, gene_set]` membership table from a GMT-style reader. For each gene set it walks the
ranked list, accumulating `|r|^weight` at member genes and `-1/(n - n_hit)` at non-members,
and reports the signed largest deviation of that running sum as the enrichment score `ES`,
normalised by the mean of same-sign permutation null scores as `NES`, with a permutation
p-value `(1 + count)/(n_perm + 1)`, a BH-style `Q_VALUE`, the ranked-set size and the
permutation count. The caller guarantees that gene identifiers are comparable across the
two inputs (same symbol namespace), that the ranking direction is meaningful, and that gene
sets are not degenerate; the operator does not map identifiers, does not test the leading
edge, and cannot produce a p-value below `1/(n_perm + 1)`.

## 1. Identity and provenance

- Kind `operator`, id `gsea`, version `1.0.0`, code sha
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- Entry point `src.task.step.steps.gsea:GseaStep`; declaring module
  `library/seed/src/task/step/steps/gsea.py` (199 lines).
- Documentation sidecar `gsea.GseaStep.md` (descriptor
  `documentation.status = generated`), parameter sidecar `gsea.GseaStep.parameters.json`
  (`library/seed/src/task/step/steps/gsea.py:63`).
- Shipped by `operon-expression` (`library/seed/src/task/step/steps/gsea.py:62`); NumPy and
  `statsmodels` for the p-value adjustment; no SciPy requirement beyond NumPy.
- Related operators: `enrichment_plot` renders the output table; over-representation
  operators (`ora`) use a fixed threshold instead of the full ranking; `limma_de` supplies
  the ranking column (`logFC`, `t`, `P_VALUE`); `gmt_reader` is the usual membership source.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[gene_dim, stat_dim]`, 2-D numeric | gene names on `gene_dim`; statistic names on `stat_dim`, including `rank_label` | dense numeric | yes | `ranked must be 2D, got ndim=1` / `ranked: dim 'gene' not in (...)` |
| in-1 | `[gene_dim, gene_set_dim]`, 2-D numeric (0/1 membership) | gene names on `gene_dim`; set names on `gene_set_dim` | dense numeric | yes | `sets must be 2D, got ndim=...` / `sets: dim 'gene' not in (...)` |
| out-0 | `[gene_set_dim, statistic]`, 2-D float32 | set names; statistics `ES, NES, P_VALUE, Q_VALUE, set_size, n_permutations` | dense numeric | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | readers/upstream | no (output sets `NaN`) | not interpreted here: only non-finite ranking values are dropped (`np.isfinite`) |
| `encoder` / label maps | readers | no | gene labels are matched by string equality between the two inputs; an encoder mismatch silently yields zero overlap, then `gsea: no gene set passes the size filter` |
| `n_genes` | `gsea` export (not form info) | no | number of finite ranked genes after the sort |

Info keys read: none beyond label maps. Gene identifiers are compared as exact strings; the
operator performs no symbol/Ensembl mapping and no case folding.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `gene_dim` | string | `gene` | dimension shared by both inputs | no | joins ranking and membership on this axis | `ranked: dim 'gene' not in (...)` |
| `stat_dim` | string | `statistic` | dimension of the ranking table | no | names the statistic axis holding `rank_label` | `ranked must be 2D, ...` |
| `gene_set_dim` | string | `gene_set` | dimension of the membership table | no | names the set axis | `sets: dim 'gene_set' not in (...)` |
| `rank_label` | string | `log2FC` | a label on `stat_dim` | no (but effectively required) | selects the ranking column | `gsea: rank column 'score' not found` |
| `weight` | number | `1.0` | `>= 0` | no | exponent `p` in `|r|^p`; `0` gives the unweighted Kolmogorov-Smirnov statistic | engine schema validation |
| `n_permutations` | integer | `1000` | `>= 10` | no | number of gene-label permutations | `gsea: n_permutations must be >= 10` |
| `seed` | integer | `0` | any integer | no | seed for `np.random.default_rng` | engine type validation |
| `min_set_size` | integer | `5` | `>= 1` | no | sets smaller than this (after intersecting with ranked genes) are dropped | `gsea: invalid min/max set size` |
| `max_set_size` | integer | `500` | `>= min_set_size` | no | sets larger than this are dropped | same |
| `correction` | string | `fdr` | `fdr`, `bonferroni`, `holm`, `hommel`, `fdr_by` | no | method for `Q_VALUE` | `gsea: unknown correction 'bh'` |
| `output` | string | none | valid step name | no | output form name | engine duplicate-name error |

### rank_label

Checked against `ranked.labels[stat_dim]`
(`library/seed/src/task/step/steps/gsea.py:120-121`) before any computation. The label must
match exactly, including case and underscores — a TSV whose header is `score` needs
`rank_label: score`, and the T05 run had to rename the header to make `log2FC` work
(`docs/ops-sop/_generated/verified_usage.json` → `gsea`). The descriptor default `log2FC`
matches `limma_de`'s output label only if the workflow renames `logFC`; `limma_de` emits
`logFC` (lower-case `f`), so the common fix is `rank_label: logFC`.

### min_set_size, max_set_size

Applied to `sizes = rows.sum(axis=0)`, the number of **ranked** member genes per set
(`library/seed/src/task/step/steps/gsea.py:148-149`), not the original GMT size. Sets whose
members are largely absent from the ranking shrink and can fall below `min_set_size`.

### weight

Exponent applied to the absolute ranking value at member positions
(`library/seed/src/task/step/steps/gsea.py:47`). `weight: 1` is the classic GSEA default;
`0` reduces the score to the unweighted running sum; large values concentrate the score on
the most extreme genes.

## 4. Code logic (step by step)

1. Read the eleven parameters (`library/seed/src/task/step/steps/gsea.py:107-117`).
2. Validate the two 2-D forms and dimension names
   (`library/seed/src/task/step/steps/gsea.py:118-119`), then `rank_label` membership,
   `n_permutations >= 10`, set-size sanity and the correction name
   (`library/seed/src/task/step/steps/gsea.py:120-127`).
3. Extract the ranking column, gene labels, drop non-finite values, sort descending with a
   **stable** sort (ties keep input order) and require at least two genes
   (`library/seed/src/task/step/steps/gsea.py:128-138`).
4. Reorder the membership table to `[gene, set]`, build a gene→row map, and fill an
   `n x n_sets` boolean matrix: for each ranked gene present in the membership table, copy
   that set row's positive entries (`library/seed/src/task/step/steps/gsea.py:139-147`).
5. Compute per-set sizes, keep sets within `[min_set_size, max_set_size]`, and fail if none
   survive (`library/seed/src/task/step/steps/gsea.py:148-153`).
6. Compute the observed ES per set (`library/seed/src/task/step/steps/gsea.py:154-155`).
7. For each of `n_permutations` permutations, shuffle the **ranking values** while keeping
   membership fixed and recompute every set's ES
   (`library/seed/src/task/step/steps/gsea.py:156-161`).
8. For each set, restrict the null to same-sign scores, compute the permutation p-value with
   the `+1` correction, and normalise ES into NES
   (`library/seed/src/task/step/steps/gsea.py:162-172`).
9. Adjust the p-values, stack `ES, NES, P_VALUE, Q_VALUE, set_size, n_permutations` into a
   `[gene_set, statistic]` float32 form, and export the per-set table plus run metadata
   (`library/seed/src/task/step/steps/gsea.py:173-196`).

**Contract disagreement (first-class finding).** Descriptors and route parameter files often
spell the permutation parameter `permutations` (the T05 acceptance file does), but the
operator only knows `n_permutations`; an unknown parameter is ignored by the engine unless
schema-validated, so the run silently uses `1000`. Likewise `gene_set` membership is assumed
to be `0/1` numeric — a GMT reader that emits weights or flags other than `> 0` changes the
membership semantics without an error.

## 5. Mathematics

**Ranking.** Sort the finite values `r_{(1)} >= r_{(2)} >= ... >= r_{(n)}` stably, where
`n` is the number of finite ranked genes. Membership is a fixed boolean vector
`h_i in {0,1}` with `N_H = sum h_i`.

**Enrichment score.** With `weight = p`:

$$w_i = |r_{(i)}|^p, \qquad
S_i = \frac{w_i h_i}{\sum_{j: h_j=1} w_j} - \frac{1 - h_i}{n - N_H}, \qquad
\mathrm{ES} = \begin{cases}\max_i \sum_{j \le i} S_j & \text{if } \max \ge -\min\\ \min_i \sum_{j \le i} S_j & \text{otherwise.}\end{cases}$$

The implementation accumulates a zero vector, adds the hit weight at member positions, adds
`-1/(n - N_H)` at non-members, takes the cumulative sum, and returns the extreme with the
larger absolute value (`library/seed/src/task/step/steps/gsea.py:52-58`). If all hit weights
are zero (`total <= 0`, possible when every member gene has `r = 0` and `p > 0`), unit weights
are used (`library/seed/src/task/step/steps/gsea.py:49-51`). Sets with `N_H = 0` or
`N_H = n` score `0.0`. Because the running sum starts at 0 and returns to 0, `ES in [-1, 1]`
and the last increment exactly cancels the previous ones.

**Null distribution and p-value.** For permutation `b`, the ranking values are permuted
(`shuffled = rng.permutation(r)`), not the membership; this is the gene-label permutation
scheme. For a set with observed `ES`:

- if `ES >= 0`: `p = (1 + #{b : ES_b >= ES}) / (n_perm + 1)`;
- if `ES < 0`: `p = (1 + #{b : ES_b <= ES}) / (n_perm + 1)`.

The numerator counts over **all** permutation scores, while the normalisation below uses only
same-sign scores. The `+1` in numerator and denominator enforces the Monte-Carlo floor

$$p_{\min} = \frac{1}{n_{\text{perm}} + 1},$$

i.e. `0.000999...` for the default 1000 permutations. With `n_perm = 200` (the seed route)
the floor is `0.004975`.

**Normalised score.**

$$\mathrm{NES} = \begin{cases}
\mathrm{ES} / \overline{ES_b^{+}} & \mathrm{ES} \ge 0,\ \overline{ES_b^{+}} > 0\\
\mathrm{ES} / |\overline{ES_b^{-}}| & \mathrm{ES} < 0,\ \overline{ES_b^{-}} < 0\\
0 & \text{otherwise}
\end{cases}$$

where `ES_b^{+}` are the non-negative permutation scores and `ES_b^{-}` the negative ones
(`library/seed/src/task/step/steps/gsea.py:165-172`). NES is therefore comparable across set
sizes; it is not bounded by 1 in either direction.

**Multiple testing.** `Q_VALUE` is the chosen adjustment of the `P_VALUE` column over the
sets that survived the size filter (`library/seed/src/task/step/steps/gsea.py:173`), by
default Benjamini-Hochberg. Because the p-values are floored, several leading sets can share
the same p and, through the BH step-up, the same Q — in the T05 run the leading pathways tied
at `Q ≈ 0.00172`, so Q does not order them. Report `NES` (and `ES`) for ranking within a tie
block; do not treat the row order of the output as meaningful.

**Assumptions and interpretation.** Genes are exchangeable under the null; the ranking
captures the biology of interest; gene sets are independent of the ranking. A positive ES
means the set is concentrated at the **top** of the ranking — if the ranking column is
`logFC = mean_b - mean_a`, positive ES means enrichment in group B, and negative ES means
enrichment in group A. The operator does not compute the leading edge, does not collapse
duplicate gene identifiers, and does not weight genes by set overlap.

**What is deliberately not computed:** no gene-set size normalisation beyond the
same-sign null mean, no FWER, no independent permutation of each set, no leading-edge
subset, no GSEA "phenotype permutation" (there are no phenotypes here).

## 6. Boundaries and failure modes

Preconditions:

| precondition | violated behaviour |
| --- | --- |
| both inputs 2-D with `gene_dim` shared | `StepError` |
| `rank_label` present on `stat_dim` | `StepError` |
| at least two finite ranking values | `StepError` |
| at least one set within the size filter | `StepError` with the exact message |
| numeric 0/1 membership | silently treated as `> 0` |
| identifiers comparable across inputs | all-empty membership → size-filter error |

Verbatim errors:

| error message | cause | fix |
| --- | --- | --- |
| `gsea: rank column 'score' not found` | `rank_label` not on `stat_dim` | rename the column or set `rank_label` |
| `gsea: no gene set passes the size filter` | identifiers do not overlap, custom GmtReader labels produced empty sets, or all sets exceed `max_set_size` | use the reader's default `labels={}`, check the namespace, raise `max_set_size` |
| `gsea: fewer than two ranked genes` | ranking column all `NaN`/empty | fix the upstream statistic |
| `gsea: n_permutations must be >= 10` | too few permutations | use `>= 10`, preferably `1000` |
| `gsea: invalid min/max set size` | `min_set_size < 1` or `max < min` | fix the range |
| `gsea: unknown correction 'bh'` | unsupported name | use `fdr` |
| `ranked must be 2D, got ndim=1` | a vector wired as the ranking | reshape/transpose |
| `sets: dim 'gene_set' not in ('gene',)` | membership table lacks the set axis | check the GmtReader output |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — `set_size` counts only ranked member genes; a set whose members are mostly
   missing from the ranking is scored as if the missing genes did not exist.
2. **SILENT** — ties in the ranking are broken by input order (stable sort), so row order of
   the ranking table changes ES for tied statistics.
3. **SILENT** — labels are matched as exact strings; Ensembl-vs-symbol or case mismatches
   produce empty membership and usually the size-filter error, but a partial overlap silently
   changes set sizes.
4. **SILENT** — the permutation floor `1/(n_perm+1)` caps significance; with 1000
   permutations no p below 0.000999 exists and Q ranking within the floor block is arbitrary.
5. **SILENT** — `weight` is applied to the ranking value, so a ranking column with a very
   different scale (e.g. `-log10 P` vs `logFC`) changes the score even with the same order.
6. **SILENT** — duplicate gene identifiers are not collapsed; the membership map keeps the
   last occurrence and the ranking keeps all copies.

## 7. Complexity and resources

- Time: `O(n log n)` for the sort plus `O(n_perm * n * k)` for `k` sets, since each
  permutation recomputes a full running sum per set
  (`library/seed/src/task/step/steps/gsea.py:158-161`). With `n = 20,000`, `k = 50`,
  `n_perm = 1000` this is about `10^9` element operations and is the practical bottleneck.
- Space: the ranking `n`, the `n x k` membership matrix, and the `n_perm x k` score matrix;
  the last one is small (`1000 x 50`), the membership matrix dominates for large libraries.
- Practical limits: keep `n_perm` at 1000 for production and 200 for iteration; reduce `k`
  with `min_set_size`/`max_set_size`; the ES loop is pure NumPy per set but still Python-level
  over sets and permutations.
- GPU: none.

## 8. Environment, dependencies, resources

- Environment `core`; full-memory mode; no CUDA, no downloads.
- NumPy and `statsmodels` (p-value adjustment via `library/seed/src/task/step/steps/_ext_common.py:36-48`);
  `np.random.default_rng(seed)` gives reproducible permutations per `seed`.
- Gene-set files normally come from `GmtReader`; the MSigDB Hallmark GMT used in T05 is
  `input/h.all.v2024.1.Hs.symbols.gmt` (md5 `d3606c325b9862bf3ea7991c2c2bf7d7`).
- No operator-specific prepare/repair step; `operon_workflow_check_environment` validates
  `core`.
- Degradation: without `statsmodels` the adjustment fails; a GMT whose labels do not match
  the ranking namespace degrades to the size-filter error.

## 9. Recommended usage (verified recipes)

Canonical fragment (from `library/seed/routes/rnaseq_de_enrichment/task.yaml`):

```yaml
sources:
  sets:
    reader: GmtReader
    path: input/h.all.v2024.1.Hs.symbols.gmt
    dims: [gene, gene_set]
    labels: {}
    location: {kind: local}
steps:
  - name: gsea
    inputs: [de, sets]
    parameters_file: gsea.GseaStep.parameters.json
    params: {gene_dim: gene, stat_dim: statistic, gene_set_dim: gene_set,
             rank_label: log2FC, weight: 1.0, n_permutations: 1000, seed: 0,
             min_set_size: 5, max_set_size: 500, correction: fdr, output: gsea_table}
  - name: enrichment_plot
    inputs: [gsea_table]
    params: {term_dim: gene_set, statistic_dim: statistic, q_column: Q_VALUE,
             size_column: set_size, top_n: 20, filename: gsea.png}
```

Verified jobs: `exec-3ebdbcd33f6f478ab996e46633e8b96d` (T05 step s7, success) and
`exec-7806403ae030463bbb325833eff36cd5` (T05 g5b, complete).

| do | don't |
| --- | --- |
| pass the reader's default `labels={}` for GMT | invent custom GmtReader labels (empty sets → size-filter error) |
| set `rank_label` to an exact statistic label | assume the default `log2FC` exists on a `limma_de` table (it emits `logFC`) |
| report NES/ES and the permutation floor | rank leading pathways by Q when p is at the floor |
| check `set_size` against the source GMT | treat `set_size` as the library size |
| keep `seed` fixed for reproducibility | compare runs with different `seed` and `n_perm` |

Reader before / exporter after: `GmtReader` for membership and a 2-D statistic table for the
ranking; `export_results` writes the 2-D `[gene_set, statistic]` output as TSV. Plot with
`enrichment_plot` only for a quick look — its bar length is `-log10(Q)`, not NES.

## 10. Pitfalls

1. **Symptom:** `gsea: no gene set passes the size filter`.
   **Root cause:** empty membership — custom GmtReader `labels`, namespace mismatch, or every
   set outside `[min_set_size, max_set_size]`
   (`library/seed/src/task/step/steps/gsea.py:150-151`).
   **Fix:** default reader labels, verify `set_size` on a known set, widen the size filter.
2. **Symptom:** `gsea: rank column 'log2FC' not found`.
   **Root cause:** the upstream table uses `logFC`/`score`; see
   `library/seed/src/task/step/steps/gsea.py:120-121`.
   **Fix:** rename the header in the source or set `rank_label` exactly.
3. **Symptom:** top pathways all share `Q ≈ 0.0017`.
   **Root cause:** permutation floor `1/(n_perm+1)` plus BH step-up; `Q` cannot separate them.
   **Fix:** order by NES, raise `n_permutations`, and report ES.
4. **Symptom:** the same library gives very different NES after re-running.
   **Root cause:** changed `seed`, `n_permutations`, `weight`, or ranking column scale.
   **Fix:** pin all four in the report.
5. **Symptom:** a pathway known to be enriched scores near zero.
   **Root cause:** most of its genes are absent from the ranking, so `set_size` collapsed and
   the score is computed on a handful of genes.
   **Fix:** check the intersection size before interpreting.
   **`zh:`** 置换检验的 p 值下限是 1/(n_perm+1)，并列的 Q 值要按 NES 排序。

## 11. Pre-submit checklist

- `operon_validate` passes; both inputs 2-D with the same `gene_dim` labels namespace.
- `rank_label` exists exactly on `stat_dim`; `n_permutations >= 10` (use 1000).
- Expected output `[n_sets, 6]`, labels `ES, NES, P_VALUE, Q_VALUE, set_size, n_permutations`.
- Sanity: `P_VALUE >= 1/(n_perm+1)`; `Q_VALUE >= P_VALUE`; `set_size` between the size
  bounds; leading NES signs consistent with the ranking direction.
- `GmtReader` `labels={}`; `min_set_size`/`max_set_size` cover the library's typical sizes.
- Export TSV and keep `seed`, `weight`, `n_permutations` in the report.

## 12. Evidence

- `exec-3ebdbcd33f6f478ab996e46633e8b96d` — T05 step s7 `gsea`, complete (Hallmark
  against `input/temp_rnk.txt`): `n_genes = 22922`, `sets_tested = 50`,
  `n_permutations = 1000`, `significant = 50` (Q < 0.05). Leading pathways share
  Q ≈ 0.00172 because the permutation floor is 1/(1000+1); their order is by NES.
- `exec-7806403ae030463bbb325833eff36cd5` — T05 g5b, complete (self-ranked DE table):
  `n_genes = 8207`, `sets_tested = 50`, `significant = 44`.
- Workspace root `<workspace>/T05-GEO-differential-expression`:
  - `results/req-4f504c1988099d8e6bd6377a/results/artifacts/exports/94e7a5c533cd481c8777e582c765c9ea/t05_gsea_hallmark.csv`
    — 6,183 B, md5 `0ce43ec3d51339faf23d4b4231e86823`; curated transcription
    `tables/table_gsea_hallmark.csv` — 5,884 B, md5
    `072630d9dd1aa3d258c5ee1354f9f8b2`.
  - `tables/table_gsea_hallmark_self.csv` — 6,151 B, md5
    `ef7ea16ae14eab1f6d7916c84405bd2a` (byte-identical to the engine export
    `results/req-7e8e8166a13dab0904c9d492/results/artifacts/exports/f4e547859bc24fa3995eab9f61fe24c9/t05_gsea_golub_self.csv`).
  - `figures/fig8_gsea_hallmark.png` — 245,597 B, md5
    `e8d239fa1b49796e50f8fcbd156c3531` (byte-identical to the engine
    `results/req-4f504c1988099d8e6bd6377a/results/figures/t05_gsea_bar.png`).
  - `figures/fig10_gsea_self_ranking.png` — 250,346 B, md5
    `d5038b3752f246f0ea3c4830171775eb` (NES redraw from the self table, because equal
    Q at the floor makes the engine bar chart uninformative).
- The two rankings are not interchangeable: NES correlation r = 0.42, 34 of 50 leading
  sets share a sign.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `gsea`.

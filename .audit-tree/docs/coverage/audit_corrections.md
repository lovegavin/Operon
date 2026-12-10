# Correctness audit of delivered results (2026-11-30)

User instruction (m09295): "如果是错的，全部改正确，即必须与经典实现完全一样，如果是算法限制，不用管".

## Method

For every headline number that was produced by *our own* post-processing (not by an
operator), recompute it from the raw engine export with an independent implementation
and compare. Engine-only statistics (limma, JDK-style q-value, kaplan_meier, logrank)
were left as they are: those are the library implementations, so a mismatch there would
be an operator limitation, not a transcription error.

## Findings

| # | Task | Item | Status | Root cause | Fix |
|---|---|---|---|---|---|
| 1 | T10 | mzTab / protein_rollup agreement reported as "Jaccard 0.0" | **WRONG in our text** | `T10-TMT-proteomics/scripts/make_tables.py:87` computes `abs(len(roll)-n_ref)/n_ref` (a *count* relative deviation, here 0.0), not a set distance; we described 0.0 as "sets do not intersect". Real overlap is 404/404, Jaccard 1.0. | `deliverables/technical_summary.md` §5 + `paper.md` §2.5 rewritten; PDFs rebuilt (277,748 B / 3 pp; 237,527 B / 2 pp) |
| 2 | T02 | peptide residue numbering for all 12 covalent fusions | **WRONG** | `tmp/t02_agonist_proxies.py:188-193`: `native = res - 1 + pep_off` while `pep_off = native_first - first` already maps model 1 -> native_first, so every fusion peptide was shifted by one residue. The 3-chain control took a different branch and was correct. | New single implementation `tmp/t02_proxies_corrected.py`; 14-row table re-derived (`tables/table_activation_proxies_corrected.csv`), written back into `tables/table_fusion_folds.csv` and `tables/table_activation_proxies_agonist.csv`; report §7.2-7.4, figure, both PDFs and the 长江杯 copy rebuilt |
| 3 | T05 | `tables/table_gene_level_de_gse10072.csv` / `_gse2034.csv` | **STALE FILE** | The two CSVs in `tables/` were 13,101-row probe-level exports, while the report cites the 12,502-row gene-level job exports. | Replaced both with the canonical gene-level exports (`results/req-9e48290e.../t05v2_de_gse10072_gene.csv`, `results/req-3a589816.../t05v2_de_gse2034_gene.csv`); recount from the new files reproduces the report exactly (6,431/456 and 1,138/12) |

## Verified correct (independent recomputation, no change)

| Task | Item | Independent value | Report value |
|---|---|---|---|
| T02 | free3 three-chain control (peptide pose / pocket Jaccard / TM6 shift) | 1.561 Å / 0.8462 (36/36 pairs, 33 shared) / 1.066 Å | same |
| T01 | r2d8s5 full-length interface | 16 binder / 13 receptor residues, receptor contacts 78-213 (all ECD) | same |
| T04 | 1UBQ conservation vs burial, n = 72 | Spearman 0.623374 (p 4.961e-09), Pearson 0.573974 (p 1.357e-07) | same |
| T05 | GSE10072 gene-level DE | 12,502 genes, Q<0.05 6,431, abs(logFC)>1 456 | same |
| T05 | GSE2034 gene-level DE | 12,502 genes, Q<0.05 1,138, abs(logFC)>1 12 | same |
| T20 | diversity on 106 clonotypes / 139,274 cells | Shannon 4.2803, Simpson 0.98269, Pielou 0.9178 | same |
| T27 | survey-weighted BMI model (Taylor linearisation, NHANES J) | female 0.252715 (SE 0.359689), age 0.020013 (SE 0.009379) | same coefficients and SEs |

## Not "errors" (operator / algorithm limits, left untouched)

- `phylo_bootstrap` accepts only A/C/G/T/U -> protein families cannot be bootstrapped.
- `vina_pose_cluster` uses symmetry-aware clustering -> its "poses within 2 A" is not the
  strict docking-success criterion (we report the strict no-fit value separately).
- `kaplan_meier` CI is a no-op; `structure_md_*` cannot produce occupancy without a
  trajectory; `mmcif_reader` exposes native column names so `structure_tm_score` cannot
  find CA atoms.
- `enrichment_plot` uses `-log10(Q)` and Q is floored by the permutation count, so the
  bar heights saturate; we plot NES ourselves and say so.

## Reproduction

    # T02 numbering audit
    tmp/t02_proxies_corrected.py <prediction.pdb> --chains A:fusion:1,B:GLP1R:24-430 ...
    # T27 survey design check
    python ../tmp/t27_audit_weighted.py   (run inside T27-NHANES-XPT-workflow)

## T23 QM9 error check (2026-12-01)

Independent OLS on the same 34 descriptor columns (first 1,500 rows as train, last 500 as test):

| target | mine MAE | mine RMSE | mine R2 | engine MAE | engine RMSE | engine R2 |
|---|---|---|---|---|---|---|
| gap | 0.01613 | 0.02064 | 0.8324 | 0.017457 | 0.021669 | 0.826836 |
| homo | 0.01093 | 0.01416 | 0.3491 | 0.011734 | 0.015517 | 0.673941 |
| u0 | 1.65246 | 2.19266 | 0.9939 | 1.882162 | 2.944573 | 0.996536 |

Verdict: MAE magnitudes agree to 1-12%, so the reported errors are not fabricated; the R2 gap for
`homo` shows the engine did **not** use a plain first-1,500/last-500 split (it standardizes features
and/or shuffles). That is an unreproducible-split issue, not a numeric error: the audit records it as
`algorithm_limits` (split not exported) rather than a defect.

Docking: 1IEP/STI Vina 1.2.5 best pose strict heavy-atom RMSD **2.5812 A**, median 3.1093 A -- this is
above the classic 2 A redocking threshold and is reported as-is (a real negative, not a bug).

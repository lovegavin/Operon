---
id: protein_instability
kind: operator
title: Protein instability index
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.protein_instability:ProteinInstabilityStep
category: Proteomics
env: core
verified_jobs: [exec-e4cd9f6ab15947deaae0d80895f86e89, exec-00bce67270874891bc3dfc3578ef1139, exec-a84c5ce4362d4f6b96493da065291fe3]
verified_tasks: [T01-IL7Ra, T02-GLP1R-ACTIVATE-VHH]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`protein_instability` takes one protocol-v3 form holding protein sequences
(`[sequence, position]`, sequence codes) and returns a dense `[sequence, statistic]`
form with exactly two columns, `instability_index` (Guruprasad 1990 dipeptide index,
dimensionless) and `stable` (1.0 when the index is ≤ `stable_cutoff`, else 0.0)
(`library/seed/src/task/step/steps/protein_instability.py:72-73`). The caller must supply
protein sequences built from the twenty standard residues; sequences that fail that
test are silently dropped from the output and only counted in
`info.skipped_unsupported`. Do not use the number as a folding-stability prediction for
short peptides or for proteins with PTMs/disulfides — it is a sequence-composition
heuristic calibrated on globular proteins.

## 1. Identity and provenance

- kind `operator`, id `protein_instability`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.task.step.steps.protein_instability:ProteinInstabilityStep`.
- declaring module `library/seed/src/task/step/steps/protein_instability.py` (90 lines);
  `provider = 'operon-core'` (`library/seed/src/task/step/steps/protein_instability.py:17`),
  `protocol_revision = 3.7` (`:20`).
- parameter sidecar declared as `protein_instability.ProteinInstabilityStep.parameters.json`
  (`library/seed/src/task/step/steps/protein_instability.py:18`); documentation sidecar
  `protein_instability.ProteinInstabilityStep.md` (`documentation.status = generated`).
- weight tables: `library/seed/src/task/step/steps/_diwv_table.py` (24 lines, 20×20 matrix);
  shared sequence helpers: `library/seed/src/task/step/steps/_protein_qc_utils.py` (87 lines).
- shipped by the `seed` library bundle; also used by the shipped route
  `library/seed/routes/proteome_properties/task.yaml:18-21`.
- related operators that are easy to confuse: `protein_properties` (same input, five
  different statistics and **no** instability column),
  `protein_extinction` (A280), `protein_charge_curve` (pH→charge),
  `construct_sequence_qc` (reports a `raw_sequences` helper but not the index).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | `[sequence, position]` (declared contract is empty: `dims: []`, `info: {}`, `numeric: False`, `library/seed/src/task/step/steps/protein_instability.py:31-38`) | sequence labels → output row labels; position labels unused | `sequence_codes` + `info.alphabet_map`, or any form with `info.sequences` raw strings | yes, exactly 1 (`inputs_arity = 1`, `:46`) | `protein_instability需要 1 个输入，请连接全部端口。` (`operon/planning/graph_compiler.py:228`) |
| out-0 | `[sequence, statistic]` (`:39-42`, `:71`) | `statistic` = `{instability_index: 0, stable: 1}` (`:73`) | dense `float32` (`:68`) | — | — |

Output `info` keys written: `missing_code = NaN` and `skipped_unsupported`
(`library/seed/src/task/step/steps/protein_instability.py:74`). The export dict adds
`n_proteins`, `skipped_unsupported`, `stable_cutoff`, `n_unstable`
(`library/seed/src/task/step/steps/protein_instability.py:78-83`).

`info` keys **read** by the implementation:

| info key | written by | required | semantics |
|----------|-----------|----------|-----------|
| `representation` | `encode_sequences`, readers | no | `"sequence_codes"` means no re-encoding (`library/seed/src/task/step/steps/_protein_common.py:61`) |
| `sequences` | `FastaReader` | no | raw strings; preferred over decoding when `len(values) == len(labels)` (`library/seed/src/task/step/steps/_protein_qc_utils.py:58-64`) |
| `alphabet` | `encode_sequences` | no | must be `protein` conceptually; not checked here |
| `alphabet_map` | `encode_sequences` | **yes** for code forms | missing → `sequence input has no info.alphabet_map` (`library/seed/src/task/step/steps/_sequence_common.py:57`) |
| `unknown_code` | `encode_sequences` | no | default 5; decodes to `N` (`library/seed/src/task/step/steps/_sequence_common.py:69-70`) |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `sequence_dim` | string | `sequence` | dim present in the input | no | sequence axis name | `sequence input expected [<seq>, <pos>], got …` |
| `position_dim` | string | `position` | dim present in the input | no | position axis name | same |
| `statistic_dim` | string | `statistic` | any new dim name | no | output statistic axis name (`library/seed/src/task/step/steps/protein_instability.py:56`) | none |
| `stable_cutoff` | number | `40.0` | any float; sensible 20–60 | no | threshold between `instability_index` and the `stable` flag; higher = more permissive | none (invalid text raises `ValueError` at `float(...)`, `:57`) |
| `output` | string | unset (`null`) | any step-unique name | no | output form name; `None` → step name (`:58`) | none |

### stable_cutoff

Resolution order: parameter → implementation constant `_STABLE_CUTOFF = 40.0`
(`library/seed/src/task/step/steps/protein_instability.py:13`), read at `:57` as
`cutoff = float(ctx.step_params.get("stable_cutoff", _STABLE_CUTOFF))`. It gates exactly
one thing — the comparison `stable = 1.0 if value <= cutoff else 0.0` (`:65`); it never
changes `instability_index` itself. `stable_cutoff` is copied into the export dict, so a
report can state which threshold was used (`:81`).

## 4. Code logic (step by step)

1. Dimensions are resolved from params (`library/seed/src/task/step/steps/protein_instability.py:53-54`).
2. `ensure_sequence_codes(inputs[0], seq_dim, pos_dim)` runs **before** any parameter
   work (`:55`). Raw `info.sequences` are upper-cased and re-encoded to `protein`
   (`library/seed/src/task/step/steps/_protein_common.py:63-89`); an existing code form is
   returned unchanged (`:61`).
3. `statistic_dim` (default `statistic`) and `cutoff` are resolved (`:56-57`), then the
   output name (`:58`).
4. `prepare_sequences(form, seq_dim, pos_dim, "protein_instability")` decodes and
   cleans every sequence (`:59-60`). Inside the helper
   (`library/seed/src/task/step/steps/_protein_qc_utils.py:67-87`): prefer `info.sequences`
   when the row counts match (`:71-73`), else `decode_sequences`; names come from
   `form.labels[sequence_dim]` (`:74`); each sequence goes through `clean_sequence`
   inside `try/except StepError`, and a failure increments `skipped` and drops the row
   (`:78-83`); if nothing survives, the step raises
   `protein_instability: no protein sequences with standard residues` (`:86`).
5. Main loop (`:63-67`): `value = instability_index(seq)`, then
   `stable = 1.0 if value <= cutoff else 0.0`, `unstable` counter, and the row
   `[float(value), stable]`. The index itself is computed in the helper as
   `(10.0 / len(seq)) * sum(DIWV[seq[i]][seq[i+1]] …)`
   (`library/seed/src/task/step/steps/_protein_qc_utils.py:51-55`), with the table
   matrix indexed through `_INDEX` (`:6-8`) over `AA20 = "ACDEFGHIKLMNPQRSTVWY"`
   (`library/seed/src/task/step/steps/_diwv_table.py:2`).
6. Rows are stacked into `float32` (`:68`), and the form is assembled with
   `dims=[seq_dim, stat_dim]`, a sequence label map from the surviving names and the
   fixed statistic labels (`:69-75`), then `out.validate()` (`:76`) and assignment
   (`:77`).
7. Export metadata is built (`:78-83`): `n_proteins`, `skipped_unsupported`,
   `stable_cutoff`, `n_unstable`.

Contract disagreements found while reading:
- The declared input contract is empty (`:31-38`), so the engine accepts *any* form on
  the port; every check (2-D shape, alphabet map) happens inside `run()`.
- `n_proteins` counts surviving sequences (`len(sequences)`), not input rows — the two
  differ whenever `skipped_unsupported > 0`.
- Duplicate sequence names collide in the label comprehension
  `{name: index for index, name in enumerate(names)}` (`:72`): the dict then has fewer
  entries than rows, and `out.validate()` (`:76`) is the only thing that catches it.

## 5. Mathematics

**Guruprasad dipeptide instability index** (Guruprasad, Reddy & Pandit 1990). For a
sequence $s_1\dots s_L$ of standard residues, with the 20×20 dipeptide weight matrix
$W$ stored at `library/seed/src/task/step/steps/_diwv_table.py:3-23`:

$$ \mathrm{II}(s) = \frac{10}{L}\sum_{i=1}^{L-1} W_{s_i,\,s_{i+1}} $$

implemented literally as `(10.0/len(seq)) * score` where `score` is the sum over
consecutive pairs (`library/seed/src/task/step/steps/_protein_qc_utils.py:51-55`).

Assumptions and properties:
- The sum has $L-1$ terms but is divided by $L$ (the published convention), so
  $\mathrm{II} = 10\cdot\frac{L-1}{L}\cdot\bar W$ where $\bar W$ is the mean dipeptide
  weight. The factor $10/L$ makes the index *length-independent*: it is ten times the
  average dipeptide weight, which is why the same threshold works for 50 and 500 aa.
- Consequence of the $L$ vs $L-1$ mismatch: for short sequences the index is biased low
  by the factor $(L-1)/L$ — 8.3 % at $L=12$, 1.7 % at $L=58$, 0.2 % at $L=500$. At
  $L=1$ the sum is empty and the index is `0.0` (no error).
- Weights are dimensionless with mean 1.0 by construction, many favourable pairs are
  exactly `1.0`, the maximum is `58.28` (`M→G`, `R→P`, `R→V`; e.g.
  `library/seed/src/task/step/steps/_diwv_table.py:14` and `:18`) and the minimum in the
  table is `-15.91` (`Y→P`, `:23`). A strongly stabilising pair such as `A→C` carries
  `44.94` (`:4`), i.e. destabilising in this scale's sign convention: high index = unstable.
- Threshold: `stable = II <= stable_cutoff` with default 40
  (`library/seed/src/task/step/steps/protein_instability.py:13,65`). The published rule of thumb
  is II < 40 → stable, II > 40 → unstable; the equality case is classified **stable**
  here, which differs from the published "40 < II" only at exactly 40.0.
- Interpretation: II ≈ 40 corresponds to a mean dipeptide weight of 4.0, so a single
  strongly destabilising pair raises the index of a 100-mer by ≈ 0.58 — the index is a
  sum over the whole chain and is dominated by the *frequency* of destabilising pairs,
  not by any single hot spot.
- Known biases of this implementation:
  - No disulfide, PTM, metal or cofactor awareness; ionisable side chains enter only
    through the dipeptide identity.
  - Calibrated on globular proteins; short peptides (L < ~20) and intrinsically
    disordered regions routinely exceed 40 and should not be read as "unstable".
  - N- and C-terminal residues are treated like internal ones (no terminal
    correction), and the chain-direction asymmetry of $W$ is preserved
    ($W_{XY}\neq W_{YX}$ in general).
  - Values for sequences that were silently cleaned (§6 SILENT 1–2) describe the
    cleaned sequence, not the input.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
|---|---|
| exactly one input port connected | graph compile error `…需要 1 个输入，请连接全部端口。` |
| input is a form (reader-produced), 2-D `[sequence, position]` | `StepError` from `_sequence_common.decode_sequences` |
| `info.alphabet_map` present for code forms | `StepError` |
| protein alphabet and standard residues | non-standard residue → that sequence is dropped, index not computed |
| at least one sequence survives cleaning | `StepError` `protein_instability: no protein sequences with standard residues` |
| unique sequence labels | duplicate names collapse the label map; `out.validate()` may reject the form |
| `stable_cutoff` numeric | `ValueError` from `float()` |

| error message (verbatim) | cause | fix |
|---|---|---|
| `protein_instability需要 1 个输入，请连接全部端口。` | wrong edge count (`operon/planning/graph_compiler.py:228`) | connect exactly one producer |
| `sequence input must be 2D, got ndim={form.data.ndim}` | 3-D design/structure form wired directly (`library/seed/src/task/step/steps/_sequence_common.py:47`) | bridge with `FastaReader` (verified fix, see §9) |
| `sequence input expected [{sequence_dim}, {position_dim}], got {form.dims}` | dim names mismatch (`library/seed/src/task/step/steps/_sequence_common.py:50-52`) | align `sequence_dim`/`position_dim` with the producer |
| `sequence input is not a sequence_codes Form` | plain text form (`library/seed/src/task/step/steps/_sequence_common.py:54`) | pass a code form |
| `sequence input has no info.alphabet_map` | hand-built code form (`library/seed/src/task/step/steps/_sequence_common.py:57`) | rebuild through a reader/`encode_sequences` |
| `protein_instability: empty protein sequence` | decoded sequence became empty (`library/seed/src/task/step/steps/_protein_qc_utils.py:25`) | drop/fix the row before the step |
| `protein_instability: unsupported residue(s): {RESIDUES}` | non-standard residue after decoding (`library/seed/src/task/step/steps/_protein_qc_utils.py:28`) | strip/replace those residues upstream |
| `protein_instability: no protein sequences with standard residues` | every row failed cleaning (`library/seed/src/task/step/steps/_protein_qc_utils.py:86`) | fix input; no output is produced |

Silent-wrong-answer boundaries:

1. **SILENT** — unknown codes decode to `N` (`library/seed/src/task/step/steps/_sequence_common.py:69-70`)
   before cleaning, so a non-standard character that was encoded as an unknown code is
   scored as asparagine and shifts the index. No error, plausible number.
2. **SILENT** — skipped sequences disappear from the output form; the row count shrinks.
   Only `info.skipped_unsupported` and export `skipped_unsupported`
   (`library/seed/src/task/step/steps/protein_instability.py:74,80`) reveal it. Join results by
   sequence label, never by position.
3. **SILENT** — degenerate length: a one-residue sequence makes the sum empty, so the
   index is `0.0` and `stable=1.0`. There is no minimum-length guard and no warning, so
   a peptide of two or three residues gets a confident-looking flag that lies outside
   the calibration domain of the index.
4. **SILENT** — threshold semantics at exactly 40.0: classified stable (`<=`), while the
   literature wording "above 40 is unstable" implies strict `> 40`. Only matters at the
   boundary; if a report needs the strict rule, pass `stable_cutoff: 39.999`.

## 7. Complexity and resources

- Time: $O(L)$ per sequence — one pass over the chain in
  `library/seed/src/task/step/steps/_protein_qc_utils.py:51-55`; total $O(\sum L)$ for the
  step, dominated by Python string handling, not the matrix lookup (constant-time
  tuple index).
- Space: dense `float32` output $n_{seq}\times2$ (8 B per sequence), plus one Python
  string per sequence. No matrix materialisation.
- `estimate_memory` returns a constant `(4 MiB, 1 MiB)`
  (`library/seed/src/task/step/steps/protein_instability.py:85-87`) — it does not scale with
  input size, so a very large FASTA is admitted on a fixed estimate.
- Port cap: 20 (`operon/planning/graph_models.py:67`); this operator uses exactly 1.
- GPU: not supported (`supports_cuda: False`,
  `library/seed/src/task/step/steps/protein_instability.py:44`).

## 8. Environment, dependencies, resources

- environment `core`; nothing to install. Python imports: `numpy`
  (`library/seed/src/task/step/steps/protein_instability.py:4`) and the library helpers
  `_protein_common`, `_protein_qc_utils`, `_diwv_table`.
- descriptor `dependencies`: none declared beyond the core library; no
  `dependency_imports`.
- external binaries/catalogs/resources: none — the 20×20 weight matrix is vendored at
  `library/seed/src/task/step/steps/_diwv_table.py:3-23`, so the operator is offline and
  deterministic.
- prepare command: none (core environment is built in). If `core` were broken,
  `operon_workflow_check_environment` reports the step as not ready before submission.
- degradation: none; there is no optional resource and no fallback path.

## 9. Recommended usage (verified recipes)

Shipped route fragment (`library/seed/routes/proteome_properties/task.yaml:18-27`,
parameters at `library/seed/routes/proteome_properties/parameters.json:31-47`):

```yaml
sources:
  proteins:
    path: input/protein.faa
    dims: [sequence, position]
    labels: {}
    reader: FastaReader
steps:
  - name: protein_instability
    inputs: [proteins]
    params: {output: instability, stable_cutoff: 40.0}
  - name: export_results
    inputs: [instability]
    params: {format: csv, filename: protein_instability}
```

Proving job: `exec-00bce67270874891bc3dfc3578ef1139` (`T01-IL7Ra` step `s7`, 3
sequences with `stable` flags) and `exec-e4cd9f6ab15947deaae0d80895f86e89` (8 designed
binders, values `52.81 / 42.02 / 68.58 / 60.96 / 48.93 / 55.10 / 33.12 / 51.55`, one
below the cutoff). `exec-a84c5ce4362d4f6b96493da065291fe3` re-ran the same 8 sequences
through the `FastaReader` bridge and matched row for row.

| do | don't |
|---|---|
| feed sequences via `FastaReader` (`[sequence, position]`) | wire a ProteinMPNN design form directly — it is 3-D `[design, statistic]` and fails the 2-D check (this exact wiring failed once in `T01-IL7Ra`) |
| join the CSV back by `sequence` label | join by row index when `skipped_unsupported > 0` |
| state the cutoff used (`stable_cutoff`) in reports | present `stable` as a folding prediction |
| keep `stable_cutoff` at 40 for literature comparability | retune the cutoff to make a design look stable |

Reader before: `FastaReader`. Exporter after: `export_results` with `format: csv` —
the output is a plain 2-column labeled table, so CSV export needs no reshaping.

## 10. Pitfalls

1. **Symptom:** `sequence input must be 2D, got ndim=3` after a design step.
   **Root cause:** ProteinMPNN/RFdiffusion emit structure or `[design, statistic]`
   forms; the sequence reader contract wants 2-D
   (`library/seed/src/task/step/steps/_sequence_common.py:47`).
   **Fix:** materialise the design FASTA and re-enter through `FastaReader` (this is why
   the third `T01-IL7Ra` run matched the earlier values exactly).
   `zh:` 设计输出是三维的，必须先用 FastaReader 转成二维序列。
2. **Symptom:** fewer output rows than input sequences.
   **Root cause:** unsupported residues cause a per-sequence skip
   (`library/seed/src/task/step/steps/_protein_qc_utils.py:78-83`).
   **Fix:** check `skipped_unsupported` in the step report; clean the FASTA first
   (`construct_sequence_qc` reports the offending residues).
3. **Symptom:** index slightly lower than a hand calculation.
   **Root cause:** division by $L$ rather than $L-1$ (published convention,
   `library/seed/src/task/step/steps/_protein_qc_utils.py:51-55`).
   **Fix:** none needed; for short peptides expect the $(L-1)/L$ bias and do not compare
   to a 40 threshold.
4. **Symptom:** a 58 aa binder scores 68 and "is unstable".
   **Root cause:** the index is a composition heuristic, and designed binders are
   enriched in destabilising pairs; nothing is folded here.
   **Fix:** interpret as a screening flag only; corroborate with structure-based
   metrics (e.g. an interface or folding step) before claiming instability.
5. **Symptom:** duplicate `sequence` labels in the output or a validation error.
   **Root cause:** dict comprehension over names
   (`library/seed/src/task/step/steps/protein_instability.py:72`).
   **Fix:** give each FASTA record a unique identifier.
6. **Symptom:** `stable` flips for the same sequence across pipelines.
   **Root cause:** a non-default `stable_cutoff` (`:57`) or different cleaning.
   **Fix:** pin the cutoff in the route parameters and re-check `n_proteins`.

## 11. Pre-submit checklist

- [ ] `operon_validate` passes; one edge into `in-0`.
- [ ] producer dims are `[sequence, position]` and the alphabet is protein.
- [ ] `stable_cutoff` is explicitly stated if not 40.
- [ ] output `[n, 2]` float32, labels `instability_index`, `stable`.
- [ ] `n_proteins + skipped_unsupported == number of input records`.
- [ ] sanity: all-`A` 58-mer gives `II = 10 * (57/58) * 1.0 ≈ 9.83` (all weights in the
      A row except `A→C=44.94`, `A→P=20.26`… are 1.0), i.e. well below 40; a
      poly-`M`/poly-`R` sequence mixed with `G`/`P`/`V` can exceed 40 quickly.

## 12. Evidence

- `exec-00bce67270874891bc3dfc3578ef1139` — `T01-IL7Ra` step `s7`: 3 sequences, index
  plus `stable` flag exported.
- `exec-e4cd9f6ab15947deaae0d80895f86e89` — `T01-IL7Ra` step `s7`: 8 designed binders →
  `t01_instability8.csv` under `exports/151e08cc.../`.
- `exec-a84c5ce4362d4f6b96493da065291fe3` — re-run through `FastaReader`
  (`t01_instability_route_s7.csv`), row-for-row identical to the earlier run.
- `exec-02e7a2675aa04866a7a4b40c2f6ca36c` — `T02-GLP1R-ACTIVATE-VHH` step `stab`,
  8 sequences.
- Measured values on 58 aa designs: `52.81 / 42.02 / 68.58 / 60.96 / 48.93 / 55.10 /
  33.12 / 51.55` — mean ≈ 51.4, 7/8 flagged unstable at cutoff 40, consistent with the
  mean-dipeptide-weight reading of §5.
- Digests measured on disk: `T01-IL7Ra/results/qc/t01_instability8.csv` 237 B, md5
  `340174b5e39b5aab29244f9950334880` (the eight values quoted above);
  `T01-IL7Ra/results/qc/t01_instability.csv` 113 B (the 3-row run);
  `T02-GLP1R-ACTIVATE-VHH/results/req-c7bf0ba6408acf89e31c78ec/artifacts/exports/b39475571a0b46e4939e2289c99fbfa8/t02_instability.csv`
  235 B, md5 `36fcf916150a22f73567654f66e1cd84`, header
  `sequence,instability_index,stable`, values `66.3586 / 77.3414 / 63.2328 / 42.3155 /
  55.3362 / 70.1672 / 43.9500 / 27.3603` with `stable = 0` on the first seven rows and
  `1` only on the last. The flag is `value <= cutoff`, so an index of exactly 40.0 is
  reported stable (boundary belongs to the stable side).
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `protein_instability`.

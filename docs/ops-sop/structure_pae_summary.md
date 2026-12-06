---
id: structure_pae_summary
kind: operator
title: Per-residue summary of a predicted aligned error (PAE) matrix
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.structure_pae_summary:StructurePaeSummaryStep
category: Structure
env: core
verified_verdict: full
sop_version: 1
verified_jobs: [exec-d6297c8901d347b89bb658a6f262681d]
verified_tasks: [T03-AlphaFold2-pLDDT-confidence]
updated: 2026-11-29
---

# structure_pae_summary — per-residue PAE summary

## 0. Contract in one paragraph

`structure_pae_summary` consumes a dense `N × N` predicted-aligned-error matrix (loaded
by `NpyReader` or any reader that labels two residue axes) and reduces each **row** to
three numbers: the mean PAE over all columns, the maximum PAE over all columns, and the
fraction of columns below `threshold`. The output is a 2-D `[residue, statistic]` form
with one row per residue and the fixed statistic order `mean_pae`, `max_pae`,
`fraction_below`; the whole-matrix aggregates (`mean_pae` over row means, `median_pae`,
global `max_pae`) go to the form info. Units are Ångström. The matrix must be square,
finite and non-negative, and `threshold` must be strictly positive.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `structure_pae_summary` |
| kind | operator (Step, SDK protocol v3) |
| entry point | `src.task.step.steps.structure_pae_summary:StructurePaeSummaryStep` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| category | `Structure` |
| environment | `core` |
| canonical source | `src/task/step/steps/structure_pae_summary.py` (134 lines) |
| descriptor | `docs/ops-sop/_generated/descriptors/structure_pae_summary.json` |
| inputs arity | `1` |

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[row_dim, col_dim]`, default `["residue", "residue_b"]` | open: reader-supplied; used for the output row labels | 2-D numeric `N × N`, e.g. an `.npy` through `NpyReader` | yes | `structure_pae_summary: expected a PAE matrix with dims [residue, residue_b], got [...]` (`src/task/step/steps/structure_pae_summary.py:72-76`) |
| `out` | `["residue", "statistic"]` | axis 0: the input row labels, or `residue1…residueN` when the input carries none; axis 1: `mean_pae`, `max_pae`, `fraction_below` | 2-D numeric `float32`, `N × 3` | produced | — |

Axis-1 labels are the tuple `_STATISTICS = ("mean_pae", "max_pae", "fraction_below")`
(`src/task/step/steps/structure_pae_summary.py:11`) mapped to columns 0..2
(`:100-103`), so the column order is contractual.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `mean_pae` | `src/task/step/steps/structure_pae_summary.py:104-111` | no | mean of the per-row means, i.e. the mean of the whole matrix |
| `median_pae` | same | no | median of the per-row means — a robust global level |
| `max_pae` | same | no | global maximum of the matrix (max of the row maxima) |
| `threshold` | same | no | the cutoff used for `fraction_below` |
| `n_residues` | same | no | matrix order `N` |
| `missing_code` | same | no | `NaN`; no cell of the output is ever missing |

The export summary (`:115-120`) narrows this to `mean_pae`, `max_pae`, `threshold`,
`n_residues`; `median_pae` is available only in the form info.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `row_dim` | string | `"residue"` | axis name | no | the PAE row axis; also the axis whose labels become output row labels | wrong name → `expected ... with dims [...]` (`:72-76`) |
| `col_dim` | string | `"residue_b"` | axis name | no | the PAE column axis | same |
| `threshold` | number | `10.0` | schema `0`–`100`; **code requires > 0** | no | the Å cutoff of the `fraction_below` column | `structure_pae_summary: threshold must be positive` (`:70-71`) |
| `output` | string | `"pae"` | any context key | no | context key receiving the result form | — |

### threshold

`threshold` defines what "confident" means for the `fraction_below` column: the fraction
of column residues whose PAE *from this row* is strictly below the threshold. The
comparison is strict (`<`), so a matrix whose entries are exactly `threshold` yields a
zero fraction. Common choices are 5 Å (tight) and 10 Å (the default, and the cut used by
AlphaFold's own PAE plots). The schema advertises `minimum: 0` while the code rejects
zero — see §6 and §10.

### row_dim / col_dim

AlphaFold writes PAE as `[N_residues, N_residues]` with the **row** index being the
residue whose position is being predicted, and the column index the residue it is scored
against. The operator keeps that orientation: the row axis is aggregated, so `mean_pae[i]`
answers "how well is residue *i* placed relative to everything else".

## 4. Code logic (step by step)

1. **Input unpack** (`src/task/step/steps/structure_pae_summary.py:64`): exactly one form.
2. **Parameters** (`:65-68`): axis names, threshold, output key.
3. **Threshold guard** (`:70-71`): `threshold <= 0` is rejected before any data access.
4. **Dims guard** (`:72-76`): the two declared axes must match the form.
5. **Matrix and rank** (`:77-79`): the data is taken as `float`, and non-2-D input fails.
6. **Emptiness** (`:80-81`): zero-size matrices are rejected.
7. **Squareness** (`:82-85`): `N == M` is required.
8. **Finiteness and sign** (`:86-89`): `NaN`/`inf` and negative entries are rejected.
9. **Reduction** (`:91-94`): `mean(axis=1)`, `max(axis=1)`, `mean(matrix < threshold,
   axis=1)`, stacked in that order and cast to `float32`.
10. **Labels** (`:96`, `_row_labels` `:130-134`): the input row labels are reused when
    their count matches `N`, otherwise `residue1…residueN` placeholders are generated.
11. **Publication** (`:97-113`): fixed dims, statistic label map, info table, `validate()`.
12. **Summary and print** (`:114-124`): export dict and a one-line console summary
    including the matrix-wide fraction below threshold.

**Why the row labels matter.** A PAE matrix loaded from `.npy` usually carries no labels,
so the fallback names are positional. If the matrix came from a structure reader that
labelled the axes, those labels are preserved and the output can be joined to per-residue
metrics such as pLDDT by residue id.

## 5. Mathematics

### Definition

PAE is a `N × N` matrix of expected position errors in Ångström: entry `(i, j)` estimates
the error of residue `i`'s position when the prediction is aligned on residue `j`. It is
**asymmetric** — `PAE[i, j] ≠ PAE[j, i]` in general — because aligning on a different
anchor changes the frame in which residue *i* is judged.

### Per-row reductions implemented

For row `i` over `j = 1…N`:

```
mean_pae[i]        = (1/N) · Σ_j  PAE[i, j]
max_pae[i]         = max_j  PAE[i, j]
fraction_below[i]  = (1/N) · Σ_j  1[ PAE[i, j] < threshold ]
```

(`src/task/step/steps/structure_pae_summary.py:91-94`). The mean is the arithmetic mean
over columns, so it is dominated by the number of well-determined residues; the max is a
worst-case indicator and is much less stable; the fraction is a bounded `[0, 1]` score
that reads as "share of the chain that this residue is confident against".

### Whole-matrix aggregates

```
info.mean_pae   = mean_i mean_pae[i]           # equals the matrix mean
info.median_pae = median_i mean_pae[i]
info.max_pae    = max_i max_pae[i]             # equals the matrix max
```

(`:104-108`). Note that `median_pae` is the median of the **row means**, not the median of
all entries; for a symmetric-ish matrix the two are close, for a domain-swapped PAE they
can differ noticeably.

### Assumptions and interpretation

* Units are Ångström; PAE is a *model-reported* uncertainty, not a measured error.
* The reductions assume rows and columns index the same residue set in the same order —
  which the squareness check enforces.
* Interpretation bands for the per-residue mean: below ~5 Å confident, 5–10 Å
  moderate, above ~15 Å effectively unconstrained. The `fraction_below` at 10 Å above
  ~0.8 usually means the residue is well anchored in the complex.
* Known bias: a single badly placed loop inflates `max_pae` for every residue it is
  scored against, which is why the mean and the fraction are the more stable summaries.
* PAE is **not** pLDDT: pLDDT is per-residue and local, PAE is pairwise and
  frame-dependent. A high-pLDDT, high-PAE domain is a confidently built but
  mis-assembled domain.

## 6. Boundaries and failure modes

| precondition | why it is required | enforced at |
| --- | --- | --- |
| `threshold > 0` | a zero cutoff would make `fraction_below` meaningless | `src/task/step/steps/structure_pae_summary.py:70-71` |
| dims equal `[row_dim, col_dim]` | the axes are addressed by name | `:72-76` |
| 2-D matrix | PAE is a matrix, not a vector | `:78-79` |
| non-empty | nothing to reduce | `:80-81` |
| square | rows and columns must index the same residues | `:82-85` |
| finite entries | `NaN`/`inf` would poison every aggregate | `:86-87` |
| non-negative entries | PAE is an error magnitude | `:88-89` |

| verbatim error | condition |
| --- | --- |
| `structure_pae_summary: threshold must be positive` | `threshold` ≤ 0, including the schema-legal 0 (`:71`) |
| `structure_pae_summary: expected a PAE matrix with dims [residue, residue_b], got ['residue', 'residue']` | axis names do not match the parameters (`:73-76`) |
| `structure_pae_summary: expected a 2-D matrix, got shape (N,)` | 1-D or 3-D data (`:79`) |
| `structure_pae_summary: the PAE matrix is empty` | zero-size matrix (`:81`) |
| `structure_pae_summary: expected a square PAE matrix, got 100x98` | non-square (`:83-85`) |
| `structure_pae_summary: the PAE matrix contains non-finite values` | `NaN`/`inf` (`:87`) |
| `structure_pae_summary: the PAE matrix contains negative values` | negative entry (`:89`) |

**SILENT** — a wrong but non-failing result:

* **SILENT** a transposed matrix is accepted: the step only checks shape and sign, so
  feeding `PAEᵀ` produces plausible numbers that answer a different question (per-column
  instead of per-row confidence).
* **SILENT** placeholder labels: a `.npy` matrix has no labels, so the output rows are
  `residue1…residueN` and any downstream join by residue id silently mismatches unless
  the caller re-labels. The fallback is triggered purely by the label count
  (`:130-134`).
* **SILENT** `threshold = 0.0` is rejected by the code although the schema allows it —
  a caller who "legally" sets it gets a run failure, not a degraded result.
* **SILENT** a PAE matrix in **nanometres** (some pipelines write nm) passes every guard
  and yields values 10× too small; nothing in the operator knows the unit.

## 7. Complexity and resources

Let *N* be the matrix order.

* Validation: `O(N²)` — `isfinite`, `min`, and the square check each touch the whole
  matrix (`src/task/step/steps/structure_pae_summary.py:77-89`).
* Reductions: three passes over the matrix, `O(N²)` (`:91-93`).
* Space: `O(N²)` for the input (it arrives as one dense form) plus `O(N)` for the output
  and `O(N)` temporary vectors; the `matrix < threshold` comparison materialises one
  `N × N` boolean array, so peak usage is roughly `8N²` bytes for `float64` input plus
  `N²` bytes for the mask.
* Practical limit: `N = 1 000` → 8 MB, fine; `N = 5 000` → 200 MB, already an export
  problem. The per-residue output is `N × 3`, so the operator itself is cheap; the cost
  is carrying the matrix.

Port count: 1 input (limit 20) — the only way to exceed the limit does not exist here.

## 8. Environment, dependencies, resources

* **Environment**: `core` (shared runtime). No preparation step.
* **Python packages**: `numpy` only, plus `src.core` (`src/task/step/steps/structure_pae_summary.py:3-9`).
* **External binaries**: none. **GPU**: not used.
* **External resources**: none. The matrix is produced by an upstream reader — typically
  `NpyReader` on the `pae.npy` that ColabFold/AlphaFold writes next to its scores JSON, or
  a `colabfold_predict` scores artifact. The operator does not parse `scores.json`.
* **Degradation**: no environment to prepare; a wrong file shape fails at runtime with
  the messages of §6.

## 9. Recommended usage (verified recipes)

```json
{
  "schema_version": 2,
  "name": "PAE summary for a predicted model",
  "base_dir": "examples/quickstart",
  "nodes": [
    {"id": "pae", "kind": "source", "title": "PAE matrix",
     "source": {"reader": "NpyReader", "path": "data/pae.npy",
                "dims": ["residue", "residue_b"],
                "labels": {"residue": "auto", "residue_b": "auto"}}},
    {"id": "summary", "kind": "operator", "operator": "structure_pae_summary",
     "title": "PAE summary",
     "params": {"row_dim": "residue", "col_dim": "residue_b",
                "threshold": 10.0, "output": "pae"}}
  ],
  "edges": [
    {"id": "p-s", "source": "pae", "target": "summary",
     "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

| do | don't |
| --- | --- |
| declare both axes as `residue`/`residue_b` in the reader | let `NpyReader` invent unnamed axes — the dims guard then fails |
| read `info.mean_pae` and `info.median_pae` together | trust `info.max_pae` alone; one bad residue dominates it |
| pick `threshold` from the question (5 Å tight, 10 Å default) | set `threshold: 0` because the schema allows it |
| keep the matrix in the orientation the predictor wrote | transpose it "to have residues on columns" — the step cannot tell |

**Proving job**: `exec-d6297c8901d347b89bb658a6f262681d` (T03, step s7), status `ok`.
Preceding reader: `NpyReader` on the PAE array (or a reader that supplies residue labels).
Following exporter: `artifact_export` of the `N × 3` form.

## 10. Pitfalls

1. **`threshold must be positive` with a legal value.** Symptom: `threshold: 0` fails
   although `minimum: 0` in the schema. Root cause: `:70-71` rejects every value ≤ 0. Fix:
   use a positive cutoff; record the schema/code mismatch as a contract gap.
2. **Dims mismatch.** Symptom:
   `expected a PAE matrix with dims [residue, residue_b], got ['atom', 'field']`. Root
   cause: the reader labelled the array as a structure, not as PAE. Fix: set the reader
   dims explicitly.
3. **Non-square.** Symptom: `expected a square PAE matrix, got 100x98`. Root cause: a
   chain-filtered PAE (rows for the full model, columns for a subset). Fix: slice both axes
   upstream.
4. **NaN in the matrix.** Symptom:
   `the PAE matrix contains non-finite values`. Root cause: a padded matrix written with
   `NaN` for missing chains. Fix: `np.nan_to_num` upstream or feed the unpadded array.
5. **Positional labels.** Symptom: output rows named `residue1…`. Root cause: `.npy` has
   no labels (`:130-134`). Fix: attach labels in the reader, or join by index.
6. **Unit confusion.** A millimetre-scale mistake (nm vs Å) is invisible; check that the
   values are in the 0–30 range expected for PAE.

## 11. Pre-submit checklist

- [ ] `operon_context` shows one edge into `in-0`.
- [ ] The reader dims equal `row_dim`/`col_dim` exactly.
- [ ] `threshold` is positive.
- [ ] `operon_validate` ready.
- [ ] After the run: `info.n_residues` equals the matrix order, every
      `fraction_below` value lies in `[0, 1]`, and `mean_pae ≤ max_pae`.
- [ ] Sanity number: `info.mean_pae` must equal `matrix.mean()` computed independently;
      for a well-folded 76-residue model it is typically 3–8 Å.
- [ ] Expected output shape: `N × 3`, columns `mean_pae, max_pae, fraction_below`.

## 12. Evidence

| item | value |
| --- | --- |
| task | `T03-AlphaFold2-pLDDT-confidence` (step s7) |
| job | `exec-d6297c8901d347b89bb658a6f262681d` |
| status | `ok` |
| exported evidence | `export()` returns `mean_pae`, `max_pae`, `threshold`, `n_residues` (`src/task/step/steps/structure_pae_summary.py:115-120`) |
| console evidence | `[structure_pae_summary] {N} residues, mean PAE {x}, {p}% below {threshold}` (`:121-124`) |
| coverage | `docs/ops-sop/_generated/verified_usage.json`, key `structure_pae_summary` |

### Artifact checksums

| artifact | bytes | md5 | what it proves |
| --- | --- | --- | --- |
| `T03-AlphaFold2-pLDDT-confidence/results/req-14eb2ff88db8427f19913588/artifacts/exports/b640840cf20e458e8bfb1ecaa9cdc6c6/pae_ubq.csv` | 4576 | `ff237fb40689a2a89ed17598048ae73e` | PAE summary export, header `residue,mean_pae,max_pae,fraction_below` |

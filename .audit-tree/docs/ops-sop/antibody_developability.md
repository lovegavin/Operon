---
id: antibody_developability
kind: operator
title: Antibody developability panel
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.antibody_developability:AntibodyDevelopabilityStep
category: Machine Learning
env: core
verified_jobs: [exec-fe1e3c147cb94dd79f6b607e765d1947]
verified_tasks: [T02-GLP1R-ACTIVATE-VHH]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`antibody_developability` computes a fixed 12-column descriptive panel for each input
protein sequence — `length`, `molecular_weight`, `isoelectric_point`, `net_charge_ph6`,
`net_charge_ph7`, `n_cysteines`, `n_deamidation`, `n_isomerization`, `n_glycosylation`,
`longest_hydrophobic_run`, `hydrophobic_fraction`, `charge_asymmetry`
(`library/seed/src/task/step/steps/antibody_developability.py:16-29`) — and returns it as a
dense `[sequence, statistic]` `float32` form. It applies **no thresholds and no pass/fail
flags**: the panel is descriptive, and every interpretation (§5) is the caller's. Two
things routinely surprise users: there is **no oxidation column** (Met/Trp are not counted
as liabilities, only as hydrophobic residues), and deamidation is **only `NG` and `NS`**
(`:91`), so `NT`/`NA`/`ND` hot spots are invisible. Sequences whose residues are all
non-standard yield a row of `NaN`, not an error.

## 1. Identity and provenance

- kind `operator`, id `antibody_developability`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point
  `src.task.step.steps.antibody_developability:AntibodyDevelopabilityStep`.
- declaring module `library/seed/src/task/step/steps/antibody_developability.py`
  (190 lines); `provider = 'operon-core'` (`:104`), `protocol_revision = '3.7'`
  (`:110`), `protocol_version = 3` (`:113`).
- parameter sidecar
  `antibody_developability.AntibodyDevelopabilityStep.parameters.json` (`:106-108`);
  documentation sidecar `antibody_developability.AntibodyDevelopabilityStep.md`
  (`documentation.status = generated`).
- **reuses the protein property core**: `_MW`, `_charge`, `_isoelectric` are imported from
  `protein_properties` (`:12`), so pI and charge use exactly the same pKa table, the same
  60-step bisection and the same average residue masses documented in
  `docs/ops-sop/protein_properties.md`. This is deliberate and desirable: an antibody pI
  and a generic protein pI computed in one route are mutually consistent.
- shipped by the `seed` library bundle; **not** wired into any shipped route (grep finds no
  reference under `library/seed/routes`).
- related operators: `protein_properties` (5 generic columns, superset of columns 1-3),
  `antibody_numbering_kabat` (per-residue numbering; needed to say *where* a liability
  sits), `protein_charge_curve` (charge vs pH curve, not two points),
  `construct_sequence_qc` (QC rather than developability).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | `[sequence, position]` for a code form — the declared contract is **empty** (`numeric: False`, `info: {}`, `dims: []`, `library/seed/src/task/step/steps/antibody_developability.py:120-121`), so only the code's checks apply | sequence labels are copied to the output (`:164`) | `sequence_codes` + `info.alphabet_map`, or any form carrying `info.sequences` | yes, exactly 1 (`inputs_arity = 1`, `:133`) | `antibody_developability需要 1 个输入，请连接全部端口。` (`operon/planning/graph_compiler.py:228`) |
| out-0 | `[sequence, statistic]` (`:160-177`) | `statistic` = 12 labels in the fixed order of `STATISTICS` (`:16-29`, `:165-167`); sequence labels = input labels | dense `float32` (`:159`) | — | — |

Output `info` keys written (`library/seed/src/task/step/steps/antibody_developability.py:169-176`):

| info key | value | notes |
|----------|-------|-------|
| `missing_code` | `NaN` | one row can be all-NaN (§6 SILENT 1) |
| `n_sequences` | number of input rows | never smaller than the input — no row is dropped |
| `statistics` | `list(STATISTICS)` | lets a report assert column order |
| `low_ph` | resolved `low_ph` | echo of the parameter used for column 4 |
| `high_ph` | resolved `high_ph` | echo for column 5 |
| `hydrophobic_residues` | sorted unique set, joined | echo of `hydrophobic_residues`, **normalised** (upper-case, de-duplicated, sorted) so it may differ from the string you passed |

`info` keys **read**: `info.sequences` and `info.alphabet_map`, indirectly through
`ensure_sequence_codes` (`:148`) and `decode_sequences` (`:149`). Nothing else — the
operator does not consult `info.alphabet`, so a nucleotide form would be scored as protein
letters (see SILENT 4).

Export dict (`:180-186`): `n_sequences`, `statistics`, `mean_isoelectric_point`
(`np.nanmean` of column 2, `None` when the form is empty).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `sequence_dim` | string | `sequence` | dim present in the input | no | sequence axis for reading and for the output rows (`library/seed/src/task/step/steps/antibody_developability.py:140`, `:162`) | `sequence input expected [sequence, position], got …` |
| `position_dim` | string | `position` | dim present in the input | no | position axis for reading only (`:141`) | same |
| `low_ph` | number | `6.0` | 0–14 (schema); any float accepted | no | pH of `net_charge_ph6` (`:143`, `:88`) | none (`float()` raises `ValueError` on text) |
| `high_ph` | number | `7.4` | 0–14 (schema); any float accepted | no | pH of `net_charge_ph7` (`:144`, `:89`) | none |
| `hydrophobic_residues` | string | `AVILMFWY` | any subset of the 20 letters; case-insensitive; empty → default | no | residue set for `longest_hydrophobic_run` and `hydrophobic_fraction` (`:145-147`, `:155`) | none — unknown letters simply never match |
| `output` | string | `developability` | any step-unique name | no | output form name; unset → step name (`:142`) | none |

### low_ph / high_ph

They gate exactly two columns (`net_charge_ph6`, `net_charge_ph7`) and nothing else: pI is
always computed by bisection, and the column **names are hard-coded** with "6" and "7"
even when the values change. Setting `low_ph: 5.0` produces a `net_charge_ph6` column that
actually holds the charge at pH 5.0 — a silent mislabel to watch for in reports. Both
values are echoed in `info` (`:173-174`), which is the only reliable provenance.

### hydrophobic_residues

Resolved as `str(params.get(...) or "AVILMFWY").strip().upper()` (`:145-147`): an empty
string or `null` silently falls back to the default, spaces are stripped only at the ends,
and any character that is not one of the 20 residues is kept in the set but can never
match. The set affects columns 10 and 11 only (`:83`, `:97-98`); `n_*` counts and charges
are unaffected. `info.hydrophobic_residues` reports the effective set, sorted (`:175`).

## 4. Code logic (step by step)

1. Read params: dims, output name, the two pH values and the hydrophobic set
   (`library/seed/src/task/step/steps/antibody_developability.py:139-147`).
2. `ensure_sequence_codes(inputs[0], seq_dim, pos_dim)` (`:148`) then `decode_sequences`
   (`:149`) — raw `info.sequences` are upper-cased and re-encoded when needed; an existing
   code form passes through.
3. Per sequence, `developability_row(...)` (`:150-158`, implementation `:67-100`):
   `clean = "".join(aa for aa in sequence if aa in _MW)` (`:76`) drops every non-standard
   character; `length = len(clean)`; an empty result returns **twelve `NaN`s** (`:78-79`)
   rather than raising; `weight = Σ _MW − (length−1)·18.01524` (`:80`); `positives` =
   K+R, `negatives` = D+E (`:81-82`); `hydrophobic_count` (`:83`); then the twelve values
   in `STATISTICS` order (`:84-100`).
4. Rows are stacked into `float32` (`:159`); the `Form` is built with
   `dims=[seq_dim, "statistic"]`, input sequence labels, the 12 statistic labels, and the
   `info` block of §2 (`:160-177`).
5. `out.validate()` (`:178`), assignment (`:179`), export dict (`:180-186`), and a
   one-line stdout summary (`:187`).

Contract disagreements found while reading:

- The declared input contract is empty (`:120-121`), so nothing checks the alphabet or the
  dimension names before `run()`; all discovery happens in the helper chain.
- **No oxidation rule exists at all.** The docstring and the descriptor description
  (`:136`) mention "deamidation/isomerization/glycosylation motifs" but there is no
  `n_oxidation`; `M` and `W` enter only through the hydrophobic set (`:14`) and the mass
  table. A developability report that claims "oxidation sites: 0" from this panel is
  reporting an absence of computation, not an absence of liability.
- `n_isomerization` counts `DP + DG` (`:95`) with an in-code comment explaining that
  counting only `DP` reported zero for sequences flagged as `DG` hotspots (`:92-94`). The
  comment is the authority for why two motifs share one column.
- `charge_asymmetry` (`:99`) is computed from residue counts (K+R−D−E)/L, while
  `net_charge_*` come from the Henderson–Hasselbalch sum that also includes His and both
  termini (`protein_properties.py:30-49`). The two are **not** the same quantity and do
  not sum to zero at pI.
- The pI column is the only one that costs real time (§7): 60 bisection steps × O(L)
  charge evaluation per sequence.

## 5. Mathematics

All twelve columns for a cleaned sequence $s$ of length $L$ (residues restricted to the
20 standard letters, `library/seed/src/task/step/steps/antibody_developability.py:76`):

**1. `length`** $= L$ (`:77`, `:85`). Units: residues. Not the raw FASTA length when
non-standard letters are present.

**2. `molecular_weight`** $= \sum_{i=1}^{L} M_{s_i} - (L-1)\cdot 18.01524$ (`:80`), with
the **average** residue masses of `protein_properties._MW`
(`library/seed/src/task/protein_properties.py:13-18`; e.g. A 89.09, W 204.23) and one
water lost per peptide bond. Units: Da (g/mol). Assumptions: neutral termini, no
disulfides, no PTMs, no N-terminal formylation; monoisotopic mass is *not* computed, so
MS comparisons differ by ~0.5 Da at 15 kDa. The constant 18.01524 appears here and as
18.0153 in `_protein_qc_utils` (`library/seed/src/task/step/steps/_protein_qc_utils.py:18`)
— a 1e-4 Da inconsistency, irrelevant at report precision.

**3. `isoelectric_point`** — the pH at which the Henderson–Hasselbalch charge is zero,
solved by 60-step bisection on $[0,14]$ (`protein_properties.py:52-60`), with

$$ Q(\mathrm{pH}) = \frac{1}{1+10^{\mathrm{pH}-9.69}}
   - \frac{1}{1+10^{2.34-\mathrm{pH}}}
   + \sum_{a\in\{K,R,H\}} \frac{n_a}{1+10^{\mathrm{pH}-\mathrm{p}K_a}}
   - \sum_{a\in\{D,E,C,Y\}} \frac{n_a}{1+10^{\mathrm{p}K_a-\mathrm{pH}}} $$

and pKa values C 8.18, D 3.65, E 4.25, H 6.0, K 10.53, R 12.5, Y 10.07, N-term 9.69,
C-term 2.34 (`protein_properties.py:25-27`). Units: pH. Guards: the bisection always
returns a value in $[0,14]$; a sequence with no ionisable side chains returns
$\approx 6.02$, the midpoint of the two terminal pKa values — chemically meaningless but
not flagged. Interpretation: a VHH typically lands at 8–9; **no threshold is applied**.
Assumptions: all ionisable groups treated as independent, no electrostatic coupling, no
metal/ligand binding, no PTM charges. Bias: this pKa set is the Bjellqvist/ExPASy-style
table, *not* the EMBOSS default set used by `_protein_props.PKA` (N-term 8.60, C-term
3.60, D 3.90, E 4.10, C 8.50, K 10.80), so the same sequence can differ by 0.2–0.5 pH
between operators; compare within one convention only.

**4–5. `net_charge_ph6`, `net_charge_ph7`** $= Q(\texttt{low\_ph})$,
$Q(\texttt{high\_ph})$ (`:88-89`) with the same $Q$. Units: elementary charges per
molecule ($\approx$ net $e$). Guards: none; a nucleotide sequence would be scored on
whatever letters coincide with protein codes. Interpretation: positive = net basic;
typical VHH at pH 7.4 is slightly positive. **The column names do not follow the
parameters** (§3).

**6. `n_cysteines`** $= \#\{i : s_i = C\}$ (`:90`). Units: sites. Counts free and
disulfide-bonded cysteines alike, and does not pair them; a VHH with the canonical
two-framework-cysteine disulfide shows 2, an unpaired extra Cys shows as +1.

**7. `n_deamidation`** $= \#\{i : s_i s_{i+1} \in \{NG, NS\}\}$ (`:91`) via `count_motif`,
which counts **overlapping** occurrences (`:32-40`). Units: sites. Deamidation of Asn is
sequence-context dependent; the classical high-risk motifs are `NG`, `NS`, `NT`, `NA`,
`NH`, `NN`, and `DG`-adjacent Asn. This operator implements only the two strongest, so it
**undercounts** (see SILENT 2). No rate constant, no pH/temperature model.

**8. `n_isomerization`** $= \#\{DP\} + \#\{DG\}$ (`:95`, overlapping). Units: sites.
Asp isomerisation is fastest at `DG` (succinimide via the Gly amide) and slower at `DP`;
both are counted in one column, so the number mixes high-risk and low-risk sites. No
distinction is exported.

**9. `n_glycosylation`** $= \#\{i : s_i = N,\ s_{i+1} \neq P,\ s_{i+2}\in\{S,T\}\}$
(`:43-51`, `:96`). Units: sequons. This is the canonical N-X-S/T sequon with the
proline exclusion; it does **not** check that the sequon is solvent-exposed, nor whether
the protein is secreted, so most hits are false positives for actual glycosylation in a
bacterial or cell-free expression system.

**10. `longest_hydrophobic_run`** $= \max\{ \ell : \exists i,\ s_i..s_{i+\ell-1} \subseteq H \}$
(`:54-64`, `:97`) with $H$ = `hydrophobic_residues` (default `{A,V,I,L,M,F,W,Y}`,
`:14`). Units: residues. Interpretation: a run of ≥ 5–6 is a crude aggregation/CDR-H3
hydrophobicity flag; the operator applies no cutoff.

**11. `hydrophobic_fraction`** $= |\{i : s_i \in H\}| / L$ (`:83`, `:98`). Dimensionless,
$[0,1]$. Typical globular domains 0.30–0.40; a value > 0.45 suggests exposed greasy
patches but is not a prediction.

**12. `charge_asymmetry`** $= (N_K + N_R - N_D - N_E)/L$ (`:81-82`, `:99`).
Dimensionless, roughly $[-0.15, 0.15]$. Ignores His and the termini, so it is a
*composition* index, not a charge; it is invariant to pH. Positive = basic bias.

Common assumptions across the panel: one sequence = one folded domain; no PTMs,
disulfides, metals, ligands or quaternary structure; no structure, no surface exposure and
no expression system is known. Every column is a sequence proxy, not a measurement, and
none of them is a decision rule.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
|---|---|
| exactly one input port | graph compile error |
| input is a 2-D sequence form | `StepError` from `decode_sequences` |
| `info.alphabet_map` present for code forms | `StepError` |
| at least one residue survives `aa in _MW` | that row becomes twelve `NaN`s, no error |
| unique sequence labels | duplicate names collapse the label dict; `out.validate()` rejects |
| `low_ph`/`high_ph` numeric | `ValueError` from `float()` |
| `hydrophobic_residues` is text | always accepted; unknown letters silently never match |

| error message (verbatim) | cause | fix |
|---|---|---|
| `antibody_developability需要 1 个输入，请连接全部端口。` | wrong edge count (`operon/planning/graph_compiler.py:228`) | connect exactly one producer |
| `sequence input must be 2D, got ndim=3` | a design/structure form wired directly (`library/seed/src/task/step/steps/_sequence_common.py:47`) | bridge through `FastaReader` |
| `sequence input expected [sequence, position], got [...]` | dim names differ from the params (`_sequence_common.py:50-52`) | align `sequence_dim`/`position_dim` |
| `sequence input is not a sequence_codes Form` | plain text form (`_sequence_common.py:54`) | pass a reader output |
| `sequence input has no info.alphabet_map` | hand-built code form (`_sequence_common.py:57`) | rebuild through `encode_sequences` |
| `... contract: labels.sequence 需要 ...` / `output dimension order differs from declaration` | duplicate/mismatched labels, or a form assembled by hand (`src/core/contracts.py:186`, `:405`) | unique FASTA ids; rebuild via the operator |

Silent-wrong-answer boundaries:

1. **SILENT** — a sequence with no standard residue (e.g. all `X`, or a nucleotide string
   of `A/C/G/T` letters that decode to protein codes) yields
   `[NaN] * 12` (`library/seed/src/task/step/steps/antibody_developability.py:76-79`); the
   row is present with plausible column names and no error.
2. **SILENT** — deamidation undercount: only `NG`/`NS` (`:91`), so `NT`/`NA`/`ND`/`NN`
   sites are reported as 0. A sequence with a real `NTS` motif shows `n_deamidation = 0`
   and `n_glycosylation = 1` — the same Asn appears as a glycosylation site but not as a
   deamidation risk.
3. **SILENT** — `net_charge_ph6`/`net_charge_ph7` are named after pH 6 and 7.4 but
   computed at `low_ph`/`high_ph` (`:143-144`, `:88-89`); changing the parameters
   mislabels the columns.
4. **SILENT** — no alphabet check: a nucleotide form (`alphabet: dna`) is decoded to
   letters that are valid protein codes (`A`, `C`, `G`, `T` → `T` is threonine), producing
   a straight-faced protein panel for DNA.
5. **SILENT** — `hydrophobic_residues` with typos (`"AVILMFWZ"`) still produces numbers;
   `Z` can never match, and `hydrophobic_fraction` silently drops that letter's share.
6. **SILENT** — `mean_isoelectric_point` uses `np.nanmean` (`:184`), so all-NaN rows are
   skipped and the mean looks clean even when half the rows are unusable.

## 7. Complexity and resources

- Time: $O(L)$ per statistics sweep, but **pI dominates**: 60 bisection iterations ×
  O(L) charge evaluation ≈ $60L$ operations per sequence
  (`protein_properties.py:52-60`), versus $O(L)$ for the other eleven columns. A
  10 000-sequence VHH FASTA (~120 aa each) is of order $10^8$ Python-level operations,
  i.e. minutes.
- Space: `float32` $n_{seq}\times12$ = 48 B per sequence, plus the decoded strings and the
  `info` lists. No matrix, no alignment, no structure.
- `estimate_memory` is declared as `'estimate_memory'` (`:130`) but the class does not
  override it, so the engine default estimate is used; large FASTA inputs are admitted on
  the generic estimate.
- Port cap 20 (`operon/planning/graph_models.py:67`); uses 1 input, 1 output.
- GPU: not supported (`supports_cuda: False`, `:129`). No thread or `cpu` parameter; the
  work is pure Python and single-threaded.

## 8. Environment, dependencies, resources

- environment `core`; the only third-party import is `numpy`
  (`library/seed/src/task/step/steps/antibody_developability.py:4`), plus internal
  `src.core`, `_protein_common`, `_sequence_common` and `protein_properties`.
- descriptor `dependencies`: `numpy>=1.24` (`:131`); `dependency_imports: []` — nothing is
  import-checked at validation time.
- external resources: none — no weights, no Pfam, no ANARCI database, no network, no GPU.
- prepare command: none (core environment). `operon_workflow_check_environment` passes as
  soon as `core` imports numpy.
- degradation: none; there is no optional path and no fallback. The only graceful
  degradation is the all-NaN row (§6 SILENT 1).

## 9. Recommended usage (verified recipes)

Minimal valid graph — VHH FASTA in, 12-column panel out:

```yaml
sources:
  vhh:
    path: input/vhh.fasta
    dims: [sequence, position]
    labels: {sequence: builtin, position: auto}
    reader: FastaReader
steps:
  - name: antibody_developability
    inputs: [vhh]
    params: {sequence_dim: sequence, position_dim: position,
             low_ph: 6.0, high_ph: 7.4,
             hydrophobic_residues: AVILMFWY, output: developability}
  - name: export_results
    inputs: [developability]
    params: {format: csv, filename: developability}
```

Proving job: `exec-fe1e3c147cb94dd79f6b607e765d1947` (`T02-GLP1R-ACTIVATE-VHH`, step
`s7`) ran the panel on **8 sequences** and the recorded note confirms **12 statistics** —
i.e. the column set and row count are field-verified. The numeric values themselves are not
recorded in the verified-usage file, so treat individual pI/charge numbers as
code-reviewed, not field-verified.

| do | don't |
|---|---|
| interpret the panel column by column, with the caveats of §5 | present it as a pass/fail developability score — there are no thresholds |
| keep `low_ph`/`high_ph` at their defaults, or relabel columns yourself | change them and keep the `net_charge_ph6`/`net_charge_ph7` names |
| join with `antibody_numbering_kabat` to locate a liability | infer liability positions from the counts |
| check `info.hydrophobic_residues` before comparing fractions across runs | assume the default set was used |
| use `protein_properties` for generic protein QC | use this panel as a substitute for it (no GRAVY/aromaticity) |

Reader before: `FastaReader` (`[sequence, position]`). Exporter after:
`export_results` (`format: csv`) — the output is flat and labeled; for multiple
antibodies, one CSV row per sequence with 12 numeric columns.

## 10. Pitfalls

1. **Symptom:** the report says "0 oxidation sites" for a Met/Trp-rich CDR.
   **Root cause:** no oxidation statistic exists; `M`/`W` are only hydrophobic-set members
   (`library/seed/src/task/step/steps/antibody_developability.py:14`, `:16-29`).
   **Fix:** compute Met/Trp counts from `protein_composition` and interpret them yourself.
   `zh:` 本算子没有氧化位点列，M/W 只作为疏水残基参与统计。
2. **Symptom:** an `NTS` motif shows `n_deamidation = 0`.
   **Root cause:** only `NG` and `NS` are counted (`:91`).
   **Fix:** do not use this column as a complete deamidation scan; combine with a motif
   scan or count `N[GSTANH]` yourself.
3. **Symptom:** pI differs by 0.3 from an EMBOSS `iep` result.
   **Root cause:** a different pKa table and terminal values
   (`protein_properties.py:25-27`; compare `_protein_props.PKA` N-term 8.60/C-term 3.60).
   **Fix:** state the convention; never mix pI values from the two operators in one table.
4. **Symptom:** `net_charge_ph6` looks like pH 5 charge.
   **Root cause:** the column names are hard-coded while the pH comes from `low_ph`
   (`:143`, `:88`).
   **Fix:** keep defaults, or rename columns in the report and cite `info.low_ph`.
5. **Symptom:** a row of `NaN`s in the CSV with no error.
   **Root cause:** cleaning removed every residue (`:76-79`).
   **Fix:** validate the FASTA (non-standard letters are dropped silently).
6. **Symptom:** `charge_asymmetry` and `net_charge_ph7` disagree in sign.
   **Root cause:** the asymmetry index excludes His and termini (`:81-82`, `:99`) while the
   charge includes them (`protein_properties.py:30-49`).
   **Fix:** treat them as different quantities; do not convert one into the other.
7. **Symptom:** a DNA form produces a protein panel.
   **Root cause:** no alphabet check in the empty input contract (`:120-121`).
   **Fix:** validate the upstream alphabet yourself.

## 11. Pre-submit checklist

- [ ] `operon_validate` passes; one edge into `in-0`; input is `[sequence, position]`.
- [ ] output is `[n, 12]` `float32` with exactly the `STATISTICS` labels in order.
- [ ] `info.statistics` matches the CSV header you expect.
- [ ] if `low_ph`/`high_ph` were changed, the report relabels those columns.
- [ ] `info.hydrophobic_residues` equals the set you intended.
- [ ] no all-NaN rows (`n_sequences` matches the FASTA record count, but check for NaN).
- [ ] sanity: poly-`A` 10-mer → `length 10`, `molecular_weight ≈ 728.8`,
      `isoelectric_point ≈ 6.02` (termini only), `charge_asymmetry 0.0`,
      `n_cysteines 0`, `hydrophobic_fraction 1.0` (A is in the default set),
      `longest_hydrophobic_run 10`.
- [ ] a sequence with one `NGS` motif → `n_glycosylation 1`, `n_deamidation 1` (NG), and
      with `DGP` → `n_isomerization 1`.

## 12. Evidence

- `exec-fe1e3c147cb94dd79f6b607e765d1947` (`T02-GLP1R-ACTIVATE-VHH`, step `s7`): 8
  sequences → developability panel with 12 statistics, as recorded in
  `docs/ops-sop/_generated/verified_usage.json`.
- Exported panel on disk at
  `T02-GLP1R-ACTIVATE-VHH/results/req-dc82db66580ffae4c377f6bd/artifacts/exports/abbd081e057a49ea95a41680506a4ede/t02_developability.csv`:
  1362 B, md5 `01260a755ba8a9b2e15afd3929c1ec0d`, 8 rows x 13 columns, header exactly
  `sequence,length,molecular_weight,isoelectric_point,net_charge_ph6,net_charge_ph7,n_cysteines,n_deamidation,n_isomerization,n_glycosylation,longest_hydrophobic_run,hydrophobic_fraction,charge_asymmetry`
  (`sequence` plus the 12 `STATISTICS` labels in declaration order).
- Values in that panel: net charge pH 6 from -1.7729 to -9.7336, pH 7.4 from -1.9982 to
  -9.9987; `n_cysteines` 0 on six rows and 1 on two; `n_deamidation`, `n_isomerization`
  and `n_glycosylation` all 0; `longest_hydrophobic_run` 3-9; `hydrophobic_fraction`
  0.4483-0.621; `charge_asymmetry` -0.03448..-0.17241. Every design is acidic and none
  carries a motif liability; the panel reports counts, it does not pass a verdict.
- Failure observed on the text path: `exec-f641db0b04b94e46a8a3f36efb0d44a8` (6/32)
  failed with `antibody_developability input 1 (sequences_0) contract: 需要维度 sequence; 需要维度 position; 缺少 info.representation; 缺少 info.alphabet`;
  a raw FASTA/`sequence_text` source must pass through `FastaReader` first.
- Non-default `low_ph`/`high_ph` or `hydrophobic_residues`: **UNVERIFIED** by any job.
- md5 of an exported panel: not recorded.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `antibody_developability`.

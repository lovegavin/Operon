---
id: antibody_numbering_kabat
kind: operator
title: Kabat numbering
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.antibody_numbering_kabat:AntibodyNumberingKabatStep
category: Machine Learning
env: core
verified_jobs: [exec-02ec0e8470724335ab54fa824b960964]
verified_tasks: [T02-GLP1R-ACTIVATE-VHH]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`antibody_numbering_kabat` maps a **VH/VHH single-domain protein sequence** onto a
133-position Kabat reference table and returns a per-residue `[position, statistic]`
`float32` form with four numeric columns — `kabat_number`, `insertion_index`,
`region_index`, `is_cdr` (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:154`)
— while the human-readable Kabat codes (`"52A"`), residues, region names and region
spans travel in `info` and in the position labels
(`library/seed/src/task/step/steps/antibody_numbering_kabat.py:361-382`). Numbering is
**not** done by ANARCI at run time: the 133 codes were copied from ANARCI/abnumber 0.4.4
once and are aligned locally with a Biopython global BLOSUM62 alignment
(`:15-17`, `library/seed/src/task/step/steps/antibody_cdr_kabat.py:38-78`). The operator
has three honest output modes — one complete domain (`mode=complete_domain`), a short
fragment (`mode=partial_fragment`, no CDR lengths), and a per-sequence CDR-length summary
when the input holds more than one sequence (`output_mode=per_sequence_summary`). Non-VH
inputs (light chains, nanobodies lacking the anchors, arbitrary proteins) are rejected by
motif/identity guards, or — below 80 residues — degraded to an all-unmapped fragment.

## 1. Identity and provenance

- kind `operator`, id `antibody_numbering_kabat`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.task.step.steps.antibody_numbering_kabat:AntibodyNumberingKabatStep`.
- declaring module `library/seed/src/task/step/steps/antibody_numbering_kabat.py`
  (584 lines); `provider = 'operon-core'`
  (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:275`),
  `protocol_revision = '3.7'` (`:278`), `protocol_version = 3` (`:281`).
- parameter sidecar
  `antibody_numbering_kabat.AntibodyNumberingKabatStep.parameters.json` (`:276`);
  documentation sidecar `antibody_numbering_kabat.AntibodyNumberingKabatStep.md`
  (`documentation.status = generated`).
- **runtime dependencies**: `numpy` and `biopython` (`:320`), the latter only for
  `Bio.Align.PairwiseAligner` and the bundled `BLOSUM62`
  (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:38-52`). There is **no**
  `anarci`/`abnumber` import anywhere: the static code table
  `_TEMPLATE_KABAT_CODES` (`:18-152`) is the only trace of ANARCI.
- reuses `_template_mapping` and `kabat_regions` from the sibling step module
  `library/seed/src/task/step/steps/antibody_cdr_kabat.py:55-171` (the CDR-boundary
  operator), whose reference template is the Kabat-numbered VHH from PDB **1MEL**
  (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:18-22`).
- shipped by the `seed` library bundle; **not** wired into any shipped route
  (grep of `library/seed/routes` finds no reference), so it is used through user routes.
- easy-to-confuse operators: `antibody_cdr_kabat` (returns the seven region spans, not
  per-residue numbering), `antibody_developability` (liability motifs on the same input),
  `protein_properties` (generic protein statistics, no numbering).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | `[sequence, position]` for a code form — but the declared contract is **empty** (`dims: []`, `info: {}`, `numeric: False`, `library/seed/src/task/step/steps/antibody_numbering_kabat.py:293-304`), so only the code's own checks apply | sequence labels become row labels; order is re-sorted by label index (`:337-338`) | `sequence_codes` + `info.alphabet_map`, or any form carrying `info.sequences` | yes, exactly 1 (`inputs_arity = 1`, `:322`) | `antibody_numbering_kabat需要 1 个输入，请连接全部端口。` (`operon/planning/graph_compiler.py:228`) |
| out-0 (single sequence) | `[position, statistic]` — the axis is hard-coded `"position"`, **not** `position_dim` (`:363`) | `position` label = `"<seq>:<kabat_code>"`, e.g. `VH1:52A` (`:365-368`); `statistic` = `{kabat_number: 0, insertion_index: 1, region_index: 2, is_cdr: 3}` (`:154`, `:369`) | dense `float32`, 4 columns (`:349-360`) | — | — |
| out-0 (multi sequence) | `[sequence_dim, statistic]` (`:531`) | `statistic` = `{cdr1_len: 0, cdr2_len: 1, cdr3_len: 2, n_numbered: 3}` (`:156`, `:536-539`) | dense `float32`, `NaN` for unnumbered rows (`:541`) | — | — |

`info` keys **written** (single sequence, complete domain — `:371-382`):

| info key | value | notes |
|----------|-------|-------|
| `sequence` | the cleaned input | uppercase, stripped (`:226`) |
| `n_residues`, `n_numbered` | `len(rows)` | equal by construction — every input residue gets a row (`:373-374`) |
| `domain_complete` | `True` | `:375` |
| `mode` | `"complete_domain"` | `:376` |
| `kabat_codes` | `["1", "2", …]` | one entry per residue (`:377`) |
| `residues` | `["D", "V", …]` | `:378` |
| `regions` | `["FR1", …]` or `"unassigned"` | `:379`, `:263` |
| `region_spans` | `{FR1: [s, e], …}` | 1-based closed (`:380`) |
| `n_cdr` | count of `is_cdr == 1` | `:381` |

Fragment mode writes `region_spans: {}`, `cdr_lengths: {CDR1: None, CDR2: None,
CDR3: None}`, `n_cdr: 0`, `mode: "partial_fragment"` (`:444-456`); multi-sequence mode
writes `output_mode: "per_sequence_summary"`, `n_numbered_sequences`, `region_spans` per
sequence, `failed_sequences`, `partial_sequences` (`:540-552`). Export dicts mirror these
(`:385-398`, `:459-473`, `:566-578`).

`info` keys **read**: `info.sequences` and `info.alphabet_map` (through
`ensure_sequence_codes` / `decode_sequences`, `:333-334`); nothing else. Region names are
*not* an input key — the labels come from the sequence itself.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `sequence_dim` | string | `sequence` | dim present in the input | no | sequence axis for reading (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:329`) | `sequence input expected [sequence, position], got …` |
| `position_dim` | string | `position` | dim present in the input | no | position axis for reading (`:330`) — **ignored** for the output, which is always `"position"` (`:363`, `:439`) | same |
| `output` | string | unset (`null`) | any step-unique name | no | output form name; `None` → step name (`:331`, `:384`, `:458`, `:565`) | none |

There are no scheme, species, chain-type or CDR-definition parameters: the scheme is
Kabat by construction, the chain type is VH/VHH, and the CDR boundaries are the
anchor-based ones of `antibody_cdr_kabat`. A route that needs IMGT/Martin numbering or a
light chain must not use this operator.

## 4. Code logic (step by step)

1. Resolve `sequence_dim`, `position_dim` (strip, fall back to defaults) and `output`
   (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:329-331`).
2. `ensure_sequence_codes(inputs[0], …)` then `decode_sequences(...)`
   (`:333-334`), and reject an empty form with
   `antibody_numbering_kabat: the input form has no sequences` (`:335-336`).
3. Sort the sequence labels by their index (`:337-338`) — the row order of the output
   always follows the reader's label order, never dictionary insertion order.
4. Branch on sequence count (`:339-346`):
   - `> 1` → `_run_multi_sequence` and return (`:339-343`);
   - `== 1` and `len < _COMPLETE_DOMAIN_LENGTH = 80` → `_run_fragment` and return
     (`:344-346`, constant at `:159`);
   - otherwise → complete-domain numbering.
5. Complete domain (`:347`): `rows, spans = numbering_rows(sequence)`. Inside
   `numbering_rows` (`:221-269`):
   - empty sequence → `StepError` (`:228`);
   - `mapping, identity = _template_mapping(cleaned)` (`:229`); `identity` is **unused**
     here but the call is the alignment gate — no mapping at all →
     `the sequence does not align to the reference VH/VHH template` (`:230-234`);
   - `lookup, spans = _region_lookup(cleaned)` (`:235`), which runs `kabat_regions`
     (anchor + identity guards, `library/seed/src/task/step/steps/antibody_cdr_kabat.py:81-171`)
     and inverts it into `position → region index` (`:163-172`);
   - per query index (`:240-266`): a mapped residue takes
     `_TEMPLATE_KABAT_CODES[template]` and `insertion_index = len(code) - len(digits)`;
     an **unmapped** residue takes an invented code `f"{number}{letter}"` with
     `number = max(previous + 1, 1)` and `letter = chr(ord('A') + insertion - 1)`
     (`:242-246`);
   - region comes from the lookup (`:254`), name from `REGIONS` (`:263`), `is_cdr` from
     the `"CDR"` substring (`:264`);
   - an empty result → `no residue could be numbered` (`:267-268`).
6. Rows are stacked into `float32` with the four statistics in fixed order
   (`:349-360`); the `Form` is built with `dims=["position","statistic"]`, position
   labels `"<seq>:<code>"`, statistic labels from `_STATISTICS` (`:361-370`), `info` as
   in §2 (`:371-382`), and the export dict is filled (`:385-398`).
7. Fragment path `_run_fragment` (`:401-477`): `_fragment_rows(sequence)` (`:183-217`)
   tries `numbering_rows` inside `try/except StepError` and, on failure, emits one row
   per input residue with `kabat_number = -1`, `insertion_index = -1`, `kabat_code = ""`,
   `region_index = -1`, `region = ""`, `is_cdr = 0` (`:197-217`). Position labels use
   `"<label>:<code>"` or `"<label>:-<position>"` when there is no code, with `#index`
   disambiguation (`:430-436`). CDR lengths are `None` in the export (`:467-472`).
8. Multi path `_run_multi_sequence` (`:479-581`): per sequence, `< 80` residues →
   fragment row `[NaN, NaN, NaN, mapped]` (`:494-505`); a `StepError` from
   `numbering_rows` → `failed_sequences` and row `[NaN, NaN, NaN, 0.0]` (`:506-512`);
   success → `[cdr1_len, cdr2_len, cdr3_len, len(residue_rows)]` (`:516-521`). If
   **nothing** was numbered and there were no fragments → `none of the N input sequences
   align to the Kabat template` (`:523-527`). Only then is the summary form built
   (`:528-553`).

Contract disagreements found while reading:

- **The fragment mode can never number anything.** `_fragment_rows` is only reached for
  `len(sequence) < 80` (`:344`), and `numbering_rows` unconditionally calls
  `kabat_regions`, which itself raises for `len < 80`
  (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:86-90`). The exception is
  caught (`:195-196`), so every fragment row is unmapped and `n_numbered` is always `0`.
  The docstring's promise to "keep whatever template mapping exists" (`:410-413`) is
  therefore not implemented — the mapping is thrown away with the exception.
- **Insertion codes use the template index, not the Kabat number.**
  `number = max(previous + 1, 1)` (`:244`) where `previous = template` is the 0-based
  index into the 133-code table (`:249`). The index equals the Kabat number only for the
  first 52 codes; after the `52A`/`82A-C`/`100A-P` insertions the index runs ahead, so an
  unalignable residue after `"100"` (index 103) is labelled `"104A"` instead of a Kabat
  `100`-series code. Silent, plausible-looking, wrong.
- **`position_dim` is ignored on output** (`:363`, `:439`), while `sequence_dim` *is*
  honoured in multi mode (`:531`). Same operator, two different dim-naming rules.
- **`n_numbered` has two meanings**: number of residues in single mode (`:374`), number
  of *mapped* residues in fragment mode (`:447`) and number of *residues* again for a
  complete domain in multi mode (`:520`). Compare `n_numbered_sequences` (count of
  successful sequences, `:544`) before using either.
- Errors raised inside `kabat_regions` keep the **`antibody_cdr_kabat:` prefix**
  (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:85-169`) even though the user
  ran `antibody_numbering_kabat` — a support-ticket trap.

## 5. Mathematics

### 5.1 Template alignment

The reference is a 133-residue Kabat-numbered VHH (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:18-22`),
and the codes in the numbering table are the ANARCI Kabat codes for exactly those 133
columns (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:15-17`):
`1…52, 52A, 53…82, 82A, 82B, 82C, 83…100, 100A…100P, 101…113`.

The alignment is a **global** pairwise alignment of template $T$ against query $Q$ with
BLOSUM62, gap-open $-10$, gap-extend $-0.5$ and free end gaps
(`library/seed/src/task/step/steps/antibody_cdr_kabat.py:38-52`):

$$ \max_{A}\ \sum_{(i,j)\in A} \mathrm{BLOSUM62}(T_i, Q_j)
   \;-\; 10\cdot \#\text{gaps} \;-\; 0.5\cdot \#\text{extensions} $$

Only the aligned blocks are used: for each block, positions are paired one-to-one
(`:65-76`), giving a partial injective map
$\pi:\{0..132\}\rightharpoonup\{0..|Q|-1\}$. Sequence identity is computed **over the
aligned columns only**:

$$ \mathrm{id} = \frac{\#\{(i,j)\in\pi : T_i = Q_j\}}{\max(|\pi|, 1)} $$

(`:67-78`), and the CDR-boundary helper refuses anything below
`MIN_TEMPLATE_IDENTITY = 0.55` (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:35`,
guard at `:108-114`). Note what this means: a 60-residue fragment mapping to 60 template
columns with 35 identities scores 58 %, while a 130-residue domain with 70 identities
scores 54 % and is rejected — identity is *not* normalised by query length, so short
high-similarity fragments pass and long divergent ones fail.

### 5.2 Residue numbering

With `inverse = {query: template}` (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:236`):

- mapped query position $j$: `code = TABLE[π⁻¹(j)]`, `kabat_number` = digits of the code
  (`"52A" → 52`), `insertion_index` = number of trailing non-digits (`"52A" → 1`,
  `"1" → 0`) (`:247-253`).
- unmapped query position: insertion counter $k$ increments per consecutive unmapped
  residue; `number = max(prev+1, 1)` (prev = template index of the last mapped residue),
  `code = f"{number}{chr(65+k-1)}"` and `insertion_index = k-1` (`:242-246`).
- `region_index` is 1-based over `REGIONS = (FR1, CDR1, FR2, CDR2, FR3, CDR3, FR4)`
  (`:160`), 0 when unassigned; `is_cdr = 1` iff the region name contains `CDR`
  (`:262-264`).

Assumptions and guards:

- The scheme is **Kabat**, which inserts letters in `CDR-H1` (`52A-C`), `FR3`
  (`82A-C`) and `CDR-H3` (`100A-K` in most tables, `100A-P` here). It is not IMGT
  (which uses `111A/112A…`) and not Chothia/Martin; the same residue gets different
  labels under those schemes.
- Only **VH/VHH** is supported. The anchor motifs (`LSC` at Cys22, `W[YFVALI]RQ` for FR2,
  `AINMGGGITYYADSVKG` for CDR-H2, `RFTIS` for FR3, `WG[QK]GT` for FR4) come from
  camelid/classic VH domains (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:23-32`);
  a kappa/lambda light chain or a T-cell receptor fails the identity or motif guards.
- **CDR1 boundary** = Cys22 + 9 (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:25`,
  `:97-98`), i.e. Kabat 31, and ends one residue before the `W…RQ` motif (`:99-106`).
  **CDR3** starts at the first `C` between FR3 and the `WGxG` motif plus 3 (Kabat 95,
  `:26`, `:138-145`) and ends one residue before `WGxG`. **FR4** is 11 residues
  (`:27`, `:151`). These are sequence-anchor rules, not alignment columns — they survive
  unusual CDR lengths as long as the anchors exist.
- **CDR2** *is* alignment-based: the query indices mapped from the template's CDR2 span
  are taken, then trimmed to the first `RFTIS` (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:115-129`).
  So CDR2 boundaries depend on alignment quality while CDR1/CDR3 depend on motifs; a
  single mis-aligned residue shifts only CDR2.
- Units: `kabat_number` and `region_index` are dimensionless integers held as `float32`
  (`:359`); `-1` marks "not numbered" in the fragment path (`:202-212`), never `0`.
  `insertion_index` is 0 for a plain code and $k$ for the $k$-th inserted residue, so
  `52A` has `insertion_index = 1` — it is *not* the Kabat insertion letter position in
  the ANARCI sense (where `100A…100P` are their own columns with index 1…16).
- Interpretation: the output is a **per-residue** table, not a numbering *table* with
  gaps. To render an aligned Kabat table (133 rows with dashes) you must re-index by
  `kabat_number` + `insertion_index` yourself, using `info.kabat_codes`.
- Bias: because insertions are only invented when a residue cannot be aligned at all,
  a domain whose H3 loop is longer than the 16 `100A…100P` columns of the template gets
  invented codes with the wrong number (`:244`) — exactly where numbering matters most.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
|---|---|
| exactly one input port | graph compile error |
| input is a form with 2-D sequences | `StepError` from `decode_sequences` |
| at least one sequence in the form | `StepError` `the input form has no sequences` |
| single sequence and `len ≥ 80` → complete mode | otherwise fragment mode (never numbered) |
| sequence aligns to the 133-column template | `StepError` `does not align to the reference VH/VHH template` |
| `len ≥ 80` **and** identity ≥ 55 % **and** all anchors found | `StepError` from `kabat_regions` (prefix `antibody_cdr_kabat:`) |
| multi-sequence input: at least one sequence numbered or fragmented | `StepError` `none of the N input sequences align…` |
| `info.alphabet_map` present for code forms | `StepError` from `decode_sequences` |

| error message (verbatim) | cause | fix |
|---|---|---|
| `antibody_numbering_kabat: the input form has no sequences` | empty form (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:336`) | check the reader output |
| `antibody_numbering_kabat: sequence must not be empty` | blank sequence (`:228`) | drop empty FASTA records |
| `antibody_numbering_kabat: the sequence does not align to the reference VH/VHH template` | no aligned block at all (`:231-234`) | confirm the input is a VH/VHH domain |
| `antibody_numbering_kabat: no residue could be numbered` | empty row list (`:268`) | report a bug if a non-empty input reaches this |
| `antibody_numbering_kabat: none of the 3 input sequences align to the Kabat template` | multi-input, none usable and no fragments (`:524-527`) | inspect `failed_sequences` per row |
| `antibody_cdr_kabat: sequence of length 58 is too short for a VH/VHH domain` | `< 80` residues reaching `kabat_regions` (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:86-90`) | expected for single-sequence input — caught and degraded; **fatal** only when it surfaces from `antibody_cdr_kabat` itself |
| `antibody_cdr_kabat: the conserved 'LSC' framework-1 cysteine was not found; this does not look like a VH/VHH domain` | not an antibody / wrong chain (`antibody_cdr_kabat.py:93-96`) | use a VH/VHH sequence |
| `antibody_cdr_kabat: the conserved 'W..RQ' framework-2 tryptophan was not found after the CDR-H1 start` | FR2 motif missing (`:101-104`) | check the sequence or use a generic operator |
| `antibody_cdr_kabat: sequence does not align to the reference VH/VHH framework (identity 41%, minimum 55%)` | divergent domain (`:111-113`) | raise the bar or align manually |
| `antibody_cdr_kabat: the alignment does not cover CDR-H2` | gap in the CDR2 block (`:120`) | inspect the alignment |
| `antibody_cdr_kabat: the conserved 'WGQG'/'WGKG' framework-4 motif was not found` | FR4 missing (`:134-135`) | sequence likely truncated |
| `antibody_cdr_kabat: the conserved CDR-H3 cysteine was not found between framework 3 and the WGQG motif` | no `C` before FR4 (`:141-142`) | truncated/atypical domain |
| `antibody_cdr_kabat: the conserved anchors imply inconsistent CDR-H2/CDR-H3 boundaries` | anchors out of order (`:148-149`) | manual inspection |
| `antibody_cdr_kabat: the anchors give an empty or out-of-range FR2 (12-11)` | derived span invalid (`:167-168`) | manual inspection |
| `antibody_cdr_kabat: sequence cannot be aligned to the reference VH/VHH template ({error})` | Biopython raised (`:61-64`) | check Biopython install |
| `sequence input has no info.alphabet_map` | hand-built code form (`library/seed/src/task/step/steps/_sequence_common.py:57`) | rebuild through a reader |

Silent-wrong-answer boundaries:

1. **SILENT** — fragment mode reports `n_numbered = 0` and all `kabat_number = -1` even
   for a subsequence that *would* align; no error, `domain_complete: false` is the only
   hint (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:417`, `:447`).
2. **SILENT** — invented insertion codes use the template index (`:244`), so residues
   after `100` get `104A`-style numbers instead of Kabat `100`-series codes. The table
   looks monotonic and plausible.
3. **SILENT** — `n_numbered` means different things per mode (`:374`, `:447`, `:520`);
   a report that aggregates it across modes compares residues to sequences.
4. **SILENT** — `region_index` is 0 for unassigned residues in complete mode, but
   `-1` in fragment mode (`:212` vs `:262`); treating "≤0" as one category is the only
   safe read.
5. **SILENT** — a multi-sequence run where every sequence is short returns a table of
   `NaN` CDR lengths with `domain_complete: false` and **no error** (`:494-505`,
   `:547-551`); a naive `mean()` yields `NaN`, not a warning.
6. **SILENT** — light chains that happen to pass 55 % identity (some VH-like frameworks)
   get numbered as VH: the scheme has no chain-type check at all.

## 7. Complexity and resources

- Time: one global BLOSUM62 alignment per sequence, $O(|T|\cdot|Q|)$ in Biopython's
  C code — for $|T|=133$ and a 120-aa domain this is a few milliseconds; a 1 000-sequence
  FASTA is seconds, dominated by alignment, not by row building.
- `kabat_regions` re-runs the alignment (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:108`),
  so each complete sequence is aligned **twice** (`:229` and `:235`) — 2× the alignment
  cost, invisible in the API.
- Space: the `float32` output is $n_{res}\times4$ = 16 B per residue; `info` holds three
  Python lists of length $n_{res}$ (codes, residues, regions) plus the spans dict, i.e.
  ~200 B per residue in the worst case. No matrix materialisation.
- Port cap 20 (`operon/planning/graph_models.py:67`); this operator uses 1 in, 1 out.
- GPU: not supported (`supports_cuda: False`, `:317`). No `cpu`/`threads` parameter;
  Biopython alignment is single-threaded.
- `estimate_memory` is the engine default (declared at `:318` but not overridden), so
  memory admission is based on the generic form estimate, not on the alignment cost.

## 8. Environment, dependencies, resources

- environment `core`; Python imports `numpy`
  (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:5`) and, lazily inside
  `_aligner`, `Bio.Align` + `Bio.Align.substitution_matrices` (`BLOSUM62`)
  (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:38-43`).
- descriptor `dependencies`: `biopython>=1.80`, `numpy>=1.24` (`:320`);
  `dependency_imports` is empty, so the dependency is **not** import-checked at
  validation time — a broken Biopython install fails at run time, not at prepare time.
- external resources: **none**. This is the point of the static table: no
  `anarci` binary, no `HMMs/` database, no `Pfam`, no network, no GPU. The BLOSUM62 matrix
  ships inside Biopython.
- prepare command: none beyond the `core` environment (which must provide Biopython).
  Verify with `operon_workflow_check_environment` — but note that a missing Biopython may
  only surface at run time (§ above), so also run one short sequence once.
- degradation: the only graceful degradation is the **fragment** path (< 80 aa) and the
  **multi-sequence** `NaN` rows; both are silent by design. There is no fallback to
  ANARCI and no "try another scheme".

## 9. Recommended usage (verified recipes)

Minimal valid graph — a VHH FASTA, numbering, CSV export:

```yaml
sources:
  vhh:
    path: input/vhh.fasta
    dims: [sequence, position]
    labels: {sequence: builtin, position: auto}
    reader: FastaReader
steps:
  - name: antibody_numbering_kabat
    inputs: [vhh]
    params: {sequence_dim: sequence, position_dim: position, output: numbering}
  - name: export_results
    inputs: [numbering]
    params: {format: csv, filename: numbering}
```

Multi-sequence variant (CDR-length summary — one row per sequence):

```yaml
steps:
  - name: antibody_numbering_kabat
    inputs: [vhh]
    params: {output: cdr_summary}
  - name: export_results
    inputs: [cdr_summary]
    params: {format: csv, filename: cdr_summary}
```

Proving job: `exec-02ec0e8470724335ab54fa824b960964` (`T02-GLP1R-ACTIVATE-VHH`, step
`s5`). Its recorded outcome is exactly the honest-degradation case: a **58 aa** fragment
produced `domain_complete = false`, `mode = partial_fragment`, `cdr1_len/cdr2_len/cdr3_len
= null`, `n_numbered = 0`. That is the behaviour this SOP documents in §5.2/§6 — the
operator refused to invent VH/VHH numbering for a piece that cannot carry the seven
regions. **No recorded job exercises the complete-domain path** (a ≥ 80 aa VH/VHH that
passes the 55 % identity guard), so the numbered output itself is code-reviewed, not
field-verified.

| do | don't |
|---|---|
| feed a single VH/VHH domain of ≥ 80 aa for real numbering | feed a 58 aa binder fragment and read the table as numbering — it is all `-1` |
| read `info.kabat_codes` / `info.regions` for human-readable codes | expect the four numeric columns to contain the codes |
| check `mode` / `domain_complete` before using CDR lengths | treat `n_numbered` as comparable across modes |
| keep sequences separate if they are different domains | mix VH and VL in one multi-sequence run — failures become `NaN` rows |
| export CSV and re-index by `kabat_number + insertion_index` | assume the rows are a gap-free 1…113 table |

Reader before: `FastaReader` (`[sequence, position]`). Exporter after:
`export_results` (`format: csv`) — the 4-column form is flat; the per-sequence summary is
flat too.

## 10. Pitfalls

1. **Symptom:** every `kabat_number` is `-1` on a sequence that is clearly an antibody
   fragment.
   **Root cause:** `len < 80` routes to `_run_fragment`, and the fragment path can never
   number (the `kabat_regions` `too short` error is swallowed)
   (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:344-346`, `:195-196`;
   `library/seed/src/task/step/steps/antibody_cdr_kabat.py:86-90`).
   **Fix:** provide the complete VH/VHH domain (≥ 80 aa); this is exactly what the
   recorded `T02` job showed.
   `zh:` 片段(<80aa)只输出 -1，必须给完整 VH/VHH 结构域。
2. **Symptom:** `antibody_cdr_kabat: …` error text although the graph runs
   `antibody_numbering_kabat`.
   **Root cause:** the boundary checks live in the sibling module and keep their prefix
   (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:85-169`).
   **Fix:** read the message body, not the prefix; check that the sequence is VH/VHH.
3. **Symptom:** a light chain gets numbered, with nonsense CDR positions.
   **Root cause:** no chain-type detection; only identity/motif guards
   (`library/seed/src/task/step/steps/antibody_cdr_kabat.py:108-114`).
   **Fix:** do not use this operator for VL; there is no scheme for it here.
4. **Symptom:** Kabat codes jump from `100P` to `104A` for a long CDR-H3.
   **Root cause:** invented insertions take `previous template index + 1`
   (`library/seed/src/task/step/steps/antibody_numbering_kabat.py:244`).
   **Fix:** number long H3 loops with ANARCI offline and bring the labels in; report the
   limitation.
5. **Symptom:** multi-sequence output has `NaN` CDR lengths but no error.
   **Root cause:** short or failing sequences are degraded per row (`:494-512`).
   **Fix:** inspect `failed_sequences` and `partial_sequences` in `info`.
6. **Symptom:** downstream step expects a `residue` dim but the output says `position`.
   **Root cause:** the dim is hard-coded (`:363`, `:439`).
   **Fix:** connect by port, not by dim name; or rename after export.
7. **Symptom:** duplicate position labels / a validation error on a fragment.
   **Root cause:** `"<label>:-<position>"` keys collide only if the same position repeats
   (cannot happen) but the `#index` suffix exists for safety (`:430-436`).
   **Fix:** none needed; the labels are unique by construction.

## 11. Pre-submit checklist

- [ ] `operon_validate` passes; one edge into `in-0`; input is `[sequence, position]`.
- [ ] the sequence is a **VH/VHH** domain, ≥ 80 aa, with `LSC`, `W..RQ`, `RFTIS`,
      `WGxG` motifs present.
- [ ] expect 4 numeric columns `kabat_number, insertion_index, region_index, is_cdr`.
- [ ] if `mode == partial_fragment`, do **not** consume CDR lengths (they are `None`).
- [ ] if more than one sequence, expect `[sequence, statistic]` with
      `cdr1_len, cdr2_len, cdr3_len, n_numbered`, not per-residue rows.
- [ ] sanity: the first residue of a complete domain should be `kabat_number ≈ 1`
      (`FR1`), the last ≈ 113 (`FR4`), and `n_cdr` ≈ 3 CDR spans' worth of residues.
- [ ] Biopython actually importable in the `core` environment (run one sequence).

## 12. Evidence

- `exec-02ec0e8470724335ab54fa824b960964` (`T02-GLP1R-ACTIVATE-VHH`, step `s5`): 58 aa
  fragment → `domain_complete=false`, `mode=partial_fragment`, `cdr1_len/cdr2_len/cdr3_len
  = null`, `n_numbered=0`; no invented VH/VHH numbering.
- Complete-domain numbering (a ≥ 80 aa VH/VHH passing the 55 % identity guard):
  **UNVERIFIED** — no recorded job in `docs/ops-sop/_generated/verified_usage.json`.
- Multi-sequence summary mode: **UNVERIFIED** by any recorded job.
- Exported summary table (same job) at
  `T02-GLP1R-ACTIVATE-VHH/results/req-620fd756ff7695ef02366ddb/artifacts/exports/0bcaa4d5ef8c446ca8d64ed92e32bb1e/t02_kabat.csv`:
  232 B, md5 `9301ddf32d28efde2606f4baf76c66b5`, header
  `sequence,cdr1_len,cdr2_len,cdr3_len,n_numbered`, 8 rows, every one
  `nan,nan,nan,0.0`. The cells are the string `nan` (not an empty field): a shell or
  naive CSV consumer reads "nan", pandas reads NaN.
- Two failures are recorded in `T02-GLP1R-ACTIVATE-VHH/evidence/report.md`
  ("## Review 2026-11-29 (deliverable audit)"): `exec-bb297215e3c54df1b417f2d48ef7bbb1`
  (0/9) failed with `antibody_numbering_kabat: expected exactly one VH/VHH sequence, got 8`
  - a message that no longer exists in the current source, i.e. an older build;
  `exec-904a520dff5246b0a7489801b8e50860` (3/32) failed upstream with
  `antibody_numbering_kabat input 1 (sequences_0) contract: 需要维度 sequence; 需要维度 position; 缺少 info.representation; 缺少 info.alphabet_map; 缺少 info.unknown_code`
  (a text form, not a `sequence_codes` form).
- Code reviewed at `library/seed/src/task/step/steps/antibody_numbering_kabat.py:1-584`
  and `library/seed/src/task/step/steps/antibody_cdr_kabat.py:1-171`.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` →
  `antibody_numbering_kabat`.

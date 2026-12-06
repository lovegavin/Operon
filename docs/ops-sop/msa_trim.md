---
id: msa_trim
kind: operator
title: Trim alignment columns and rows
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.msa_trim:MsaTrimStep
category: Sequence
env: core
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-349c772469dc4ee7a1345d295eb80d01]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# msa_trim — Trim alignment columns and rows

## 0. Contract in one paragraph

`msa_trim` consumes one aligned, `sequence_codes`-encoded Form (sequence x position), computes the gap fraction of every
column, drops columns whose gap fraction exceeds `max_gap_fraction`, then drops rows that cover less than
`min_row_fraction` of the retained columns, and re-encodes the surviving sub-alignment as a numeric code matrix with gap
cells written as `NaN`. It does not re-align, does not impute, and does not add residues: gaps are only removed by
deleting the columns or rows that contain them. The output carries the retained letters in `info["sequences"]`, a fresh
`alphabet` detected on the retained rows, and nine provenance integers/floats in `info`.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `msa_trim` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.msa_trim:MsaTrimStep` |
| declaring module | `library/seed/src/task/step/steps/msa_trim.py` (131 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/msa_trim.MsaTrimStep.md` (48 lines, generated) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Sequence |
| related operators | `msa_column_stats`, `msa_consensus` (same `_msa_utils` core), `FastaReader` (the producer that satisfies the input contract) |

The declared one-line purpose is "Trim gappy alignment columns and poorly covered rows"
(`library/seed/src/task/step/steps/msa_trim.MsaTrimStep.md:6`).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D, dims must be exactly `[sequence_dim, position_dim]` (default `sequence`, `position`) | `sequence` axis carries the FASTA header strings; `position` axis is ignored on input | `info.representation` must be the constant `"sequence_codes"` | yes, arity 1 | `msa_trim: an alignment input is required` (`msa_trim.py:71`) |
| `out` | 2-D `[sequence, position]` over the retained rows and columns | rows keep their header strings; positions are **renumbered** `0..L'-1` | numeric codes, gap cells `NaN` | — | — |

The input contract is `{"ndim": 2, "numeric": true, "dims": [sequence_dim, position_dim], "info":
{"representation": {"const": "sequence_codes"}}}`. Only a producer that advertises that representation can be wired;
`FastaReader` does (`docs/ops-sop/_generated/descriptors/FastaReader.json`), `StockholmReader` does not — its contract
declares only `missing_code` and `encoders`. Wiring Stockholm into this port fails engine contract validation with
`输入输出契约不兼容：缺少 info.representation`, the message built at `src/core/contracts.py:140` (`缺少 info.{key}`).

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `representation` | `encode_sequences` (`_sequence_common.py:106-113`) | yes (downstream contract) | constant `"sequence_codes"` |
| `alphabet` | `resolve_alphabet` on the **retained** rows (`msa_trim.py:89`) | no | `dna`, `rna` or `protein`; not the alphabet of the dropped rows |
| `alphabet_map` | `encode_sequences` | no | residue → integer code used for the data tensor |
| `unknown_code` | `encode_sequences` | no | code `max(alphabet_map)+1`, assigned to residues outside the alphabet |
| `missing_code` | `encode_sequences` | no | `NaN`; every gap cell in `data` is `NaN` (`msa_trim.py:112-116`) |
| `sequences` | `encode_sequences` | yes (this family's reader path) | the retained rows **as letters**, gaps still `-`/`.` (`_annotation_utils.py:211-223` reads this, not the tensor) |
| `source` | `msa_trim.py:101` | no | literal `"msa_trim"` |
| `columns_before`, `columns_after`, `columns_removed` | `trim_alignment` | no | column counts before/after filtering |
| `rows_before`, `rows_after`, `rows_removed` | `trim_alignment` | no | row counts before/after coverage filtering |
| `gap_fraction_before` | `trim_alignment` (`_msa_utils.py:172`) | no | mean gap fraction over **all** original columns |
| `gap_fraction_after` | `trim_alignment` (`_msa_utils.py:173`) | no | gap cells / (`rows_after` x `columns_after`) |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `sequence_dim` | string | `sequence` | any axis name present upstream | no | row axis to read/write | `msa_trim: expected 2D [sequence,position], got [...]` from `fasta_sequences` |
| `position_dim` | string | `position` | any axis name present upstream | no | column axis to read/write | same as above |
| `max_gap_fraction` | number | `0.5` | `>= 0` and `<= 1` | no | columns with `gap_fraction > max_gap_fraction` are removed | `msa_trim: max_gap_fraction must be within [0, 1]` |
| `min_row_fraction` | number | `0.5` | `>= 0` and `<= 1` | no | rows covering `< min_row_fraction` of the retained columns are removed | `msa_trim: min_row_fraction must be within [0, 1]` |
| `alphabet` | string | `auto` | `auto`, `dna`, `rna`, `protein` | no | residue alphabet used for encoding; `auto` detects it from the retained rows | `msa: unknown alphabet 'x'` |
| `output` | string | `trimmed` | any form name | no | name the output form is published under | — |

### max_gap_fraction

Read at `msa_trim.py:75`, range-checked at `msa_trim.py:78-79`. Resolution order: step parameter -> descriptor default
`0.5` -> implementation fallback `0.5`. The comparison is inclusive on the keep side:
`gap_fraction[c] <= max_gap_fraction` (`_msa_utils.py:139-141`), so `0.0` keeps only gap-free columns — the value that
makes a trimmed alignment usable by `phylo_distance_matrix` under complete deletion.

### min_row_fraction

Read at `msa_trim.py:76`, range-checked at `msa_trim.py:80-81`. Coverage is measured **only over the retained columns**,
not over the original ones (`_msa_utils.py:147-154`); a row that survives coverage is never trimmed for content.

### alphabet

Read at `msa_trim.py:89` and resolved *after* trimming, so `auto` classifies the retained rows, not the input. A
protein alignment whose retained rows happen to contain only `A C G T N` is therefore classified `dna`
(`_msa_utils.py:39-48`) — the detection is by observed characters, not by provenance.

### output

Read as `params.get("output", self.name)` (`msa_trim.py:77`); unlike `neighbor_joining`/`upgma`/`tree_consensus` it
falls back to the declared instance name, so omitting it is safe.

## 4. Code logic (step by step)

1. Guard on an empty input list: `msa_trim: an alignment input is required` (`msa_trim.py:70-71`).
2. Read parameters and coerce with `float()` / `str()` (`msa_trim.py:73-77`).
3. Range-check both fractions before touching data (`msa_trim.py:78-81`).
4. `alignment_records` (`msa_trim.py:83-85` → `_msa_utils.py:23-36`): pulls letters from `info["sequences"]` via
   `fasta_sequences`, upper-cases them, and requires `>= 2` sequences, equal lengths and at least one column.
5. `trim_alignment` (`msa_trim.py:86-88` → `_msa_utils.py:129-174`): column gap fractions, column mask, row coverage
   mask, counts and the two gap-fraction summaries.
6. Alphabet resolution on the retained sequences (`msa_trim.py:89`).
7. Re-encode with `encode_sequences` (`msa_trim.py:91-116`): labels are rebuilt from the retained header strings and from
   `range(len(trimmed[0]))` — positions are renumbered, the original column indices are not retained anywhere.
8. Gap cells are turned into `NaN` in the data tensor only, using `GAP_CHARS` as the mask (`msa_trim.py:112-116`); the
   letter strings in `info["sequences"]` keep `-`/`.`.
9. Publish under `out_name` (`msa_trim.py:117`) and export the nine counts plus `alphabet` (`msa_trim.py:118-131`).

Contract disagreements: the output contract only declares `ndim: 2, numeric: true` with open `info`/`axis_info`, so no
downstream validation enforces the dimension names this step actually writes.

## 5. Mathematics

Let the input be a matrix `x[r][c]`, `r = 1..N` sequences, `c = 1..L` columns, over the alphabet `A` with size
`|A| = 4` for `dna`/`rna` and `20` for `protein`. Gap characters are `G = {"-", "."}` (`_msa_utils.py:13`); the dot is
counted as a gap, which is the first place this operator can surprise a user who treats `.` as "same as above".

Column gap fraction (occupancy is its complement):

```
g[c] = #{ r : x[r][c] in G } / N
occupancy[c] = 1 - g[c]
```

Column filter and row filter form a **two-stage deterministic projection**:

```
C' = { c : g[c] <= max_gap_fraction }
k[r] = (1 / |C'|) * #{ c in C' : x[r][c] not in G }
R' = { r : k[r] >= min_row_fraction }
```

After the projection:

```
gap_fraction_before = (1/L) * sum_c g[c]
gap_fraction_after  = #{ (r,c) in R' x C' : x[r][c] in G } / (|R'| * |C'|)
```

There is no estimator, no fitted parameter and no randomness: the degrees of freedom of the operation are the two
thresholds, and the result is a function of the input matrix alone. The statistical content is entirely in what is
*thrown away*:

* Removing columns reduces the number of sites `L' = |C'|`; every downstream distance has sampling variance proportional
  to `1/L'`, so aggressive trimming widens confidence intervals.
* Gap-rich columns are usually the variable, indel-adjacent ones. Trimming at a fixed threshold is therefore a
  data-dependent selection on variability, and it biases downstream p-distances downward (fewer observable differences)
  and bootstrap support downward (fewer informative columns).
* The decision uses `N`, not the number of non-gap residues, so a column is judged by how many sequences *could* be
  called there, not by how many were.

Numerical guards: `|C'| = 0` short-circuits with `msa_trim: every column exceeds the gap fraction threshold`
(`_msa_utils.py:143`); an empty `R'` raises `msa_trim: no row meets the row coverage threshold`
(`_msa_utils.py:156`); both happen before any division that could produce `NaN`-only output.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| no input form wired to `in-0` | hard error, no output |
| fewer than two sequences | hard error |
| rows of unequal length (unaligned FASTA) | hard error listing the lengths |
| alignment with zero columns | hard error |
| a residue outside `A` after gap removal (`B Z J U O` for DNA, `O U` for protein) | hard error from alphabet detection |
| input produced by `StockholmReader` | contract validation error before `run()` executes |
| every column above `max_gap_fraction` | hard error |
| every row below `min_row_fraction` | hard error |
| `max_gap_fraction < 1` and the output feeds complete-deletion distance | **SILENT**: the trimmed letters still contain `-`, so `phylo_distance_matrix` drops those columns and may report `fewer than three comparable columns` |
| positions in the output are renumbered | **SILENT**: original alignment columns cannot be recovered; `info` carries counts only, no index list |
| `.` used as "identity" in the source alignment | **SILENT**: counted as a gap and either trimmed or emitted as `NaN` |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `msa_trim: an alignment input is required` | `in-0` unconnected | wire a `sequence_codes` producer |
| `msa_trim: max_gap_fraction must be within [0, 1]` | out-of-range parameter | clamp to `[0, 1]` |
| `msa_trim: min_row_fraction must be within [0, 1]` | out-of-range parameter | clamp to `[0, 1]` |
| `msa_trim: at least two aligned sequences are required` | single-record FASTA | supply a real MSA |
| `msa_trim: sequences are not aligned; lengths [...]` | unaligned FASTA | align upstream, then re-run |
| `msa_trim: alignment has no columns` | empty records | fix the input file |
| `msa: unsupported alignment characters [...]` | `B/Z/J/U/O` or another non-standard symbol | sanitise `B/Z/J/U/O -> X` upstream (this changes gap/entropy statistics) or restrict to the 20 standard residues |
| `msa: unknown alphabet 'x'` | `alphabet` outside the enum | use `auto`/`dna`/`rna`/`protein` |
| `msa_trim: every column exceeds the gap fraction threshold` | threshold too strict for the input | raise `max_gap_fraction` |
| `msa_trim: no row meets the row coverage threshold` | `min_row_fraction` too strict after column loss | lower it, or trim columns less aggressively |
| `输入输出契约不兼容：缺少 info.representation` | upstream reader does not advertise `sequence_codes` | read with `FastaReader` |

## 7. Complexity and resources

With `N` sequences and `L` columns:

| phase | time | space |
| --- | --- | --- |
| gap fractions | `O(N L)` | `O(L)` |
| column mask + row coverage | `O(N L)` | `O(N)` |
| re-encode | `O(N L)` | `O(N L)` for the new tensor |

Dominant line: the double loop in `trim_alignment` (`_msa_utils.py:132-154`). Memory mode is `full`
(`resources.memory_modes = ["full"]`); `estimate_memory = max(size * 2, 8 MiB)`, because the code holds the letter
strings and the encoded copy at the same time. Practical limits: the port cap of 20 inputs is irrelevant here (one input
port), and the binding constraint is the `int32`-addressable Form size of the runtime, not the algorithm.

## 8. Environment, dependencies, resources

* Environment: `core` (no isolated environment is declared, so there is nothing to prepare or repair).
* Runtime pins: `numpy` (the module imports `numpy` only); no compiled extension, no GPU (`supports_cuda: false`).
* Resources: `memory_modes = ["full"]`, `estimate = estimate_memory`; no network access is used.
* Degradation: if the core interpreter has no `numpy`, the step fails at import time; there is no operator-level
  fallback message.

## 9. Recommended usage (verified recipes)

Minimal fragment — `FastaReader` -> `msa_trim` -> `msa_column_stats`:

```json
{
  "nodes": [
    {"id": "aln", "kind": "source", "title": "Aligned family",
     "source": {"reader": "FastaReader", "path": "data/family.aln.fasta",
                "dims": ["sequence", "position"],
                "labels": {"sequence": "builtin", "position": "auto"}, "args": {}}},
    {"id": "trim", "kind": "operator", "operator": "msa_trim",
     "params": {"sequence_dim": "sequence", "position_dim": "position",
                "max_gap_fraction": 0.5, "min_row_fraction": 0.5,
                "alphabet": "auto", "output": "trimmed"}},
    {"id": "stats", "kind": "operator", "operator": "msa_column_stats",
     "params": {"sequence_dim": "sequence", "position_dim": "position",
                "alphabet": "auto", "output": "column_stats"}}
  ],
  "edges": [
    {"id": "aln-trim", "source": "aln", "target": "trim", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "trim-stats", "source": "trim", "target": "stats", "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Proving job: `exec-349c772469dc4ee7a1345d295eb80d01`, step `s3` (route passed `gap_threshold=0.5`, translated to the
engine parameter `max_gap_fraction=0.5` — same value, so the recorded result is comparable).

| do | don't |
| --- | --- |
| wire `FastaReader` (aligned FASTA) into `in-0` | wire `StockholmReader`; its contract lacks `representation` and fails validation |
| set `max_gap_fraction: 0.0` when the trimmed alignment must feed `phylo_distance_matrix` with `deletion: complete` | assume trimming removed every gap; it removes only the columns above the threshold |
| keep the default `output` or set it explicitly for readability | rely on the position labels of the output to identify original columns |

Exporter that must follow: `export_results` (CSV/TSV) if the trimmed matrix is a deliverable; the newick exporter is
irrelevant here and would reject this form (`_export_domain.py:105`).

## 10. Pitfalls

1. **Symptom**: `phylo_distance_matrix: fewer than three comparable columns` after a successful trim. **Root cause**:
   trimming keeps columns with *some* gaps, and complete deletion requires letters in `A C G T U` only
   (`_phylo_infer.py:29-40`). **Fix**: `max_gap_fraction: 0.0`, or `deletion: pairwise` downstream.
2. **Symptom**: a column you expected to keep disappeared at `max_gap_fraction: 0.5` with 5 sequences. **Root cause**:
   the comparison uses `N` (all sequences) and the threshold is inclusive; 3/5 gaps = 0.6 > 0.5. **Fix**: compute the
   fractions first with `msa_column_stats` and choose the threshold from the observed distribution.
3. **Symptom**: alignment coordinates no longer match the original file. **Root cause**: positions are renumbered at
   `msa_trim.py:98`; only counts are exported. **Fix**: keep the untrimmed form alongside, or record the mask yourself.
4. **Symptom**: `msa: unsupported alignment characters ['B', 'J', ...]`. **Root cause**: `detect_alphabet` accepts only
   the 20 standard residues plus `X`, `*`, `N` and the ambiguity set (`_msa_utils.py:16-20, 39-48`). **Fix**: map
   `B/Z/J/U/O -> X` before the step and re-check conservation numbers afterwards, because `X` changes both entropy and
   the majority fraction.
5. **Symptom**: trimming "worked" but the tree changed a lot. **Root cause**: column selection is variability-dependent
   (section 5). **Fix**: report `columns_removed` alongside any downstream tree.
   `UPSTREAM:` the sidecar documents inputs and outputs but not the renumbering or the gap-retention consequence
   (`library/seed/src/task/step/steps/msa_trim.MsaTrimStep.md:6`).

## 11. Pre-submit checklist

* [ ] `in-0` is fed by `FastaReader` (or another producer whose `info.representation == "sequence_codes"`).
* [ ] The alignment is truly aligned: equal row lengths, at least 2 rows, at least 1 column.
* [ ] No `B/Z/J/U/O` residues; if sanitised, note it in the report.
* [ ] `max_gap_fraction` chosen after inspecting `gap_fraction` from `msa_column_stats`, not guessed.
* [ ] If the output feeds a tree: `deletion: pairwise`, or `max_gap_fraction: 0.0`.
* [ ] `columns_removed` / `rows_removed` recorded; a trim that removes >50% of columns invalidates downstream support.

## 12. Evidence

| item | value |
| --- | --- |
| verified job | `exec-349c772469dc4ee7a1345d295eb80d01` (task `T04-protein-family-conservation`), step `s3`, status `ok` |
| verified chain | `FastaReader` -> `msa_trim` -> `msa_column_stats` -> `msa_consensus` (steps `s3`, `s4`, `s5`) |
| reported export fields | `columns_before`, `columns_after`, `columns_removed`, `rows_before`, `rows_after`, `rows_removed`, `gap_fraction_before`, `gap_fraction_after`, `alphabet` (`msa_trim.py:118-128`) |
| source | `library/seed/src/task/step/steps/msa_trim.py`, shared maths in `library/seed/src/task/step/steps/_msa_utils.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `msa_trim` |

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `figures/fig1_conservation_curves.png` | `d058c6696c922ac4780cdc4026c75dec` | 653153 bytes |

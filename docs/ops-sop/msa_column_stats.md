---
id: msa_column_stats
kind: operator
title: Alignment column statistics
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.msa_column_stats:MsaColumnStatsStep
category: Sequence
env: core
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-349c772469dc4ee7a1345d295eb80d01]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# msa_column_stats — Alignment column statistics

## 0. Contract in one paragraph

`msa_column_stats` consumes one aligned `sequence_codes` Form (sequence x position) and emits one float matrix of shape
`[column, statistic]` with exactly four statistics per alignment column — gap fraction, Shannon entropy in bits,
conservation, and majority-residue fraction — plus the derived consensus string and four aggregate counters in `info`.
It is a *measurement* operator: it never modifies the alignment, never writes `info["sequences"]`, and its output is not
an alignment, so it cannot be fed to another MSA or phylogeny operator. Use it as the decision input for the thresholds
of `msa_trim` and `msa_consensus`, or export it as a table.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `msa_column_stats` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.msa_column_stats:MsaColumnStatsStep` |
| declaring module | `library/seed/src/task/step/steps/msa_column_stats.py` (123 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/msa_column_stats.MsaColumnStatsStep.md` (48 lines, generated) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Sequence |
| related operators | `msa_trim`, `msa_consensus` (both consume the same `_msa_utils` statistics), `FastaReader` |

The declared purpose is "Compute per-column gap fraction, Shannon entropy (bits), conservation and majority residue
fraction for a multiple sequence alignment" (`library/seed/src/task/step/steps/msa_column_stats.MsaColumnStatsStep.md:6`).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D, dims must be exactly `[sequence_dim, position_dim]` (default `sequence`, `position`) | `sequence` axis holds the sequence names; `position` axis is not used | `info.representation` must be the constant `"sequence_codes"` | yes, arity 1 | `msa_column_stats: an alignment input is required` (`msa_column_stats.py:70`) |
| out | 2-D `[column_dim, statistic_dim]`, shape `[L, 4]` | `column` axis labels are the decimal strings `"0".."L-1"`; `statistic` axis labels are `gap_fraction`, `entropy`, `conservation`, `major_fraction` in that order | numeric `float64` | — | — |

The output declaration is only `{ndim: 2, numeric: true, info_open: true, axis_info_open: true}`, so the dimension names
`column` / `statistic` are runtime labels, not contract terms: a downstream consumer cannot discover them from the
contract and must be told the names.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `n_sequences` | `msa_column_stats.py:96` | no | rows in the alignment |
| `n_columns` | `msa_column_stats.py:96` | no | columns, i.e. rows of the output matrix |
| `alphabet` | `resolve_alphabet` (`msa_column_stats.py:81`) | no | `dna`, `rna` or `protein`; sets `H_max` |
| `consensus` | `msa_column_stats.py:97` | no | per-column majority residue, joined into one string |
| `mean_gap_fraction` | `msa_column_stats.py:98` | no | arithmetic mean over all columns |
| `mean_entropy` | `msa_column_stats.py:99` | no | arithmetic mean over all columns, bits |
| `conserved_columns` | `msa_column_stats.py:100-104` | no | count of columns with `entropy == 0` **and** `gap_fraction == 0` |
| `variable_columns` | `msa_column_stats.py:105-107` | no | count of columns with `entropy > 0` (all-gap columns are neither conserved nor variable) |

No `representation`, `alphabet_map`, `missing_code` or `sequences` key is written: the object is constructed directly as
a `Form` (`msa_column_stats.py:88-109`) rather than through `encode_sequences`. That is the mechanical reason the output
is terminal in this operator family.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `sequence_dim` | string | `sequence` | any axis name present upstream | no | axis holding sequences | `msa_column_stats: expected 2D [sequence,position], got [...]` |
| `position_dim` | string | `position` | any axis name present upstream | no | axis holding alignment columns | same as above |
| `alphabet` | string | `auto` | `auto`, `dna`, `rna`, `protein` | no | chooses `H_max = log2(4)` or `log2(20)` for conservation, and the all-gap placeholder | `msa: unknown alphabet 'x'` |
| `column_dim` | string | `column` | any name | no | name of the output column axis | — |
| `statistic_dim` | string | `statistic` | any name | no | name of the output statistic axis | — |
| `output` | string | `column_stats` | any form name | no | publication name | — |

### alphabet

Read at `msa_column_stats.py:81` and resolved on the input sequences. This parameter has no effect on the entropy values
themselves (the sum runs over observed residues only) — it changes `conservation` through `H_max` and the placeholder
character used for all-gap columns (`N` for nucleotide alphabets, `X` for protein, `_msa_utils.py:14-15`).

### column_dim / statistic_dim

Both default in the implementation (`msa_column_stats.py:74-75`) and are then used only as `Form` dimension names
(`msa_column_stats.py:88-94`). Because the output contract does not declare axis names, choosing non-default names
silently breaks any downstream consumer that assumed the defaults.

### output

`params.get("output", self.name)` (`msa_column_stats.py:76`): safe to omit.

## 4. Code logic (step by step)

1. Empty-input guard: `msa_column_stats: an alignment input is required` (`msa_column_stats.py:69-70`).
2. Parameter read and string coercion (`msa_column_stats.py:72-76`).
3. `alignment_records` — letters from `info["sequences"]`, upper-cased, validated for count/alignment/columns
   (`msa_column_stats.py:78-80` → `_msa_utils.py:23-36`).
4. `resolve_alphabet` on those sequences (`msa_column_stats.py:81`).
5. `column_statistics` returns a dict of five parallel per-column lists: `consensus`, `gap_fraction`, `entropy`,
   `conservation`, `major_fraction` (`msa_column_stats.py:82` → `_msa_utils.py:60-92`).
6. The four numeric lists are stacked column-wise into `float64` (`msa_column_stats.py:85-87`), so statistic order is
   fixed by the literal list at `msa_column_stats.py:84` — not by the order of `info` keys.
7. Labels are built from `enumerate` (`msa_column_stats.py:88-94`) and a `Form` is created with `info` from step 5 plus
   the four aggregates (`msa_column_stats.py:95-108`).
8. `form.validate()` then publish (`msa_column_stats.py:110-111`); the export payload consists of six numbers/summaries
   (`msa_column_stats.py:112-123`).

Contract disagreements: none in the input path; the output path declares open axis metadata while in practice the labels
are fixed strings, and the output is labelled `numeric: true` although it is a statistics table, not an encoding of a
sequence — a downstream `sequence_codes` requirement will fail on it.

## 5. Mathematics

For column `c` with `N` sequences, let `R_c = { x[r][c] : x[r][c] not in {"-","."} }` be the called residues (gaps `-`
and `.`, `_msa_utils.py:13`), and `m_c = |R_c|`.

```
gap_fraction[c] = 1 - m_c / N                      (denominator is ALL sequences)
occupancy[c]    = 1 - gap_fraction[c] = m_c / N
```

Residue frequencies and Shannon entropy over called residues only:

```
n_c(a) = #{ r : x[r][c] = a },  a in A,  sum_a n_c(a) = m_c
f_c(a) = n_c(a) / m_c
H[c]   = - sum_a f_c(a) * log2 f_c(a)              (0 when m_c <= 1)
```

`H` is in bits and is bounded by `log2 A_obs` where `A_obs` is the number of distinct residues actually observed; the
implementation does **not** normalise by observed richness but by the full alphabet, which is what makes conservation
comparable across columns:

```
H_max        = log2 |A|          |A| = 4 (dna, rna), 20 (protein)
conservation[c] = max(0, 1 - H[c] / H_max)
```

Consequences worth stating explicitly:

* `conservation = 1` iff a single residue is observed and there is no gap (`H = 0`), i.e. it is a *perfect-conservation*
  flag, not a graded score.
* `conservation = 0` for a uniform column (`H = H_max`) and also for every column with `H > H_max`, which cannot happen
  for nucleotide data but can for protein data when more than 20 distinct symbols appear (`X`, `*` and any residue
  outside the 20 are still counted, see the guard discussion in §6).
* For a two-residue 50/50 column, `H = 1` and `conservation = 0.5` (nucleotide) but `0.767` (protein): the same column
  scores differently depending on the declared alphabet. This is a property of the definition, not a bug, and it means
  conservation values must never be compared across alphabets.

Majority residue and its fraction (`_msa_utils.py:83-84`):

```
a*[c] = argmax_a n_c(a)          ties broken by ascending residue character
major_fraction[c] = n_c(a*[c]) / m_c
```

The tie-break is `max(sorted(counts.items()), key=count)`, i.e. the alphabetically **last** residue among equals wins
because `max` keeps the last maximal element. For a 50/50 `A`/`C` column the consensus is `C`, not `A` — deterministic,
but the opposite of the intuitive "first seen" rule.

Derived counters:

```
conserved_columns = #{ c : H[c] = 0 and gap_fraction[c] = 0 }
variable_columns  = #{ c : H[c] > 0 }
consensus         = "".join(a*[c] if m_c > 0 else placeholder)
```

All-gap columns are special-cased before any division (`_msa_utils.py:73-76`): `gap_fraction = 1`, `entropy = 0`,
`conservation = 0`, `major_fraction = 0`, and the placeholder character. They therefore inflate `gap_fraction` and
`conserved_columns` is *not* incremented for them (the `gap_fraction == 0` conjunct excludes them) but `variable_columns`
is not incremented either (entropy is 0) — they fall into neither bucket, so
`conserved_columns + variable_columns <= n_columns`.

Statistical assumptions and known biases:

* Entropy from `m_c` samples is downward-biased: `E[H_hat] ~ H - (A_eff - 1) / (2 m_c ln 2)`. Columns with many gaps
  have smaller `m_c` and therefore noisier, systematically lower entropy — a gappy but variable column can look more
  conserved than a complete one.
* Columns are treated as independent; no multiple-testing correction is applied anywhere.
* No sequence weighting, no substitution-model correction, no phylogenetic correction: this is descriptive statistics on
  observed symbols, so it over-counts conservation in clades of closely related sequences.
* Degrees of freedom: none are fitted; each column contributes one multinomial sample of size `m_c`.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| `in-0` unconnected | hard error |
| input from `StockholmReader` | contract validation error (`缺少 info.representation`) before `run()` |
| fewer than two sequences | hard error |
| unaligned rows | hard error listing lengths |
| zero columns | hard error |
| residue outside the 20 standard symbols (`B`, `Z`, `J`, `U`, `O`) | hard error during alphabet detection |
| more than 20 distinct protein symbols in one column (e.g. `X`, `*` plus all residues) | `H > H_max`, so `conservation` is clamped to 0 — **SILENT** |
| alignment with only `A C G T N` even if protein | classified `dna` — **SILENT**, changes `H_max` and therefore every conservation value |
| output wired into `msa_trim` / `msa_consensus` | contract error: the output has no `representation` key — **SILENT** at design time, loud at validation |
| a genuine `N`/`X` residue | indistinguishable from the all-gap placeholder in `info["consensus"]` — **SILENT** |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `msa_column_stats: an alignment input is required` | nothing wired to `in-0` | wire `FastaReader` |
| `msa_column_stats: at least two aligned sequences are required` | single-sequence FASTA | supply an MSA |
| `msa_column_stats: sequences are not aligned; lengths [...]` | ragged rows | align upstream |
| `msa_column_stats: alignment has no columns` | empty alignment | fix the file |
| `msa: unsupported alignment characters [...]` | `B/Z/J/U/O` or similar | map to `X` upstream, then recompute (statistics change) |
| `msa: unknown alphabet 'x'` | parameter outside the enum | use `auto`/`dna`/`rna`/`protein` |
| `输入输出契约不兼容：缺少 info.representation` | source reader lacks `sequence_codes` | use `FastaReader` |
| `msa_trim: an alignment input is required` when chaining this output | the Form exists but is not a valid alignment input for the next step | export the statistics instead of chaining |

## 7. Complexity and resources

| phase | time | space |
| --- | --- | --- |
| records + validation | `O(N L)` | `O(N L)` for the letter copy |
| per-column counting | `O(N L)` | `O(L)` for the five statistic vectors |
| stacking + `Form` | `O(L)` | `O(4 L)` output |

Dominant code line: the per-column loop `_msa_utils.py:66-90`. `estimate_memory = max(size * 2, 8 MiB)`
(`msa_column_stats.py:63-66`); memory mode `full`. With `L` in the millions the four `float64` columns dominate; the
input letters are already resident, so no extra alignment copy is materialised apart from the `fasta_sequences` list.

## 8. Environment, dependencies, resources

* Environment: `core`; no isolated environment, nothing to prepare or repair.
* Dependencies: `numpy` only (no Biopython, no compiled code); `supports_cuda: false`; no network.
* Resources: `memory_modes = ["full"]`, `estimate = estimate_memory`.
* Degradation: absent `numpy` fails at import; no operator-level fallback.

## 9. Recommended usage (verified recipes)

`FastaReader` -> `msa_column_stats` (then export the table):

```json
{
  "nodes": [
    {"id": "aln", "kind": "source", "title": "Aligned family",
     "source": {"reader": "FastaReader", "path": "data/family.aln.fasta",
                "dims": ["sequence", "position"],
                "labels": {"sequence": "builtin", "position": "auto"}, "args": {}}},
    {"id": "stats", "kind": "operator", "operator": "msa_column_stats",
     "params": {"sequence_dim": "sequence", "position_dim": "position",
                "alphabet": "auto", "column_dim": "column",
                "statistic_dim": "statistic", "output": "column_stats"}}
  ],
  "edges": [
    {"id": "aln-stats", "source": "aln", "target": "stats", "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Proving job: `exec-349c772469dc4ee7a1345d295eb80d01`, step `s4`, status `ok` (same T04 route as `msa_trim`/`msa_consensus`,
so the statistics were produced from a real trim output in the verified chain).

| do | don't |
| --- | --- |
| read `info.gap_fraction` extrema from the export to choose `max_gap_fraction` for `msa_trim` | chain this output into `msa_trim` — it is not an alignment |
| set `alphabet` explicitly when the data is protein but looks nucleotide-like | compare `conservation` values across different alphabets |
| export to CSV/TSV for reporting | assume `conserved_columns + variable_columns == n_columns` (all-gap columns are in neither) |

Exporter that must follow: `export_results` (table export). No tree exporter accepts this form.

## 10. Pitfalls

1. **Symptom**: `conservation` is 1.0 for many columns. **Root cause**: `H = 0` for a single observed residue
   (`_msa_utils.py:82`), and gap-free single-residue columns are common in short alignments. **Fix**: read
   `major_fraction` and `gap_fraction` together; a column with `major_fraction = 1` and `gap_fraction = 0.8` is simply
   under-sampled (only one called residue in five), because `major_fraction` divides by `m_c`, not by `N`.
2. **Symptom**: conserved + variable columns do not sum to `n_columns`. **Root cause**: all-gap columns are counted in
   neither aggregate (`msa_column_stats.py:100-107`). **Fix**: treat `n_columns - conserved - variable` as the all-gap count.
3. **Symptom**: protein alignment reports nucleotide-like conservation values. **Root cause**: alphabet auto-detection
   saw only `A C G T N` (`_msa_utils.py:39-48`). **Fix**: pass `alphabet: protein` explicitly; `H_max` becomes `log2 20`.
4. **Symptom**: a 50/50 two-residue column calls the alphabetically later residue. **Root cause**: `max(sorted(...))`
   tie-break (`_msa_utils.py:83`). **Fix**: none; if a deterministic tie-break is required, use the input order externally.
5. **Symptom**: `msa_trim: an alignment input is required` although the stats step succeeded. **Root cause**: the output
   is a statistics table without `representation`/`sequences`; the contract gap surfaces only at the next step.
   **Fix**: do not chain; consume the table.
   `UPSTREAM:` the sidecar claims the operator computes statistics but does not state that its output is terminal
   (`library/seed/src/task/step/steps/msa_column_stats.MsaColumnStatsStep.md:6`).

## 11. Pre-submit checklist

* [ ] Input is `FastaReader`-backed and truly aligned.
* [ ] `alphabet` set explicitly when the residue composition is ambiguous.
* [ ] `column_dim` / `statistic_dim` kept at defaults unless every downstream consumer is renamed too.
* [ ] Statistic order assumed to be `gap_fraction, entropy, conservation, major_fraction` — verified against the source
      literal, not against the `info` ordering.
* [ ] No MSA/phylo operator downstream of this port.

## 12. Evidence

| item | value |
| --- | --- |
| verified job | `exec-349c772469dc4ee7a1345d295eb80d01` (task `T04-protein-family-conservation`), step `s4`, status `ok` |
| verified chain | `FastaReader` -> `msa_trim` -> `msa_column_stats` (steps `s3`, `s4`) |
| output shape | `[n_columns, 4]`, `float64` (`msa_column_stats.py:85-87`) |
| source | `library/seed/src/task/step/steps/msa_column_stats.py`; statistics in `library/seed/src/task/step/steps/_msa_utils.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `msa_column_stats` |

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `tables/table1_family_stats.csv` | `0d474bc1e3265a154ba40ab17aeedd53` | 580 bytes |
| `figures/fig1_conservation_curves.png` | `d058c6696c922ac4780cdc4026c75dec` | 653153 bytes |

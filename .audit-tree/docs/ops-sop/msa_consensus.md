---
id: msa_consensus
kind: operator
title: Alignment consensus sequence
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.msa_consensus:MsaConsensusStep
category: Sequence
env: core
verified_verdict: full
sop_version: 1
verified_jobs: [exec-349c772469dc4ee7a1345d295eb80d01]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# msa_consensus — Alignment consensus sequence

## 0. Contract in one paragraph

`msa_consensus` reduces an aligned `sequence_codes` Form to a **single** sequence of the same length, taking at each
column the plurality (mode) residue and replacing it with `N` (nucleotide alphabets) or `X` (protein) whenever the column
is too gappy or too heterogeneous. The output is a one-row alignment encoded through `encode_sequences`, so it carries a
valid `sequence_codes` representation and letters in `info["sequences"]`, but with one row it satisfies no downstream
operator that needs at least two (`msa_*`) or three (`phylo_*`) sequences — treat it as a reporting artifact.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `msa_consensus` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.msa_consensus:MsaConsensusStep` |
| declaring module | `library/seed/src/task/step/steps/msa_consensus.py` (129 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/msa_consensus.MsaConsensusStep.md` (48 lines, generated) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Sequence |
| related operators | `msa_column_stats` (same statistics, wider output), `msa_trim`, `FastaReader` |

Declared purpose: "Build a consensus sequence from an alignment, emitting N or X where the column is too gappy or has
no clear majority" (`library/seed/src/task/step/steps/msa_consensus.MsaConsensusStep.md:6`).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D, dims must be exactly `[sequence_dim, position_dim]` (default `sequence`, `position`) | `sequence` axis holds sequence names | `info.representation` must be the constant `"sequence_codes"` | yes, arity 1 | `msa_consensus: an alignment input is required` (`msa_consensus.py:76`) |
| out | 2-D `[sequence, position]` with exactly one row (`sequence` label `consensus`) | position labels `"0".."L-1"` | numeric codes; no gaps (`NaN`) are emitted | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `representation` | `encode_sequences` (`_sequence_common.py:106-113`) | no | `"sequence_codes"` — the single row is a valid code form |
| `alphabet` | `resolve_alphabet` (`msa_consensus.py:91`) | no | `dna`, `rna` or `protein`; decides the ambiguity character |
| `alphabet_map`, `unknown_code`, `missing_code` | `encode_sequences` | no | as in every code form; `missing_code` is `NaN` but no cell is `NaN` |
| `sequences` | `encode_sequences` | no | one-element list holding the consensus **letters** |
| `source` | `msa_consensus.py:110` | no | literal `"msa_consensus"` |
| `n_sequences` | `msa_consensus.py:111` | no | input row count |
| `max_gap_fraction` | `msa_consensus.py:112` | no | echo of the threshold used (provenance) |
| `min_major_fraction` | `msa_consensus.py:113` | no | echo of the threshold used |
| `n_ambiguous` | `msa_consensus.py:114-115` | no | count of characters in `("N","X")` in the output — includes genuine `N`s from the input |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `sequence_dim` | string | `sequence` | any upstream axis name | no | input row axis | `msa_consensus: expected 2D [sequence,position], got [...]` |
| `position_dim` | string | `position` | any upstream axis name | no | input column axis | same |
| `alphabet` | string | `auto` | `auto`, `dna`, `rna`, `protein` | no | selects `N` vs `X` for masked positions | `msa: unknown alphabet 'x'` |
| `max_gap_fraction` | number | `0.5` | `[0, 1]` | no | a column with **more** than this gap fraction is masked | `msa_consensus: max_gap_fraction must be within [0, 1]` |
| `min_major_fraction` | number | `0.5` | `[0, 1]` | no | a column whose majority residue is **below** this fraction is masked | `msa_consensus: min_major_fraction must be within [0, 1]` |
| `output` | string | `consensus` | any form name | no | publication name | — |

### max_gap_fraction

Read at `msa_consensus.py:80`, checked at `msa_consensus.py:83-84`. Applied as a strict `>` test in the masking
predicate (`_msa_utils.py:98-99`): a column with gap fraction exactly equal to the threshold is **not** masked. At the
default `0.5`, a 2-of-4-gapped column (0.5) keeps its majority residue, a 3-of-4-gapped column (0.75) becomes `N`/`X`.

### min_major_fraction

Read at `msa_consensus.py:81`, checked at `msa_consensus.py:85-86`, applied as a strict `<` test: a column whose majority
fraction equals the threshold is kept. The two thresholds are independent and both must pass for a residue to be
emitted.

### alphabet

Resolved after the records are loaded (`msa_consensus.py:91`). Note that `resolve_alphabet` inspects the whole input, so
a single stray non-standard residue aborts the step before any consensus is produced.

### output

`params.get("output", self.name)` (`msa_consensus.py:82`); safe to omit.

## 4. Code logic (step by step)

1. Empty-input guard (`msa_consensus.py:75-76`).
2. Parameters and `float()` coercion (`msa_consensus.py:78-82`).
3. Range checks for both fractions, before touching data (`msa_consensus.py:83-86`).
4. `alignment_records` (`msa_consensus.py:88-90`): letters from `info["sequences"]`, upper-cased, `>= 2` rows, equal
   lengths.
5. `resolve_alphabet` (`msa_consensus.py:91`).
6. `column_statistics` (`msa_consensus.py:92`) — the same function `msa_column_stats` uses, so consensus and statistics
   can never disagree about a column's majority residue or gap fraction.
7. `consensus_sequence` (`msa_consensus.py:93-95` → `_msa_utils.py:95-106`): per-column masking rule.
8. `n_ambiguous` counts `N`/`X` in the result (`msa_consensus.py:96-100`).
9. `encode_sequences([consensus], ...)` with a single row labelled `consensus` and `info_extra` carrying the four
   provenance keys (`msa_consensus.py:101-117`).
10. Publish and export `length`, `alphabet`, `n_ambiguous`, both thresholds and the raw `consensus` string
    (`msa_consensus.py:118-126`).

Contract disagreements: the output is declared `numeric: true, ndim: 2` with open metadata, so nothing prevents a user
from wiring it into `phylo_distance_matrix`; the failure then comes from the sequence-count guard inside that operator
(`at least three aligned sequences are required`), not from the contract.

## 5. Mathematics

Reuse the column quantities of `msa_column_stats`: `m_c` called residues out of `N`, `g_c = 1 - m_c/N`,
`f_c(a) = n_c(a)/m_c`, `a*_c = argmax_a n_c(a)`, `M_c = f_c(a*_c)`.

The emitted character is

```
y_c =  a*_c                       if g_c <= max_gap_fraction  and  M_c >= min_major_fraction
       ambiguity(alphabet)        otherwise            (N for dna/rna, X for protein)
```

with `a*` restored from the statistics dictionary (`_msa_utils.py:100-105`). This is a **plurality/mode estimator with a
two-sided admissibility filter**, not a maximum-likelihood or parsimony ancestral reconstruction:

* It ignores the tree, the branch lengths and any substitution model, so it is not an estimate of the ancestral state;
  under a molecular clock with unequal branch lengths the true ancestor can be a minority state at a column.
* It ignores residue quality and read depth; every sequence contributes one vote.
* It is insensitive to which residue is second-most frequent: `A` 60% / `G` 40% and `A` 60% / `T` 40% both emit `A`, and
  a near-tie is silently resolved by the alphabetical tie-break of §`msa_column_stats` (`_msa_utils.py:83`).
* `min_major_fraction` is a *relative* criterion (`M_c >= t`) while `max_gap_fraction` is an *absolute occupancy*
  criterion (`g_c <= t`), so the pair is not a single confidence level: with `m_c = 2` a 1/1 split gives `M_c = 0.5`, and
  at the default `t = 0.5` that tie **passes** the majority test and emits the alphabetically later residue.

Degrees of freedom: no parameter is fitted; the output length equals the input length `L`, and each position is an
independent categorical decision.

Masking is lossy in a specific, undocumented way: both failure modes (gappy column, weak majority) collapse to the same
character, and that character is also a legal residue. `n_ambiguous` therefore counts three different things — threshold
masks, ties, and genuine `N`/`X` residues already present in the input — and cannot separate them.

Numerical guards: `m_c = 0` is handled before division (`_msa_utils.py:73-76`), so no `log(0)` or `0/0` is possible; with
`alphabet = auto` the alphabet is guaranteed to contain every observed residue, so `N`/`X` injection is meaningful.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| `in-0` unconnected | hard error |
| source reader without `sequence_codes` (e.g. `StockholmReader`) | contract validation error before `run()` |
| fewer than two sequences | hard error |
| unaligned rows / zero columns | hard error |
| non-standard residue (`B/Z/J/U/O`) | hard error in alphabet detection |
| output wired to `msa_trim` | `msa_trim: at least two aligned sequences are required` |
| output wired to `phylo_distance_matrix` | `phylo_distance_matrix: at least three aligned sequences are required` |
| genuine `N` in a nucleotide input column that also fails a threshold | **SILENT**: the same `N`, counted once in `n_ambiguous` |
| a 50/50 two-residue column at default thresholds | **SILENT**: passes both thresholds, tie-break decides the residue |
| `min_major_fraction` interpreted as an absolute count | **SILENT**: it is a fraction of called residues, not of all rows |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `msa_consensus: an alignment input is required` | nothing wired | wire `FastaReader` |
| `msa_consensus: max_gap_fraction must be within [0, 1]` | out-of-range | clamp |
| `msa_consensus: min_major_fraction must be within [0, 1]` | out-of-range | clamp |
| `msa_consensus: at least two aligned sequences are required` | one-row input (including this operator's own output) | feed a real alignment |
| `msa_consensus: sequences are not aligned; lengths [...]` | ragged rows | align upstream |
| `msa_consensus: alignment has no columns` | empty alignment | fix the input |
| `msa: unsupported alignment characters [...]` | non-standard symbol | sanitise `B/Z/J/U/O -> X` |
| `msa: unknown alphabet 'x'` | bad parameter | use the enum |
| `输入输出契约不兼容：缺少 info.representation` | reader lacks the representation | `FastaReader` |

## 7. Complexity and resources

| phase | time | space |
| --- | --- | --- |
| records + validation | `O(N L)` | `O(N L)` |
| column statistics | `O(N L)` | `O(L)` |
| encode single row | `O(L)` | `O(L)` |

Dominant line: `_msa_utils.py:66-90` (the same per-column loop as `msa_column_stats`). `estimate_memory = max(size, 8
MiB)` (`msa_consensus.py:69-72`); memory mode `full`. The operator is linear in the alignment size; the practical limit is
the input alignment, not the algorithm, and only one output row is ever materialised.

## 8. Environment, dependencies, resources

* Environment: `core`; nothing to prepare.
* Dependencies: `numpy` only; `supports_cuda: false`; no network.
* Resources: `memory_modes = ["full"]`, `estimate = estimate_memory`.
* Degradation: missing `numpy` fails at import; no fallback path.

## 9. Recommended usage (verified recipes)

`FastaReader` -> `msa_trim` -> `msa_consensus`, then export the consensus string:

```json
{
  "nodes": [
    {"id": "aln", "kind": "source", "title": "Aligned family",
     "source": {"reader": "FastaReader", "path": "data/family.aln.fasta",
                "dims": ["sequence", "position"],
                "labels": {"sequence": "builtin", "position": "auto"}, "args": {}}},
    {"id": "trim", "kind": "operator", "operator": "msa_trim",
     "params": {"max_gap_fraction": 0.5, "min_row_fraction": 0.5, "output": "trimmed"}},
    {"id": "cons", "kind": "operator", "operator": "msa_consensus",
     "params": {"alphabet": "auto", "max_gap_fraction": 0.5,
                "min_major_fraction": 0.5, "output": "consensus"}}
  ],
  "edges": [
    {"id": "aln-trim", "source": "aln", "target": "trim", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "trim-cons", "source": "trim", "target": "cons", "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Proving job: `exec-349c772469dc4ee7a1345d295eb80d01`, step `s5`, status `ok` — the verified T04 chain
`FastaReader -> msa_trim -> msa_column_stats -> msa_consensus` produced both the statistics and the consensus from one
alignment.

| do | don't |
| --- | --- |
| feed the *observed* alignment (or a trimmed one), not the consensus, to phylogeny steps | feed the one-row consensus into `phylo_distance_matrix`; it needs three sequences |
| export `info.consensus` and `n_ambiguous` together | report the consensus as an ancestral sequence |
| set `min_major_fraction` above 0.5 when a strict majority is required | assume the default rejects ties; a 0.5 fraction passes |

Exporter that must follow: `export_results` (the consensus string is in `info`, the form holds one row of codes).

## 10. Pitfalls

1. **Symptom**: consensus positions are `N` even though one residue is the clear plurality. **Root cause**: the column's
   gap fraction exceeded `max_gap_fraction` (`_msa_utils.py:98`), so the majority rule never ran. **Fix**: trim first, or
   raise `max_gap_fraction` and accept more uncertainty.
2. **Symptom**: a 50/50 column between `A` and `C` emits `C`. **Root cause**: alphabetical tie-break in
   `_msa_utils.py:83`. **Fix**: raise `min_major_fraction` above 0.5 to mask ties instead.
3. **Symptom**: `n_ambiguous` is higher than the number of masked columns. **Root cause**: genuine `N`/`X` residues are
   also counted (`msa_consensus.py:96-100`). **Fix**: do not use `n_ambiguous` as a mask counter; it is a character count.
4. **Symptom**: `msa_consensus: at least two aligned sequences are required` when chaining consensus into another MSA
   step. **Root cause**: single-row output. **Fix**: treat the consensus as terminal.
5. **Symptom**: consensus differs from the majority letter shown by another tool. **Root cause**: other tools often
   compute the majority over **all** sequences (counting gaps as a state) or use a different tie-break. Here the
   denominator is called residues only and ties go to the last sorted character.
   `UPSTREAM:` the sidecar describes the ambiguity substitution but not the tie-break, the strict-inclusive threshold
   semantics, or the one-row chain limit (`library/seed/src/task/step/steps/msa_consensus.MsaConsensusStep.md:6`).

## 11. Pre-submit checklist

* [ ] Input has `info.representation == "sequence_codes"` (i.e. from `FastaReader` or `msa_trim`).
* [ ] `alphabet` explicit for protein data with nucleotide-looking residues.
* [ ] Thresholds chosen as `>`-mask / `<`-mask semantics, not as inclusive both ways.
* [ ] Output used as a report, not as the parent of a tree or MSA step.
* [ ] `info.consensus` (letters) exported rather than the numeric row.

## 12. Evidence

| item | value |
| --- | --- |
| verified job | `exec-349c772469dc4ee7a1345d295eb80d01` (task `T04-protein-family-conservation`), step `s5`, status `ok` |
| verified chain | `FastaReader` -> `msa_trim` -> `msa_column_stats` -> `msa_consensus` |
| output shape | `[1, L]`, `int`-codes with `NaN`-free cells; one `sequence` label `consensus` |
| export payload | `length`, `alphabet`, `n_ambiguous`, `max_gap_fraction`, `min_major_fraction`, `consensus` (`msa_consensus.py:119-126`) |
| source | `library/seed/src/task/step/steps/msa_consensus.py`; shared maths in `library/seed/src/task/step/steps/_msa_utils.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `msa_consensus` |

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `tables/table1_family_stats.csv` | `0d474bc1e3265a154ba40ab17aeedd53` | 580 bytes |

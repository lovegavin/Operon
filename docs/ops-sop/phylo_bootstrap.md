---
id: phylo_bootstrap
kind: operator
title: phylo_bootstrap
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.phylo_bootstrap:PhyloBootstrapStep
category: Phylogenetics
env: core
verified_verdict: broken
sop_version: 1
verified_jobs: [exec-d31c1f35558f46ae91fe77de3729caf1]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# phylo_bootstrap — Bootstrap support for a neighbour-joining tree (JC69)

## 0. Contract in one paragraph

`phylo_bootstrap` resamples alignment **columns** with replacement, rebuilds a JC69 neighbour-joining tree on each
replicate, and reports each split of the reference tree with its frequency across replicates. It is hard-wired to DNA:
the character filter accepts only `A`, `C`, `G`, `T`, `U`, so **every protein alignment fails** with
`phylo_bootstrap: fewer than three comparable alignment columns`, and any nucleotide alignment whose usable columns are
fewer than three fails the same way. `verified_verdict = broken` (see `docs/ops-sop/_generated/verdicts.json`) records that the operator cannot serve the verified
protein-family task; a working alternative (external column resampling + `phylo_neighbor_joining` + `tree_consensus`) is
documented in §9.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `phylo_bootstrap` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.phylo_bootstrap:PhyloBootstrapStep` |
| declaring module | `library/seed/src/task/step/steps/phylo_bootstrap.py` (97 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/phylo_bootstrap.PhyloBootstrapStep.md` (50 lines, generated) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Phylogenetics |
| related operators | `phylo_distance_matrix` (JC69 with a saturation **error** where this operator clamps), `phylo_neighbor_joining`, `tree_consensus` |

Declared purpose: "Bootstrap support for a neighbour-joining tree (JC69)." The title in the descriptor is literally
`phylo_bootstrap`, not a human-readable phrase — a documentation defect, and a hint that the operator is a
purpose-built implementation rather than a general bootstrap facility.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D, dims must be exactly `[sequence_dim, position_dim]` (defaults `sequence`, `position`) | `sequence`: taxon names; `position`: column index | **contract `{"numeric": false}`** — the numeric requirement is skipped, and there is no `info` requirement at all | yes, arity 1 | `phylo_bootstrap: at least three aligned sequences are required` (`_phylo_infer.py:20`), `phylo_bootstrap: sequences are not aligned; lengths [...]` (`:24`) |
| out | 2-D `[split_dim, statistic_dim]`, shape `[S, 1]` | `split`: `A|B|C` labels; `statistic`: only `support` | numeric `float64` in `[0, 1]` | — | — |

Note the contract quirk: `"numeric": false` does not mean "must be non-numeric"; `src/core/contracts.py:131-132` only
runs the numeric check when the requirement is truthy, so the flag actually disables validation. The real prerequisites
(letters in `info["sequences"]`, `sequence_codes` representation) are enforced later, inside `aligned_sequences`
(`_phylo_infer.py:16-26`), not by the contract.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `n_resamples` | `phylo_bootstrap.py:69` | no | `R` |
| `seed` | `:70` | no | the RNG seed used |
| `n_splits` | `:71` | no | number of reference splits reported |
| `n_tips` | `:72` | no | taxa count |
| `mean_support` / `min_support` / `max_support` | `:73-75` | no | summaries over the reported splits |
| `method` | `:76` | no | literal `"JC69 complete deletion, neighbour joining"` |
| `splits` | `:77` | no | `{split label: support}`, duplicating the data column |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `sequence_dim` | string | `sequence` | must match input dims | no | row axis | `expected 2D [sequence,position]` style rejection |
| `position_dim` | string | `position` | must match input dims | no | column axis | same |
| `node_dim` | string | `node` | any | no | **ignored by the implementation** | — |
| `field_dim` | string | `field` | any | no | **ignored by the implementation** | — |
| `split_dim` | string | `split` | any | no | output row axis name | — |
| `statistic_dim` | string | `statistic` | any | no | output column axis name | — |
| `resamples` | integer | `100` | `1..1000` | schema requires it | number of bootstrap replicates | `phylo_bootstrap: resamples must be at least 1` (`_phylo_support_utils.py:103`) |
| `seed` | integer | `0` | `0..2147483647` | schema requires it | RNG seed | — |
| `output` | string | `bootstrap` | any form name | no | publication name | — |

### node_dim / field_dim

Declared in `phylo_bootstrap.parameters.json` and never read: the operator emits a split table, not a tree. `UPSTREAM:`
dead parameters that mislead a reader into expecting tree output.

### resamples

`resamples < 1` is rejected in the resampling helper; the JSON schema also caps it at 1000. Standard error of a support
estimate is `sqrt(p(1-p)/R)`, so `R = 100` gives about `+-0.05` at `p = 0.5`; `R = 1000` gives `+-0.016`.

### seed

Passed to `np.random.default_rng(int(seed))` (`_phylo_support_utils.py:106`). Same seed plus same alignment plus same
`resamples` gives byte-identical support values.

## 4. Code logic (step by step)

1. `records = aligned_sequences(inputs[0], sequence_dim, position_dim, "phylo_bootstrap")`
   (`phylo_bootstrap.py:61`): `>= 3` sequences, equal length, upper-cased.
2. `bootstrap(records, resamples, seed)` (`:62` -> `_phylo_support_utils.py:101-117`):
   1. `resamples < 1` guard.
   2. `_column_safe(records)` keeps only columns where **every** base is in `_CODES = {A, C, G, T, U}`, and raises when
      fewer than 3 survive (`:15-23`).
   3. Encode to an `int8` matrix, `-1` for anything not in `_CODES` (`:26-31`) — after `_column_safe` there should be
      none left.
   4. Reference tree: `neighbor_joining(_jc69(matrix), names)` (`:107`), then `edge_splits` of that tree defines the
      reported split set (`:108`).
   5. Per replicate: `pick = rng.integers(0, columns, columns)` (`:111`) — `L` draws **with replacement**;
      `neighbor_joining(_jc69(matrix[:, pick]), names)` (`:112`); increments counts only for labels already in the
      reference set (`:113-115`).
   6. `support = counts / resamples` (`:116`).
3. Sorted labels; empty reference split set is fatal (`phylo_bootstrap.py:63-65`).
4. Data column `[[support]]`, summary `info`, `Form` with `[split, statistic]` labels, `validate()`, publish (`:66-89`).
5. Export `n_resamples`, `n_splits`, `mean_support` (`:90-94`).

Contract disagreements: the operator ignores `node_dim`/`field_dim`, has no `axis_info_open` on its output (so an
undeclared axis name cannot be annotated downstream), and its `method` string claims "complete deletion" while the
per-replicate distances are computed on the resampled matrix with `-1` sites excluded pairwise.

## 5. Mathematics

Let the alignment be an `N x L` matrix `x`, `S_c` the set of columns whose every entry is in `{A,C,G,T,U}`, and
`L' = |S_c|` (require `L' >= 3`).

**Distance** (JC69, complete deletion on the usable columns): for a pair `(i,j)` with `n_ij` comparable sites and `m_ij`
differences,

```
p_ij = m_ij / n_ij
d_ij = 10.0                              if p_ij >= 0.75        <-- SILENT clamp
     = -3/4 ln(1 - 4 p_ij / 3)           otherwise
```

The clamp is a hard behavioural difference from `phylo_distance_matrix`, which raises
`JC69 is undefined for p >= 0.75`. Here the saturated pair silently becomes a large-but-finite `10.0`.

**Resampling.** For replicate `r = 1..R`, draw `(c_1, ..., c_{L'})` i.i.d. uniform from `{1..L'}` with replacement
(`rng.integers(0, L', L')`) and rebuild the tree on the resampled columns. This is the standard nonparametric bootstrap
over sites; it assumes sites are independent and identically distributed, which is exactly what a structured alignment
(gaps, conserved blocks, recombination) violates.

**Support.** For each split `s` of the reference tree, with canonical side encoding as in `tree_consensus`:

```
support(s) = (1/R) * sum_{r=1..R} 1{ s in splits(tree_r) }
```

Properties:

* Splits that appear only in replicates are **discarded** — the reported set is fixed by the reference tree, so the
  output cannot exceed `2N-3` rows and does not report disagreement topologies.
* `support` is the bootstrap proportion. It is a frequency, not a posterior probability, and it is known to be biased
  low relative to clade credibility for small `R` and short alignments.
* Columns, not sites-in-a-tree, are resampled, so an alignment column that is `-1`-free in only some rows still counts;
  the per-replicate distance re-derives comparability, which slightly changes `n_ij` between replicates.
* Guard: a reference tree with no non-trivial split (e.g. `N = 3`, or a star tree) raises rather than emitting an empty
  table.
* The clamp at `0.75` means a saturated pair contributes a constant `10.0` in every replicate; if several pairs saturate,
  the reference tree is effectively driven by the non-saturated pairs while the clamped ones dominate path lengths.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| **protein alignment** | **hard, unconditional failure**: `phylo_bootstrap: fewer than three comparable alignment columns` |
| nucleotide alignment with `N`, `R`, `Y`, `-`, `.` in too many columns | same failure (only pure `ACGTU` columns count) |
| fewer than three sequences | `at least three aligned sequences are required` |
| ragged rows | `sequences are not aligned; lengths [...]` |
| `resamples < 1` | `resamples must be at least 1` |
| reference tree with no non-trivial split | `the reference tree has no non-trivial splits` |
| `p >= 0.75` for a pair | **SILENT**: distance clamped to `10.0` |
| replicate tree containing a new split | **SILENT**: ignored |
| `node_dim` / `field_dim` set | **SILENT**: no effect |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `phylo_bootstrap: fewer than three comparable alignment columns` | protein input, or fewer than 3 all-`ACGTU` columns | use the §9 alternative for protein |
| `phylo_bootstrap: at least three aligned sequences are required` | fewer than 3 taxa | add taxa |
| `phylo_bootstrap: sequences are not aligned; lengths [...]` | ragged alignment | align upstream |
| `phylo_bootstrap: a pair has no comparable sites` | a replicate pair shares no site | shorten/clean the alignment |
| `phylo_bootstrap: resamples must be at least 1` | `resamples: 0` | use `>= 1` |
| `phylo_bootstrap: the reference tree has no non-trivial splits` | star tree / fewer than 4 tips | use >= 4 taxa with structure |
| `phylo_bootstrap: the tree must have exactly one root` | internal construction error | report a bug |

## 7. Complexity and resources

With `N` taxa, `L` columns, `R` resamples:

| phase | time | space |
| --- | --- | --- |
| column filter + encode | `O(N L)` | `O(N L)` int8 |
| reference NJ | `O(N^3)` | `O(N^2)` |
| replicates | `R * O(N^3 + N^2 L)` | one `N x L'` copy per replicate |

Dominant line: `neighbor_joining(_jc69(matrix[:, pick]), names)` (`_phylo_support_utils.py:112`). `estimate_memory` is
`max(size * 6, 8 MiB)` with a `4 MiB` floor (`phylo_bootstrap.py:47-50`), which does not account for `R` sequential
matrices (they are freed per iteration). Memory mode `full`. Practical limit: `R <= 1000` and small `N`; 300 trees were
produced externally in the verified alternative at a comparable cost.

## 8. Environment, dependencies, resources

* Environment: `core`.
* Dependencies: `numpy` only; no `Bio.Phylo`; `supports_cuda: false`; no network.
* Resources: `memory_modes = ["full"]`, `estimate = estimate_memory`.

## 9. Recommended usage (verified recipes)

**Do not use this operator on protein data.** The verified workaround, which produced the 300-tree consensus, is:

1. resample alignment columns externally (or per-replicate `msa_trim`-style column draw) — one replicate alignment per
   chain;
2. build each replicate tree with `FastaReader` -> `phylo_distance_matrix` (`model: protein`, `deletion: complete`) ->
   `phylo_neighbor_joining`;
3. feed the replicate Newick strings into `tree_consensus` to obtain `support` per split.

That chain is what the replicate jobs `exec-7f47ffcbfc7b4e159bfddd626560eca2` ... `exec-97042052cc48443db39080f6631c1d79`
(20 chains per graph) plus `tree_consensus` jobs `exec-979e06241d024a5bb69b24fe1d2b1cf2` /
`exec-92b61f5005e147a4803c028832b991aa` / `exec-5b3ca306e16544de89453e98d64a0601` executed.

For a genuinely nucleotide alignment with >= 3 pure columns, the native graph is:

```json
{
  "nodes": [
    {"id": "aln", "kind": "source", "title": "Aligned DNA",
     "source": {"reader": "FastaReader", "path": "data/marker.aln.fasta",
                "dims": ["sequence", "position"],
                "labels": {"sequence": "builtin", "position": "auto"}, "args": {}}},
    {"id": "boot", "kind": "operator", "operator": "phylo_bootstrap",
     "params": {"sequence_dim": "sequence", "position_dim": "position",
                "resamples": 200, "seed": 0, "split_dim": "split",
                "statistic_dim": "statistic", "output": "bootstrap"}}
  ],
  "edges": [
    {"id": "aln-boot", "source": "aln", "target": "boot", "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Proving job for the limitation: `exec-d31c1f35558f46ae91fe77de3729caf1`, step `extra`, status **FAILED**, note
"算子仅保留 A/C/G/T/U 列，蛋白比对不可用；不伪造 bootstrap" — no support values were fabricated.

| do | don't |
| --- | --- |
| use it only on nucleotide alignments with >= 3 pure `ACGTU` columns | use it on protein data |
| record `seed` and `resamples` with the output | compare supports across different `R` |
| use `tree_consensus` for arbitrary replicate trees | expect this operator to report replicate-only splits |

## 10. Pitfalls

1. **Symptom**: `phylo_bootstrap: fewer than three comparable alignment columns` on a protein family. **Root cause**:
   `_CODES` contains only `A,C,G,T,U` (`_phylo_support_utils.py:12`) and `_column_safe` requires every base of a column to
   be in it (`:15-23`). **Fix**: use the §9 alternative.
2. **Symptom**: support values look "too high" for saturated data. **Root cause**: the silent `10.0` clamp
   (`:44-46`). **Fix**: pre-filter divergent taxa; compare with `phylo_distance_matrix` which errors instead.
3. **Symptom**: setting `node_dim` changes nothing. **Root cause**: dead parameters. **Fix**: `UPSTREAM:` ignore them.
4. **Symptom**: replicate splits never appear. **Root cause**: counts are initialised only for the reference split set
   (`:108-109`). **Fix**: run `tree_consensus` on the replicate trees to see all splits.
5. **Symptom**: results not reproducible. **Root cause**: `seed` changed or `resamples` changed. **Fix**: fix both.

## 11. Pre-submit checklist

* [ ] The alignment is nucleotide and has >= 3 columns with no `N`/ambiguity/gap in any row.
* [ ] `resamples` and `seed` are recorded in the report.
* [ ] The reference tree has at least one non-trivial split (>= 4 tips).
* [ ] The `method` string in `info` is quoted if the report claims a specific distance.
* [ ] For protein data, the §9 alternative was used instead.

## 12. Evidence

| item | value |
| --- | --- |
| verified job | `exec-d31c1f35558f46ae91fe77de3729caf1`, step `extra`, status `failed` (protein input) |
| verified alternative | 15 replicate `phylo_neighbor_joining` jobs + 3 `tree_consensus` jobs (300 trees) |
| output shape | `[S, 1]`, `float64`, `support` in `[0,1]` (`phylo_bootstrap.py:79-87`) |
| export payload | `n_resamples`, `n_splits`, `mean_support` (`:90-94`) |
| source | `library/seed/src/task/step/steps/phylo_bootstrap.py`; resampling in `library/seed/src/task/step/steps/_phylo_support_utils.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `phylo_bootstrap` |

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `tables/table10_bootstrap_support_summary.csv` | `6aa254a03fb4f805f44326807e349eee` | 416 bytes |
| `results/boot/PF00001/t04_PF00001_bootstrap_support.csv` | `936182f4d74910000ae62e1b61ab3e32` | 65710 bytes |

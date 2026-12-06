---
id: phylo_distance_matrix
kind: operator
title: Phylogenetic distance matrix
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.phylo_distance_matrix:PhyloDistanceMatrixStep
category: Genome
env: core
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-1a87db801b5243a4ab9f2355e430af9f]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# phylo_distance_matrix — Phylogenetic distance matrix

## 0. Contract in one paragraph

`phylo_distance_matrix` turns an aligned `sequence_codes` Form into a square, symmetric, zero-diagonal matrix of
pairwise evolutionary distances, one entry per ordered pair of sequences. Gaps are handled in exactly two ways —
`complete` (drop every column that is not a pure nucleotide/protein column, for all pairs) or `pairwise` (ignore gaps
per pair) — and the distance is `p` (observed proportion of differing sites), `jc69`, `k2p`, or `protein` (which is the
uncorrected proportion for protein data). The output is a `[taxon, taxon_b]` Form with identical labels on both axes and
no declared axis names in its contract, so `operon_validate` may report the taxon dimensions as unknown while the job
still runs correctly.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `phylo_distance_matrix` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.phylo_distance_matrix:PhyloDistanceMatrixStep` |
| declaring module | `library/seed/src/task/step/steps/phylo_distance_matrix.py` (118 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/phylo_distance_matrix.PhyloDistanceMatrixStep.md` (48 lines, generated) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Genome |
| related operators | `phylo_neighbor_joining`, `neighbor_joining`, `upgma` (consume this matrix), `phylo_bootstrap` (re-implements JC69 internally), `FastaReader` |

Declared purpose: "Compute pairwise p-distance, JC69 or K2P distances from aligned sequences, with complete or pairwise
gap deletion" (`library/seed/src/task/step/steps/phylo_distance_matrix.PhyloDistanceMatrixStep.md:6`).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D, dims must be exactly `[sequence_dim, position_dim]` (default `sequence`, `position`) | `sequence` axis holds taxon names; `position` axis is the alignment column index | `info.representation` must be the constant `"sequence_codes"` | yes, arity 1 | `phylo_distance_matrix: an aligned sequence input is required` (`phylo_distance_matrix.py:68-69`) |
| out | 2-D `[taxon_dim, f"{taxon_dim}_b"]`, shape `[N, N]` | both axes carry the same `name -> index` map, in FASTA order | numeric `float64`; diagonal `0.0`; `NaN` only if a pair produced no site | — | — |

Contract caveat (verified): the output declaration is `{"mode": "declare", "schema": {"numeric": true, "ndim": 2,
"info_open": true, "axis_info_open": true}}` — it names no dimensions. `operon_validate` therefore cannot prove that the
downstream requirement `需要维度 taxon` is satisfiable and reports `status: unknown` with the dimension warnings
`需要维度 taxon` / `需要维度 taxon_b` (`src/core/contracts.py:133-135`). **This warning is expected and non-fatal**: the
runtime form does carry `taxon` / `taxon_b`, and `neighbor_joining` / `upgma` / `phylo_neighbor_joining` consume it
successfully in the verified jobs.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `model` | `phylo_distance_matrix.py:98` | no | the resolved model string (`p`, `jc69`, `k2p`, `protein`) |
| `deletion` | `phylo_distance_matrix.py:99` | no | the resolved deletion mode (`complete`, `pairwise`) |
| `n_sequences` | `phylo_distance_matrix.py:100` | no | number of taxa, i.e. the matrix order |
| `n_sites` | `phylo_distance_matrix.py:101` | no | for `complete`: retained columns; for `pairwise`: **full alignment length** — not comparable across modes |
| `missing_code` | `phylo_distance_matrix.py:102` | no | `NaN` |
| (none) | — | — | no `taxon` label map is mirrored into `info`; the labels live on the axes only |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `sequence_dim` | string | `sequence` | any upstream axis name | no | input row axis | `phylo_distance_matrix: expected 2D [sequence,position], got [...]` |
| `position_dim` | string | `position` | any upstream axis name | no | input column axis | same |
| `model` | string | `jc69` (descriptor) / `p` (code fallback) | `p`, `jc69`, `k2p`, `protein` | no | distance estimator | `phylo_distance_matrix: unknown model 'x'` |
| `deletion` | string | `complete` | `complete`, `pairwise` | no | gap handling | `phylo_distance_matrix: unknown deletion mode 'none'` |
| `taxon_dim` | string | `taxon` | any name | no | name of **both** output axes (`taxon` and `taxon_b` derived) | — |
| `output` | string | `distance_matrix` | any form name | no | publication name | — |

### model

Read at `phylo_distance_matrix.py:73` with `str(...).strip().lower()`; the whitelist check at
`phylo_distance_matrix.py:77-78` runs before any data is read. Resolution order: step parameter -> descriptor default
`jc69` -> implementation fallback `p`. Because the descriptor default is present, the `p` fallback is only reachable when
the key is absent from the parameter object entirely.

`protein` is **not** a substitution model: it selects the uncorrected proportion of differing sites
(`_phylo_infer.py:70-71`). Conversely `jc69` and `k2p` are nucleotide formulas that are **not refused on protein data** —
see the SILENT boundary in §6.

### deletion

Read at `phylo_distance_matrix.py:74`; whitelist at `phylo_distance_matrix.py:79-80`. There is no `none` mode: an
alignment gap is never treated as a fifth character state. Passing `deletion: none` fails immediately with
`phylo_distance_matrix: unknown deletion mode 'none'`, even though a "count gaps as differences" behaviour is a common
convention in other packages. The two implemented modes are listwise and per-pair deletion.

### taxon_dim

Used twice: `dims=[taxon_dim, f"{taxon_dim}_b"]` (`phylo_distance_matrix.py:95`). Renaming it renames both axes, and the
`_b` suffix is appended mechanically, so a consumer that requires `taxon_b` explicitly must keep `taxon_dim = "taxon"`.

### output

`params.get("output", self.name)` (`phylo_distance_matrix.py:76`); safe to omit.

## 4. Code logic (step by step)

1. Empty-input guard (`phylo_distance_matrix.py:68-69`).
2. Parameters resolved and lower-cased (`phylo_distance_matrix.py:71-76`).
3. Model whitelist (`:77-78`), then deletion whitelist (`:79-80`) — both before sequence parsing.
4. `aligned_sequences` (`:82` → `_phylo_infer.py:16-26`): letters from `info["sequences"]`, upper-cased, `>= 3`
   sequences, equal lengths.
5. `complete` branch (`:83-88`): `usable_columns(records, model)` keeps only columns where **every** residue passes the
   model's character filter; fewer than 3 survivors is a hard error; the surviving columns are re-sliced out of every
   sequence and `n_sites = len(keep)`.
6. `pairwise` branch (`:89-90`): `n_sites = len(records[0][1])`, i.e. the untrimmed alignment length.
7. `distance_matrix` (`:91` → `_phylo_infer.py:91-100`): symmetric fill over `i < j` with `pair_distance`, zero diagonal,
   then a finiteness sweep that raises if any pair produced `NaN`.
8. Labels built as `name -> index` and applied to **both** output axes (`:92-97`).
9. `info` assembled and the form validated (`:98-106`), published (`:107`), exported with `mean_distance` computed as the
   mean of the off-diagonal entries (`:108-114`).

Contract disagreements: the output's dimension names are not declared (see §2), and `n_sites` does not mean the same
thing in the two deletion modes — an exporter or report that compares `n_sites` across modes compares a per-column count
with a full-length count.

## 5. Mathematics

Let `S` be the set of alignment columns, `N` the number of sequences, and for taxa `i != j` let `C_ij` be the set of
comparable columns. Gap characters are `-` and `.` and are never a state.

**Comparable sites.**

* `deletion: complete` — one site set for the whole matrix:
  `C = { c : every residue x[r][c] is a legal symbol for the model }`. For nucleotide models the legal set is exactly
  `{A, C, G, T, U}` (`_CANONICAL`, `_phylo_infer.py:12`), so ambiguity codes `N R Y S W K M B D H V` are **not** legal
  and any column containing one is dropped. For `protein` the test is `isalpha() and not in "-.X*"`, so `X` and `*` are
  dropped but `N`, `B`, `Z`, `J` are kept.
* `deletion: pairwise` — per pair, `C_ij = { c : x[i][c] and x[j][c] are both legal }`, so every pair can use a different
  number of sites.

**p-distance.** With `n_ij = |C_ij|` and `m_ij = #{ c in C_ij : x[i][c] != x[j][c] }`:

```
p_ij = m_ij / n_ij        (0 when n_ij = 0, i.e. p is undefined and the pair yields NaN)
```

**JC69** (Jukes-Cantor), expected substitutions per site `d`:

```
p = 3/4 (1 - e^(-4d/3))     =>     d = -3/4 ln(1 - 4p/3)     (valid for p < 3/4)
```

**K2P** (Kimura two-parameter), with `P_ij` the transition proportion and `Q_ij` the transversion proportion among
comparable sites (transitions are exactly the pairs `{A,G}` and `{C,T}`, `_TRANSITIONS`, `_phylo_infer.py:13`):

```
d = -1/2 ln(1 - 2P - Q) - 1/4 ln(1 - 2Q)     (valid while 1 - 2P - Q > 0 and 1 - 2Q > 0)
```

Both inverses are monotone in `p` for `p < 0.75`; near saturation the argument of the log approaches 0 and `d` diverges.
This implementation **refuses** rather than clamps: `p >= 0.75` raises `phylo_distance_matrix: JC69 is undefined for p >=
0.75` and a saturated K2P pair raises `phylo_distance_matrix: K2P is undefined for saturated pairs`
(`_phylo_infer.py:60-86`). Contrast `phylo_bootstrap`, which silently clamps the same case to `10.0`.

**protein.** `d = p`, uncorrected. No Poisson or empirical-matrix correction is available.

Assumptions and their consequences:

* Sites are independent and identically distributed; there is no rate heterogeneity correction (no `+G`, no invariant
  sites). With real among-site rate variation both `jc69` and `k2p` underestimate `d`, and the underestimate grows with
  divergence.
* `complete` assumes the gaps are missing completely at random with respect to substitution. In practice gaps cluster at
  indel-adjacent, hypervariable positions, so listwise deletion removes the most divergent columns and biases `d` downward.
* `pairwise` removes that bias per pair but gives every pair a different denominator: the resulting matrix need not be
  additive or even metric, which is exactly the input condition under which neighbour joining emits negative limbs.
* The nucleotide character filter treats ambiguity codes as missing, not as partial information. An alignment with many
  `N`s loses columns under `complete` and loses per-pair sites under `pairwise`; `n_sites` and `n_sequences` are the only
  record of how much was lost.
* `d >= p` always when defined, with equality at `p = 0`; the gap between them is the multiple-hit correction, and it is
  the part of the estimate that is most sensitive to model misspecification.

DoF: two sequences contribute one binomial observation per comparable site; the matrix has `N(N-1)/2` such estimates and
no pooled parameter, so nothing is fitted and there is no likelihood to compare.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| `in-0` unconnected | hard error |
| input from `StockholmReader` | contract error `输入输出契约不兼容：缺少 info.representation` before `run()` |
| fewer than three sequences | hard error (a 2x2 matrix is not produced) |
| unaligned rows / zero columns | hard error |
| fewer than three usable columns under `complete` | hard error |
| any pair with zero comparable sites | hard error after the matrix is built |
| `p >= 0.75` under `jc69` | hard error, not a clamp |
| saturated pair under `k2p` | hard error |
| `deletion: none` | hard error; the mode does not exist |
| protein data with `model: jc69` or `k2p` | **SILENT**: nucleotide formulas applied to 20-letter data; `p` is computed over protein differences and then pushed through a 4-state correction |
| nucleotide data with `model: protein` | **SILENT**: `N`/`R`/`Y` count as ordinary states and every difference counts |
| `deletion: complete` on gap-rich alignments | **SILENT**: `d` biased downward by non-random column loss |
| `deletion: pairwise` | **SILENT**: pairwise distances have different denominators, so the matrix may be non-additive; downstream NJ can emit negative limbs |
| `n_sites` compared across deletion modes | **SILENT**: full length vs retained columns |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `phylo_distance_matrix: an aligned sequence input is required` | nothing wired to `in-0` | wire `FastaReader` |
| `phylo_distance_matrix: unknown model 'x'` | model outside the enum | use `p`/`jc69`/`k2p`/`protein` |
| `phylo_distance_matrix: unknown deletion mode 'none'` | `deletion: none` requested | use `complete` or `pairwise` |
| `phylo_distance_matrix: at least three aligned sequences are required` | 2 taxa | add taxa or use a 2-taxon distance tool |
| `phylo_distance_matrix: sequences are not aligned; lengths [...]` | ragged rows | align upstream |
| `phylo_distance_matrix: fewer than three comparable columns` | too few pure columns under `complete` | `deletion: pairwise`, or trim gaps to zero (`msa_trim` with `max_gap_fraction: 0.0`), or clean ambiguity codes |
| `phylo_distance_matrix: JC69 is undefined for p >= 0.75` | saturated pair | use `p` (accepting underestimation) or remove the divergent pair |
| `phylo_distance_matrix: K2P is undefined for saturated pairs` | saturated transitions/transversions | same |
| `phylo_distance_matrix: some pairs have no comparable sites` | a pair shares no legal column | fix the alignment |
| `输入输出契约不兼容：缺少 info.representation` | reader lacks `sequence_codes` | `FastaReader` |

## 7. Complexity and resources

With `N` taxa and `L` columns:

| phase | time | space |
| --- | --- | --- |
| column filter (`complete`) | `O(N L)` | `O(L)` |
| all pairs | `O(N^2 L)` | `O(N^2)` matrix |
| matrix assembly + finiteness sweep | `O(N^2)` | `O(N^2)` |

Dominant line: the pairwise loop in `distance_matrix` (`_phylo_infer.py:96-99`). `estimate_memory = max(size * 2, 8 MiB)`
for the input; the matrix itself is `8 N^2` bytes, which for the stated practical ceiling (`N <= 20` ports is irrelevant
here, the limit is the alignment) stays small. Memory mode `full`: the letter strings and the matrix are both resident.
No parallelism is declared.

## 8. Environment, dependencies, resources

* Environment: `core`; nothing to prepare or repair.
* Dependencies: `numpy` only (`math` for the logarithms); `supports_cuda: false`; no network.
* Resources: `memory_modes = ["full"]`, `estimate = estimate_memory`.
* Degradation: missing `numpy` fails at import; no fallback.

## 9. Recommended usage (verified recipes)

`FastaReader` -> `phylo_distance_matrix` -> `neighbor_joining` (and `upgma` in the same job):

```json
{
  "nodes": [
    {"id": "aln", "kind": "source", "title": "Aligned family",
     "source": {"reader": "FastaReader", "path": "data/family.aln.fasta",
                "dims": ["sequence", "position"],
                "labels": {"sequence": "builtin", "position": "auto"}, "args": {}}},
    {"id": "dm", "kind": "operator", "operator": "phylo_distance_matrix",
     "params": {"sequence_dim": "sequence", "position_dim": "position",
                "model": "jc69", "deletion": "complete",
                "taxon_dim": "taxon", "output": "distance_matrix"}},
    {"id": "nj", "kind": "operator", "operator": "neighbor_joining",
     "params": {"taxon_dim": "taxon", "taxon_b_dim": "taxon_b",
                "node_dim": "node", "field_dim": "field", "output": "nj_tree"}}
  ],
  "edges": [
    {"id": "aln-dm", "source": "aln", "target": "dm", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "dm-nj", "source": "dm", "target": "nj", "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Proving job: `exec-1a87db801b5243a4ab9f2355e430af9f`, step `extra`, status `ok` — one graph built both an NJ and a UPGMA
tree from this matrix. The downstream port accepts `taxon` / `taxon_b` even when `operon_validate` reports
`status: unknown`.

| do | don't |
| --- | --- |
| set `model` explicitly (`jc69` for diverged nucleotide data, `protein` for protein) | leave `model: jc69` on protein data |
| use `deletion: pairwise` when gaps are structured, or trim to zero gaps for `complete` | expect `deletion: none` to exist |
| check `n_sites` before trusting `d` for diverged pairs | compare `n_sites` between `complete` and `pairwise` runs |
| expect a `status: unknown` validation warning about `taxon` | treat that warning as a failure |

Exporter that must follow: `export_results` (table). Do **not** route this form to the Newick exporter: it carries no
`info.newick`.

## 10. Pitfalls

1. **Symptom**: `phylo_distance_matrix: fewer than three comparable columns` on a 7-sequence protein alignment.
   **Root cause**: under `complete`, every column containing any of `- . X *` (protein) or any ambiguity code
   (nucleotide) is dropped (`_phylo_infer.py:29-40`). **Fix**: `deletion: pairwise`, or clean the alignment first.
2. **Symptom**: `operon_validate` says `需要维度 taxon` and the job runs anyway. **Root cause**: the output contract
   names no dimensions (`axis_info_open` only). **Fix**: none; read the warning as informational.
3. **Symptom**: `JC69 is undefined for p >= 0.75`. **Root cause**: at 75% observed differences the JC69 correction has no
   finite solution. **Fix**: drop the pair, or use `model: p` and state that `d` is a lower bound.
4. **Symptom**: protein tree looks like a nucleotide tree. **Root cause**: `model: jc69` on protein input; the code does
   not check the alphabet. **Fix**: `model: protein`.
5. **Symptom**: NJ later reports negative branch lengths. **Root cause**: `pairwise` distances are not additive. **Fix**:
   accept the clipping in `neighbor_joining`, or use `complete` with a cleaned alignment.
   `UPSTREAM:` the sidecar documents both deletion modes but not that ambiguity codes and `X/*` are treated as missing,
   nor that `protein` is uncorrected (`library/seed/src/task/step/steps/phylo_distance_matrix.PhyloDistanceMatrixStep.md:6`).

## 11. Pre-submit checklist

* [ ] Input from `FastaReader` with `info.representation == "sequence_codes"`.
* [ ] At least three sequences, equal lengths, no `B/Z/J/U/O`.
* [ ] `model` matches the alphabet (`jc69`/`k2p` nucleotide only; `protein` for protein).
* [ ] `deletion` chosen with the gap structure in mind; `complete` needs >= 3 pure columns.
* [ ] `n_sites` and `n_sequences` recorded in the report.
* [ ] The expected `status: unknown` validation warning is acknowledged, not "fixed" by renaming dims.

## 12. Evidence

| item | value |
| --- | --- |
| verified job | `exec-1a87db801b5243a4ab9f2355e430af9f` (task `T04-protein-family-conservation`), step `extra`, status `ok` |
| verified consumers | `neighbor_joining` and `upgma` in the same job; `phylo_neighbor_joining` in the 20-chain bootstrap graphs |
| output shape | `[N, N]`, `float64`, zero diagonal (`_phylo_infer.py:91-100`) |
| export payload | `n_sequences`, `model`, `deletion`, `n_sites`, `mean_distance` (`phylo_distance_matrix.py:108-114`) |
| source | `library/seed/src/task/step/steps/phylo_distance_matrix.py`; estimators in `library/seed/src/task/step/steps/_phylo_infer.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `phylo_distance_matrix` |

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `figures/fig2_nj_trees.png` | `dcf503fc6c03f20e40a7f57a810e629d` | 419639 bytes |

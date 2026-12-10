---
id: phylo_neighbor_joining
kind: operator
title: Neighbour-joining tree
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.phylo_neighbor_joining:PhyloNeighborJoiningStep
category: Genome
env: core
verified_verdict: full
sop_version: 1
verified_jobs: [exec-1a87db801b5243a4ab9f2355e430af9f, exec-7f47ffcbfc7b4e159bfddd626560eca2, exec-97042052cc48443db39080f6631c1d79]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# phylo_neighbor_joining — Neighbour-joining tree

## 0. Contract in one paragraph

`phylo_neighbor_joining` builds an unrooted-in-interpretation, arbitrarily rooted neighbour-joining tree from a square
symmetric distance matrix and emits a four-field node table (`parent`, `branch_length`, `depth`, `is_leaf`) **plus a
Newick string in `info["newick"]`**. It is the only operator in this batch whose output can be exported as Newick, because
it is the only one that writes that key. Branch lengths are the raw NJ limb lengths: negative limbs are **not** clipped,
so a non-additive input (typically `deletion: pairwise` distances) can produce a table that downstream tree consumers
refuse.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `phylo_neighbor_joining` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.phylo_neighbor_joining:PhyloNeighborJoiningStep` |
| declaring module | `library/seed/src/task/step/steps/phylo_neighbor_joining.py` (141 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/phylo_neighbor_joining.PhyloNeighborJoiningStep.md` (48 lines, generated) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Genome |
| related operators | `phylo_distance_matrix` (producer), `neighbor_joining` / `upgma` (node tables without Newick), `phylo_tree_distance`, `phylo_bootstrap` |

Declared purpose: "Build a neighbour-joining tree from a square distance matrix and emit a node/field tree table plus a
Newick representation" (`library/seed/src/task/step/steps/phylo_neighbor_joining.PhyloNeighborJoiningStep.md:6`).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D `[taxon_dim, taxon_b_dim]`, shape `[N, N]` | both axes must carry the same label **set** (order may differ; the step reorders) | none — the contract has `info: {}`, so no `sequence_codes` is required | yes, arity 1 | `phylo_neighbor_joining: a distance matrix is required` (`phylo_neighbor_joining.py:69`) |
| out | 2-D `[node_dim, field_dim]`, shape `[2N-1, 4]` | `node` axis: tip names plus `N0`, `N1`, ... plus `Root`; `field` axis: `parent`, `branch_length`, `depth`, `is_leaf` | numeric; `parent` is a label-encoder code, root parent missing | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `encoders` | `phylo_neighbor_joining.py:127` | yes (downstream tree readers) | `{field_dim: {"parent": <label encoder>}}`; `inverse_transform(codes)` yields `None` for the root |
| `newick` | `phylo_neighbor_joining.py:128` | yes (Newick export) | complete rooted Newick string ending in `;` |
| `n_tips` | `phylo_neighbor_joining.py:129` | no | number of input taxa |
| `n_nodes` | `phylo_neighbor_joining.py:130` | no | `2N-1` for `N >= 2` |
| `missing_code` | `phylo_neighbor_joining.py:126` | no | `NaN`, used for the root's branch length |

Because the encoder lives in `info`, downstream `load_tree` can decode `parent`; a table copied without its `info`
cannot be parsed (`tree table has no encoded parent column`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `taxon_dim` | string | `taxon` | must match the matrix row axis | no | input row axis | `phylo_neighbor_joining: expected [taxon, taxon_b], got [...]` |
| `taxon_b_dim` | string | `taxon_b` | must match the matrix column axis | no | input column axis | same |
| `node_dim` | string | `node` | any name | no | output row axis | — |
| `field_dim` | string | `field` | any name | no | output column axis | — |
| `output` | string | `tree` | any form name | no | publication name | — |

### taxon_dim / taxon_b_dim

Read at `phylo_neighbor_joining.py:72-75` and checked by `form.dims` membership at
`phylo_neighbor_joining.py:78-81`. The check is exact: the upstream matrix produced by `phylo_distance_matrix` names its
axes `taxon` and `taxon_b`, so changing only one of the two parameters fails immediately.

### node_dim / field_dim

Pure naming parameters. Renaming `field_dim` is safe for this operator but breaks consumers that hardcode `field` (the
Newick exporter does not, it uses `info.newick`; `phylo_tree_distance` defaults to `field`).

### output

`params.get("output", self.name)` (`phylo_neighbor_joining.py:75`); safe to omit.

## 4. Code logic (step by step)

1. Empty-input guard (`phylo_neighbor_joining.py:69`).
2. Parameters (`:72-76`).
3. Dimension check against the declared names (`:78-81`).
4. Label-set comparison; a mismatch is fatal (`:84-85`). Order is then normalised: names are sorted by label value and
   the matrix is reordered with `np.ix_` (`:86-90`), so permuted axes are accepted.
5. Missing-value sweep: any `NaN`/`inf` is fatal (`:91-92`).
6. `neighbor_joining(matrix, names)` from `_phylo_infer` returns `(edges, newick)` (`:94`) — see §5 for the algorithm.
7. Four parallel columns are assembled: parent label-encoder codes (`:96-98`), branch lengths (`:99`), depth computed by
   walking parents to the root with a cycle guard (`:100-111`), and the `is_leaf` flag (`:112-116`).
8. `np.column_stack(...)`, `Form` with both labels and the four `info` keys, `validate()`, publish (`:117-133`).
9. Export `n_tips`, `n_nodes`, `total_branch_length` (`:134-138`).

Contract disagreements: the output contract declares `ndim: 2, numeric: true` with open metadata and **no** dimension
names, so `operon_validate` cannot prove `node`/`field` for a downstream tree consumer; the runtime form carries them.

## 5. Mathematics

Neighbour joining (Saitou–Nei) on an `n x n` distance matrix `d`.

For the current cluster set of size `n >= 3`, with row sums `r_i = sum_k d_ik`, the Q criterion is

```
Q_ij = (n - 2) d_ij - r_i - r_j
```

The pair minimising `Q` is joined (strict `<`, first minimum in row-major order, so ties are broken deterministically by
index). The limb lengths assigned are

```
l_i = d_ij / 2 + (r_i - r_j) / (2 (n - 2))
l_j = d_ij - l_i
```

and the reduced matrix is updated by

```
d_(ij),k = (d_ik + d_jk - d_ij) / 2
```

Iterating until two clusters remain, the last two are attached to a synthetic root named `Root`, each with branch length
`d/2`. The emitted Newick is built from that rooted structure (`_phylo_infer.py:167-183`) and serialised with `%.10g`
length precision.

Properties and assumptions:

* NJ is consistent when `d` is an additive tree metric; then the reconstructed tree is the true tree and all limbs are
  non-negative. For noisy estimates it is a fast heuristic, not a likelihood or parsimony optimum.
* NJ does **not** assume a molecular clock: it fits an unrooted tree with a free root position, which is why its output
  is only "rooted" at the synthetic `Root` and why `depth` here is a hop count from that arbitrary root, not a time.
* `l_i` may be negative. This implementation keeps it (no clipping) — mathematically correct for an additive metric,
  but a symptom of non-additivity for estimated distances. Negative limbs are exactly what `phylo_tree_distance` rejects
  as `node '<label>' has a negative branch length`.
* The `(n - 2)` factor in `Q` is what distinguishes NJ from UPGMA's plain-minimum merge: it corrects for the fact that a
  long external branch inflates all its distances, which is the long-branch attraction failure mode of UPGMA.
* Complexity: naive implementation `O(n^3)` time (each of `n` merges scans `O(n^2)` and updates `O(n)` distances) and
  `O(n^2)` space.

`total_branch_length` is the sum of all non-root branch lengths, a tree-size statistic, not a divergence.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| `in-0` unconnected | hard error |
| dims not exactly `[taxon_dim, taxon_b_dim]` | hard error |
| row and column label sets differ | hard error |
| matrix contains `NaN`/`inf` | hard error |
| non-symmetric matrix | `phylo_neighbor_joining: distance matrix must be symmetric` from the shared core |
| negative matrix entry | `phylo_neighbor_joining: distances must be non-negative` |
| non-additive matrix (e.g. pairwise deletion) | **SILENT**: negative limbs are emitted, and the Newick string can carry negative branch lengths |
| two taxa only | **SILENT**: the loop never runs and the root is the single internal node; a 1x1 matrix yields a one-node "tree" |
| the tree is consumed by `phylo_tree_distance` | may fail with `node '...' has a negative branch length` |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `phylo_neighbor_joining: a distance matrix is required` | nothing wired | wire `phylo_distance_matrix` |
| `phylo_neighbor_joining: expected [taxon, taxon_b], got [...]` | dims renamed or upstream form is not a matrix | fix `taxon_dim`/`taxon_b_dim` |
| `phylo_neighbor_joining: row and column labels differ` | axis labels out of sync | rebuild the matrix |
| `phylo_neighbor_joining: distance matrix contains missing values` | `NaN` from an upstream failure | fix upstream (`some pairs have no comparable sites`) |
| `phylo_neighbor_joining: cycle in constructed tree` | corrupted parent map | report a bug; the guard means the walk exceeded `n` steps |
| `phylo_neighbor_joining: distance matrix is not square` | non-square form | fix upstream |
| `phylo_neighbor_joining: distance matrix must be symmetric` | asymmetric matrix (atol 1e-9) | symmetrise upstream |
| `phylo_neighbor_joining: distances must be non-negative` | negative distance | fix upstream |

(The last three are raised by the shared core `_phylo_infer.py:103-111` but already carry this operator's prefix.)

## 7. Complexity and resources

| phase | time | space |
| --- | --- | --- |
| label checks + reorder | `O(N^2)` | `O(N^2)` |
| NJ iterations | `O(N^3)` | `O(N^2)` |
| node-table assembly | `O(N)` | `O(N)` |

Dominant line: the merge loop `_phylo_infer.py:114-155`. `estimate_memory` is not specialised (inherits
`max(size * 2, 8 MiB)` semantics); memory mode `full`. For the `N <= 20`-ish protein families in scope this is
milliseconds; the cubic term only matters for hundreds of taxa.

## 8. Environment, dependencies, resources

* Environment: `core`; nothing to prepare.
* Dependencies: `numpy` only; `supports_cuda: false`; no network.
* Resources: `memory_modes = ["full"]`, `estimate = estimate_memory`.
* Degradation: missing `numpy` fails at import; no fallback.

## 9. Recommended usage (verified recipes)

`FastaReader` -> `phylo_distance_matrix` -> `phylo_neighbor_joining` -> export Newick:

```json
{
  "nodes": [
    {"id": "aln", "kind": "source", "title": "Aligned family",
     "source": {"reader": "FastaReader", "path": "data/family.aln.fasta",
                "dims": ["sequence", "position"],
                "labels": {"sequence": "builtin", "position": "auto"}, "args": {}}},
    {"id": "dm", "kind": "operator", "operator": "phylo_distance_matrix",
     "params": {"model": "jc69", "deletion": "complete", "output": "distance_matrix"}},
    {"id": "tree", "kind": "operator", "operator": "phylo_neighbor_joining",
     "params": {"taxon_dim": "taxon", "taxon_b_dim": "taxon_b",
                "node_dim": "node", "field_dim": "field", "output": "tree"}}
  ],
  "edges": [
    {"id": "aln-dm", "source": "aln", "target": "dm", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "dm-tree", "source": "dm", "target": "tree", "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Proving jobs: `exec-1a87db801b5243a4ab9f2355e430af9f` (step `extra`, `ok`) plus 15 replicate jobs
(`exec-7f47ffcbfc7b4e159bfddd626560eca2` ... `exec-97042052cc48443db39080f6631c1d79`) that built 20 chains per graph as
bootstrap replicates.

| do | don't |
| --- | --- |
| export Newick from **this** operator | export Newick from `neighbor_joining` or `upgma`; they write no `info.newick` |
| use it as the tree producer for `phylo_tree_distance` after a `complete`-deletion matrix | feed it a `pairwise` matrix and then require non-negative branches |
| record `n_tips`/`n_nodes`/`total_branch_length` with the tree | treat `depth` as time |

## 10. Pitfalls

1. **Symptom**: Newick export fails for a tree that "worked". **Root cause**: the exporter reads `info.newick`
   (`_export_domain.py:101-108`); the sibling operators `neighbor_joining` and `upgma` do not write it and fail with
   `Newick export requires a complete tree in info.newick; a distance matrix is not a tree`. **Fix**: use this operator.
2. **Symptom**: `node '20' has a negative branch length` in a later comparison step. **Root cause**: a negative NJ limb
   survived (`_phylo_infer.py:128-129` has no clipping). Numeric-looking labels occur when the producer numbered its
   nodes positionally. **Fix**: clean or trim the alignment, or switch the distance deletion mode to `complete`.
3. **Symptom**: `row and column labels differ`. **Root cause**: the matrix was built with mismatched taxon lists. **Fix**:
   regenerate from one alignment.
4. **Symptom**: the tree is rooted at `Root` and `depth` looks arbitrary. **Root cause**: NJ has no clock; the root is
   synthetic. **Fix**: reroot downstream if a biological outgroup is required.
5. **Symptom**: two runs give different tie-broken topologies. **Root cause**: `argmin` order in `Q` (`_phylo_infer.py:123-125`)
   is deterministic but input-order dependent. **Fix**: sort taxa deterministically upstream.
   `UPSTREAM:` the sidecar does not mention that negative limbs are preserved, which is the main source of downstream
   rejections (`library/seed/src/task/step/steps/phylo_neighbor_joining.PhyloNeighborJoiningStep.md:6`).

## 11. Pre-submit checklist

* [ ] Upstream matrix is square, symmetric, zero-diagonal, non-negative, finite.
* [ ] `taxon_dim`/`taxon_b_dim` match the producer exactly.
* [ ] Downstream tree consumers accept the branch lengths (or the matrix was `complete`-deletion).
* [ ] Newick export is attached to **this** step, not to `neighbor_joining`/`upgma`.
* [ ] `n_tips` equals the number of input taxa.

## 12. Evidence

| item | value |
| --- | --- |
| verified jobs | `exec-1a87db801b5243a4ab9f2355e430af9f` (step `extra`) and 15 replicate bootstrap jobs, all `ok` |
| verified chain | `FastaReader` -> `phylo_distance_matrix` -> `phylo_neighbor_joining` (20 chains per graph) |
| output shape | `[2N-1, 4]`, fields `parent`, `branch_length`, `depth`, `is_leaf` (`phylo_neighbor_joining.py:95`) |
| newick | `info["newick"]`, ends with `;` (`_phylo_infer.py:163-164`) |
| export payload | `n_tips`, `n_nodes`, `total_branch_length` (`phylo_neighbor_joining.py:134-138`) |
| source | `library/seed/src/task/step/steps/phylo_neighbor_joining.py`; algorithm in `library/seed/src/task/step/steps/_phylo_infer.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `phylo_neighbor_joining` |

No `verdicts.json` row exists for this id (checked: the file has entries for `neighbor_joining`, `phylo_bootstrap`, `phylo_distance_matrix` and `phylo_tree_distance` only); the verdict `full` is taken from job evidence (all 16 runs `ok`, Newick present in `info.newick`).

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `figures/fig2_nj_trees.png` | `dcf503fc6c03f20e40a7f57a810e629d` | 419639 bytes |
| `results/boot/PF00001/t04_boot_PF00001_rep000.nwk` | `1c5ca86446d769928a63041928fc8f88` | 1955 bytes |

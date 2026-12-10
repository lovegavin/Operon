---
id: neighbor_joining
kind: operator
title: Neighbor joining tree
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.neighbor_joining:NeighborJoiningStep
category: Omics
env: core
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-1a87db801b5243a4ab9f2355e430af9f]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# neighbor_joining — Neighbor joining tree

## 0. Contract in one paragraph

`neighbor_joining` builds a neighbour-joining tree from a square distance matrix and returns **only** a four-field node
table (`parent`, `branch_length`, `depth`, `is_leaf`). It performs the same Q-criterion NJ as `phylo_neighbor_joining`
but differs in two decisive ways: negative limb lengths are clipped to `0.0` (and counted in `info`), and it does **not**
write `info["newick"]`, so its output cannot be exported as Newick. It accepts any 2-D numeric matrix whose two axes
carry matching labels; it does not require `sequence_codes` metadata.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `neighbor_joining` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.neighbor_joining:NeighborJoiningStep` |
| declaring module | `library/seed/src/task/step/steps/neighbor_joining.py` (126 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/neighbor_joining.NeighborJoiningStep.md` (61 lines, generated) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Omics |
| related operators | `phylo_neighbor_joining` (same algorithm, Newick-capable), `upgma`, `phylo_tree_distance`, `phylo_distance_matrix` |

Declared dependency: `numpy>=1.26` with declared `dependency_imports`. Declared purpose is carried by the module
docstring (`library/seed/src/task/step/steps/neighbor_joining.py:1-13`), which states the Q criterion and the limb
formulas.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D `[taxon_dim, taxon_b_dim]` | identical label sets on both axes | none — contract `info` is `{}` | yes, arity 1 | dimension mismatch is rejected by the shared distance helper (`neighbor_joining.py:65`) before any tree work |
| out | 2-D `[node_dim, field_dim]` | `node`: tips plus `Internal{k}`; `field`: `parent`, `branch_length`, `depth`, `is_leaf` | numeric `float32` | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `encoders` | `_tree_build_common.py:103-108` | yes (tree consumers) | `{field_dim: {"parent": <label encoder>}}`; root parent decodes to `None` |
| `negative_branches_clipped` | `_tree_build_common.py:107` | conditional | present only when a negative limb was clipped; an integer count |
| `missing_code` | `_tree_build_common.py:105` | no | `NaN` (root branch length) |

**There is no `newick` key.** This is machine-verified at `_tree_build_common.py:103-108`: the dict contains exactly
`missing_code`, `encoders`, and optionally `negative_branches_clipped`.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `taxon_dim` | string | `taxon` | must match the matrix row axis | no | input row axis | rejected by the shared helper if absent |
| `taxon_b_dim` | string | `taxon_b` | must match the matrix column axis | no | input column axis | same |
| `node_dim` | string | `node` | any name | no | output row axis | — |
| `field_dim` | string | `field` | any name | no | output column axis | — |
| `output` | string | none (falls back to `self.name`) | any form name | no | publication name | — |

### taxon_dim / taxon_b_dim

Consumed by `distance_input(form, taxon_dim, taxon_b_dim, "neighbor_joining")` (`neighbor_joining.py:65`), which
validates in this order: label count `>= 2`, then zero diagonal, then non-negativity (`_tree_build_common.py:57-66`).

### output

The descriptor declares **no default** for `output` and gives it the Chinese title `输出名称`. The implementation
falls back to `self.name` (`neighbor_joining.py:62`), so omitting it is safe at the engine level, but a UI that renders
the schema title will show Chinese text in an otherwise English product. `UPSTREAM:` documentation/locale defect.

## 4. Code logic (step by step)

1. Parameters resolved (`neighbor_joining.py:61-64`), `output` falling back to `self.name`.
2. `distance_input(...)` (`:65`) -> `matrix, names`, with the three guards listed above.
3. `_neighbor_joining(matrix, names)` (`:66`) returns a `TreeNode` root plus the count of clipped limbs.
4. `build_tree_form(root, node_dim, field_dim, "neighbor_joining", negative)` (`:67`) walks the tree post-order and
   assembles the four columns, the parent encoder and `info` (`_tree_build_common.py:69-119`).
5. Publish and export `n_taxa`, `taxa`, `negative_branches_clipped`, `method` (`neighbor_joining.py:68-74`).

Contract disagreements: the operator is categorised `Omics` although it is a phylogenetics tool, and its declared
purpose lives only in the module docstring — the sidecar carries generated boilerplate instead of the Q-criterion
description.

## 5. Mathematics

With `n` current clusters, `d` the symmetrised matrix (`d <- (d + d^T)/2`, `neighbor_joining.py:83`), and row sums
`r_i = sum_k d_ik`:

```
Q_ij = (n - 2) d_ij - r_i - r_j
```

The minimal pair is merged (`argmin` over the matrix with the diagonal set to `+inf`), then

```
l_i = d_ij / 2 + (r_i - r_j) / (2 (n - 2))
l_j = d_ij - l_i
d_(ij),k = (d_ik + d_jk - d_ij) / 2
```

The final two clusters are attached to a synthetic root at `d/2` each.

Differences from `phylo_neighbor_joining`:

* Limbs are clipped: `l_i <- max(0, l_i)`, and every clip increments the negative counter
  (`neighbor_joining.py:100-105`, `:116-125`). A clipped limb makes the path lengths inconsistent with the input matrix,
  but guarantees a non-negative tree table that `phylo_tree_distance` will accept.
* Node naming is `Internal{k}` from a deterministic namer (`_tree_build_common.py:48-54`), not `N{k}`.
* The root is named implicitly (parent `None`), not `Root`.

Assumptions: same as NJ — additive metric for consistency, no molecular clock, `O(n^3)` time and `O(n^2)` space. Because
the tree is unrooted in interpretation and rooted only for storage, `depth` is a hop count from the arbitrary root and
must not be read as time. `total_branch_length` is not exported here (`n_taxa`, `taxa` are).

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| fewer than two taxa | `neighbor_joining: need at least two taxa` (`_tree_build_common.py:59-60`) |
| non-zero diagonal | `neighbor_joining: distance matrix diagonal must be zero` (`_tree_build_common.py:62-63`) |
| negative entry | `neighbor_joining: distances must be nonnegative` (`_tree_build_common.py:65-66`) |
| negative NJ limb | **clipped to 0** and counted — non-negative output by construction |
| Newick export attached downstream | hard error `Newick export requires a complete tree in info.newick; a distance matrix is not a tree` (`_export_domain.py:105`) |
| `method` string inspected by a report | it reports the algorithm name, not a model; no substitution model is recorded |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `neighbor_joining: need at least two taxa` | 1x1 or empty matrix | provide >= 2 taxa |
| `neighbor_joining: distance matrix diagonal must be zero` | upstream diagonal not zeroed (atol 1e-8) | zero the diagonal upstream |
| `neighbor_joining: distances must be nonnegative` | negative distance | fix the producer |
| `Newick export requires a complete tree in info.newick; a distance matrix is not a tree` | exporter wired to this step | export from `phylo_neighbor_joining` instead |

## 7. Complexity and resources

| phase | time | space |
| --- | --- | --- |
| validation + symmetrisation | `O(N^2)` | `O(N^2)` |
| merge loop | `O(N^3)` | `O(N^2)` |
| form build (post-order) | `O(N)` | `O(N)` |

Dominant line: `neighbor_joining.py:87-115`. Memory mode `full`; for the verified 10-50 taxon families this is trivial.

## 8. Environment, dependencies, resources

* Environment: `core`; nothing to prepare or repair.
* Dependencies: `numpy>=1.26` (declared); no `scipy`, no network, `supports_cuda: false`.
* Resources: `memory_modes = ["full"]`, `estimate = estimate_memory`.

## 9. Recommended usage (verified recipes)

`FastaReader` -> `phylo_distance_matrix` -> `neighbor_joining` -> table exporter:

```json
{
  "nodes": [
    {"id": "aln", "kind": "source", "title": "Aligned family",
     "source": {"reader": "FastaReader", "path": "data/family.aln.fasta",
                "dims": ["sequence", "position"],
                "labels": {"sequence": "builtin", "position": "auto"}, "args": {}}},
    {"id": "dm", "kind": "operator", "operator": "phylo_distance_matrix",
     "params": {"model": "protein", "deletion": "complete", "output": "distance_matrix"}},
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

Proving job: `exec-1a87db801b5243a4ab9f2355e430af9f`, step `extra`, status `ok` (this job built both this tree and the
UPGMA tree from one protein/pairwise matrix).

| do | don't |
| --- | --- |
| use it when the tree table is consumed by a table/report step | wire its output to a Newick exporter |
| check `negative_branches_clipped` in the report | assume the tree is additive |
| keep `node_dim = "node"`, `field_dim = "field"` for downstream tools | expect a `Root` node |

## 10. Pitfalls

1. **Symptom**: `Newick export requires a complete tree in info.newick; a distance matrix is not a tree`. **Root cause**:
   `build_tree_form` never writes `newick` (`_tree_build_common.py:103-108`). **Fix**: use `phylo_neighbor_joining`.
2. **Symptom**: zero-length internal branches. **Root cause**: negative limbs clipped at `:100-105`. **Fix**: treat
   polytomies as unresolved; check `negative_branches_clipped`.
3. **Symptom**: `distance matrix diagonal must be zero`. **Root cause**: the helper checks `allclose(diag, 0, atol=1e-8)`
   (`_tree_build_common.py:62-63`). **Fix**: zero the diagonal before this step.
4. **Symptom**: parameter panel shows Chinese text. **Root cause**: the descriptor's `output` title is `输出名称`.
   **Fix**: none from the graph; `UPSTREAM:` locale defect.
5. **Symptom**: `depth` interpreted as time. **Root cause**: arbitrary root placement. **Fix**: document it as a hop count.

## 11. Pre-submit checklist

* [ ] Matrix square, zero diagonal, non-negative, symmetric.
* [ ] No Newick export wired to this step.
* [ ] `negative_branches_clipped` is zero, or recorded in the report.
* [ ] Downstream consumer expects `Internal{k}` names and accepts zero-length branches.

## 12. Evidence

| item | value |
| --- | --- |
| verified job | `exec-1a87db801b5243a4ab9f2355e430af9f`, step `extra`, `ok` |
| verified chain | `FastaReader` -> `phylo_distance_matrix` -> `neighbor_joining` |
| output shape | `[2N-1, 4]` fields `parent`, `branch_length`, `depth`, `is_leaf` (`_tree_build_common.py:69-119`) |
| export payload | `n_taxa`, `taxa`, `negative_branches_clipped`, `method` (`neighbor_joining.py:69-74`) |
| source | `library/seed/src/task/step/steps/neighbor_joining.py`; builder in `library/seed/src/task/step/steps/_tree_build_common.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `neighbor_joining` |

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `figures/fig2_nj_trees.png` | `dcf503fc6c03f20e40a7f57a810e629d` | 419639 bytes |

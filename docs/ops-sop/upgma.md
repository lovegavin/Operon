---
id: upgma
kind: operator
title: UPGMA tree
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.upgma:UpgmaStep
category: Omics
env: core
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-1a87db801b5243a4ab9f2355e430af9f]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# upgma — UPGMA tree

## 0. Contract in one paragraph

`upgma` builds an ultrametric, rooted tree by unweighted pair-group method with arithmetic mean: it repeatedly merges the
closest pair of clusters, sets the parent height to half the merged distance, gives each child the difference between that
height and its own, and re-estimates distances to the new cluster as a cluster-size-weighted average. Because every merge
height is a distance from the tips, the resulting tree implies a strict molecular clock — every tip sits at the same
height above the root. It emits only a four-field node table and, like `neighbor_joining`, writes no `info["newick"]`.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `upgma` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.upgma:UpgmaStep` |
| declaring module | `library/seed/src/task/step/steps/upgma.py` (118 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/upgma.UpgmaStep.md` (57 lines, generated) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Omics |
| related operators | `neighbor_joining` (same output shape, different algorithm), `phylo_neighbor_joining` (Newick-capable), `phylo_tree_distance` |

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D `[taxon_dim, taxon_b_dim]` | matching sets on both axes | none — contract `info` is `{}` | yes, arity 1 | dimension mismatch rejected by the shared distance helper (`upgma.py:61`) |
| out | 2-D `[node_dim, field_dim]` | `node`: tips plus `Internal{k}`; `field`: `parent`, `branch_length`, `depth`, `is_leaf` | numeric `float32` | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `encoders` | `_tree_build_common.py:103-108` | yes | `{field_dim: {"parent": <label encoder>}}` |
| `negative_branches_clipped` | `_tree_build_common.py:107` | conditional | count of child lengths clipped to 0 (can occur when an ultrametric merge produces a child lower than the new height) |
| `missing_code` | `_tree_build_common.py:105` | no | `NaN` for the root branch length |

No `newick` key — verified at `_tree_build_common.py:103-108`.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `taxon_dim` | string | `taxon` | must match matrix rows | no | input row axis | rejected by the shared helper |
| `taxon_b_dim` | string | `taxon_b` | must match matrix columns | no | input column axis | same |
| `node_dim` | string | `node` | any | no | output row axis | — |
| `field_dim` | string | `field` | any | no | output column axis | — |
| `output` | string | none (falls back to `self.name`) | any form name | no | publication name | — |

The descriptor gives `output` the Chinese title `输出名称` and no default; the code falls back to `self.name`
(`upgma.py:60`). `UPSTREAM:` locale/documentation defect, shared with `neighbor_joining`.

## 4. Code logic (step by step)

1. Parameters (`upgma.py:57-60`).
2. `distance_input(form, taxon_dim, taxon_b_dim, "upgma")` (`:61`): `>= 2` taxa, zero diagonal, non-negative entries
   (`_tree_build_common.py:57-66`).
3. `_upgma(matrix, names)` (`:62`) — see §5.
4. `build_tree_form(root, node_dim, field_dim, "upgma", negative)` (`:63`): post-order walk, parent encoder, `depth`,
   `is_leaf`, `info` (`_tree_build_common.py:69-119`).
5. Publish and export (`upgma.py:64-70`).

Contract disagreements: `upgma` is filed under `Omics` although it is a molecular-phylogenetics method, and its output
shape is intentionally identical to `neighbor_joining` — a consumer cannot tell which algorithm produced a table except
by the exported `method` field, which is absent from the form's `info`.

## 5. Mathematics

Let `d` be the symmetrised distance matrix (`upgma.py:79`) and `s_i` the size (number of tips) of cluster `i`, initially 1.

At each step, choose the pair with the smallest `d_ij` (diagonal set to `+inf`; `argmin` order breaks ties
deterministically). Then

```
h_parent = d_ij / 2
l_child  = max(0, h_parent - h_child)          for each of the two children
d_(ij),k = (s_i d_ik + s_j d_jk) / (s_i + s_j)
s_(ij)   = s_i + s_j
```

The last remaining cluster becomes the root with `length = NaN`, `parent = None` (`upgma.py:115-117`).

Interpretation:

* `h` is the height of the merge above the tips, i.e. an estimated divergence time under a strict clock. `d_ij / 2`
  assumes the two lineages diverged `d_ij/2` substitutions ago from a common ancestor.
* The arithmetic-mean update is what makes UPGMA a *weighted* average over all cross-cluster pairs: after `k` merges the
  distance between two clusters is the mean of all `s_i * s_j` pairwise distances between their members. This is the
  "arithmetic mean" in the name (unweighted at the pair level, weighted at the cluster level).
* **Molecular-clock assumption**: UPGMA is consistent only if the true tree is ultrametric — substitution rates equal
  across all lineages. Under rate heterogeneity it tends to be positively misled: the fastest-evolving lineage is
  attached too deep, the slowest too shallow. It cannot represent a non-clock tree at all; the output is always
  ultrametric from the root.
* No Q criterion: unlike NJ, UPGMA does not correct for long external branches, which is exactly why it is more
  sensitive to long-branch attraction.
* `max(0, ...)` clipping: in a perfectly ultrametric setting the child height never exceeds the parent height, so clips
  are a signal that the input violates the clock. When clipping happens, the path length from a tip to the root is no
  longer constant, so `depth` (hop count) stays meaningful but branch lengths no longer encode a strict clock.
* Complexity: `O(n^3)` time, `O(n^2)` space, same as NJ.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| fewer than two taxa | `upgma: need at least two taxa` (`_tree_build_common.py:59-60`) |
| non-zero diagonal | `upgma: distance matrix diagonal must be zero` (`:62-63`) |
| negative entry | `upgma: distances must be nonnegative` (`:65-66`) |
| clock-violating input | **SILENT**: a tree is still produced; branch lengths are clipped and the result is not ultrametric |
| rate heterogeneity | **SILENT**: wrong topology, no warning |
| Newick export wired here | hard error `Newick export requires a complete tree in info.newick; a distance matrix is not a tree` |
| output compared with an NJ tree | **SILENT**: identical schema and node names, so only `negative_branches_clipped`/shape distinguish them |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `upgma: need at least two taxa` | matrix smaller than 2x2 | add taxa |
| `upgma: distance matrix diagonal must be zero` | diagonal not zeroed | zero it upstream |
| `upgma: distances must be nonnegative` | negative distance | fix the producer |
| `Newick export requires a complete tree in info.newick; a distance matrix is not a tree` | exporter wired here | export from `phylo_neighbor_joining` |

## 7. Complexity and resources

| phase | time | space |
| --- | --- | --- |
| validation + symmetrisation | `O(N^2)` | `O(N^2)` |
| merge loop (scan + update) | `O(N^3)` | `O(N^2)` |
| form build | `O(N)` | `O(N)` |

Dominant line: `upgma.py:84-114`. Memory mode `full`.

## 8. Environment, dependencies, resources

* Environment: `core`.
* Dependencies: `numpy`; `supports_cuda: false`; no network.
* Resources: `memory_modes = ["full"]`, `estimate = estimate_memory`.

## 9. Recommended usage (verified recipes)

`FastaReader` -> `phylo_distance_matrix` -> `upgma` (ultrametric dendrogram for a clock-like family):

```json
{
  "nodes": [
    {"id": "aln", "kind": "source", "title": "Aligned family",
     "source": {"reader": "FastaReader", "path": "data/family.aln.fasta",
                "dims": ["sequence", "position"],
                "labels": {"sequence": "builtin", "position": "auto"}, "args": {}}},
    {"id": "dm", "kind": "operator", "operator": "phylo_distance_matrix",
     "params": {"model": "jc69", "deletion": "complete", "output": "distance_matrix"}},
    {"id": "up", "kind": "operator", "operator": "upgma",
     "params": {"taxon_dim": "taxon", "taxon_b_dim": "taxon_b",
                "node_dim": "node", "field_dim": "field", "output": "upgma_tree"}}
  ],
  "edges": [
    {"id": "aln-dm", "source": "aln", "target": "dm", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "dm-up", "source": "dm", "target": "up", "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Proving job: `exec-1a87db801b5243a4ab9f2355e430af9f`, step `extra`, status `ok` — the same matrix also fed
`neighbor_joining`, and `phylo_tree_distance` later compared the two topologies.

| do | don't |
| --- | --- |
| use UPGMA when a clock is defensible (same gene, similar lineages) | use it as a general-purpose tree builder |
| report the clipping count | read branch lengths as divergence times when clips occurred |
| compare it to NJ with `phylo_tree_distance` | assume identical schemas imply identical algorithms |

## 10. Pitfalls

1. **Symptom**: all tips look equidistant from the root but the alignment has obvious rate variation. **Root cause**: UPGMA
   enforces ultrametricity by construction. **Fix**: use NJ or a likelihood method.
2. **Symptom**: `negative_branches_clipped > 0`. **Root cause**: `max(0, h_parent - h_child)` at `upgma.py:96-102`; the
   input violated the clock. **Fix**: treat the tree as a clustering dendrogram, not a timed phylogeny.
3. **Symptom**: Newick export fails. **Root cause**: no `info.newick` (`_tree_build_common.py:103-108`). **Fix**: export
   from `phylo_neighbor_joining`.
4. **Symptom**: the same graph produces a different topology from NJ. **Root cause**: different criteria (minimum distance
   vs Q). **Fix**: expected; quantify with `phylo_tree_distance`.
5. **Symptom**: parameter UI shows Chinese. **Root cause**: schema title `输出名称`. **Fix**: `UPSTREAM:` locale defect.

## 11. Pre-submit checklist

* [ ] The family is plausibly clock-like, or the tree is labelled as a clustering dendrogram.
* [ ] Matrix zero-diagonal, non-negative.
* [ ] No Newick exporter attached.
* [ ] `negative_branches_clipped` inspected.

## 12. Evidence

| item | value |
| --- | --- |
| verified job | `exec-1a87db801b5243a4ab9f2355e430af9f`, step `extra`, `ok` |
| verified chain | `FastaReader` -> `phylo_distance_matrix` -> `upgma` |
| output shape | `[2N-1, 4]`, fields `parent`, `branch_length`, `depth`, `is_leaf` |
| export payload | `n_taxa`, `taxa`, `negative_branches_clipped`, `method` (`upgma.py:65-70`) |
| source | `library/seed/src/task/step/steps/upgma.py`; builder in `library/seed/src/task/step/steps/_tree_build_common.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `upgma` |

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `figures/fig4_tree_robustness.png` | `7872de7f864b6435e37672a4f8433a57` | 67391 bytes |

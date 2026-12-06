---
id: phylo_tree_distance
kind: operator
title: Tree topology distance
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.phylo_tree_distance:PhylotreeDistanceStep
category: Genome
env: core
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-3607eafd5e7d45a7a3732ec5bc743e1f, exec-6412896aa940477f952f30f671149580]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# phylo_tree_distance — Tree topology distance

## 0. Contract in one paragraph

`phylo_tree_distance` compares two rooted tree tables on the same tips and returns nine numbers: tip count, Robinson–Foulds
distance, its maximum, normalised RF, shared and per-tree split counts, the Kuhner–Felsenstein branch score, and an
`identical` flag. Both inputs must be tree tables that carry an **encoded parent column** in `info.encoders` — a table
whose `parent` field is plain text cannot be decoded and is rejected — and neither may contain a negative branch length.
The output is a `[statistic, value]` table whose statistics have different units, so it is a report form, not a metric
vector to average over.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `phylo_tree_distance` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.phylo_tree_distance:PhylotreeDistanceStep` |
| declaring module | `library/seed/src/task/step/steps/phylo_tree_distance.py` (117 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/phylo_tree_distance.PhylotreeDistanceStep.md` (48 lines, generated) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Genome |
| related operators | `phylo_neighbor_joining` (Newick-capable tree producer), `neighbor_joining`, `upgma`, `tree_consensus` |

Declared purpose: "Compare two trees on the same tips: Robinson-Foulds distance, normalised RF and Kuhner-Felsenstein
branch score" (`library/seed/src/task/step/steps/phylo_tree_distance.PhylotreeDistanceStep.md:6`).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D `[node_dim, field_dim]` (defaults `node`, `field`) | `node`: all node labels; `field`: at least `parent`, `branch_length`, `is_leaf` | `info.encoders[field_dim]["parent"]` must hold a label encoder with `inverse_transform` | yes (tree A) | `phylo_tree_distance: two trees are required` (`phylo_tree_distance.py:80-81`) |
| in-1 | same as `in-0` | same | same | yes (tree B) | same |
| out | 2-D `[statistic_dim, "value"]` — the second axis name is **hardcoded** `value` | `statistic`: nine fixed labels; `value`: one column named `value` | numeric `float64` (mixed units) | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `n_tips` | `_phylo_infer.py:236` | no | shared tip count |
| `rf` | `:237` | no | Robinson–Foulds distance |
| `max_rf` / `normalized_rf` | `:238-239` | no | denominator and normalised value |
| `shared_splits` / `splits_a` / `splits_b` | `:240-242` | no | split-set cardinalities |
| `branch_score` | `:243` | no | Kuhner–Felsenstein score |
| `identical` | `:244` | no | boolean (`rf == 0`) |

The `info` is `dict(summary)` (`phylo_tree_distance.py:110`), so it is the same nine values as the data column.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `node_dim` | string | `node` | must exist on both inputs | no | node axis name | `phylo_tree_distance (tree A): expected dims 'node' and 'field', got [...]` |
| `field_dim` | string | `field` | must exist on both inputs | no | field axis name | same |
| `statistic_dim` | string | `statistic` | any | no | output row axis name | — |
| `output` | string | `tree_distance` | any form name | no | publication name | — |

### node_dim / field_dim

Both are passed to `load_tree` for each input with the labels `"phylo_tree_distance (tree A)"` and
`"phylo_tree_distance (tree B)"` (`phylo_tree_distance.py:88-89`), so every decode error names which tree failed. The
same names must work for both inputs; there is no per-input override.

### output

`params.get("output", "tree_distance")`; safe to omit. The second output dimension is not parameterised — only
`statistic_dim` is (`:105`).

## 4. Code logic (step by step)

1. Arity guard: two inputs (`phylo_tree_distance.py:80-81`).
2. Parameters (`:82-86`).
3. `load_tree` for tree A and tree B (`:88-89`): validates 2-D shape, axis names, node-label contiguity, required fields,
   the encoded parent column, parent decoding, single root, branch-length presence and sign, and leaf-flag consistency
   (`_phylo_common.py:53-149`).
4. `robinson_foulds(tree_a, tree_b)` (`:90` -> `_phylo_infer.py:216-242`): tip-set equality, split sets, RF, KF.
5. Nine values collected in fixed order (`:91-101`), cast to `float64` (`:102`), wrapped in a `Form` with
   `dims=[statistic_dim, "value"]`, both label maps and `info=dict(summary)` (`:103-111`), validated and published.
6. Export the summary dict (`:114`).

Contract disagreements: the output contract declares open axes but the value axis is hardcoded `value`; the nine
statistics mix counts and distances in one column; and the operator is categorised `Genome` while its only siblings in
this area are `Phylogenetics`/`Omics`.

## 5. Mathematics

**Splits.** For a rooted tree `t` with tip set `X`, `splits(t)` (`_phylo_infer.py:186-202`) walks every internal node
except the root and keeps those whose descendant tip set `A` satisfies `2 <= |A| <= |X| - 2`. Each is canonicalised as
the smaller side of the bipartition (ties by lexicographic comparison of the sorted tuples), so a split is an unordered
pair `{A, A^c}` represented once. The split's value in this map is the branch length of the edge above it.

**Robinson–Foulds distance.**

```
rf(A, B) = |splits(A) Δ splits(B)| = |splits(A) \ splits(B)| + |splits(B) \ splits(A)|
```

`rf` counts **topological disagreement only**; branch lengths are ignored, so two trees with identical splits but wildly
different lengths have `rf = 0` and `identical = true`.

**Normalisation.** With `n = |X|` tips, a fully resolved (binary) tree has `n - 3` internal edges, so the largest possible
symmetric difference is

```
max_rf = 2 (n - 3)
nRF    = rf / max_rf            (0.0 when max_rf = 0, i.e. n <= 3)
```

`nRF` is in `[0, 1]`; `0` means identical split sets, `1` means no shared non-trivial split (e.g. two completely
different binary topologies). Note the denominator is the *maximum possible for binary trees*, so a comparison involving
a polytomous tree can never reach `1` in practice even when no split is shared.

**Branch score (Kuhner–Felsenstein).** Let `L_A(s)`, `L_B(s)` be the length assigned to split `s` (absent = 0). Then

```
branch_score = sqrt( sum_{s in A∩B} (L_A(s) - L_B(s))^2
                   + sum_{s in A\B} L_A(s)^2
                   + sum_{s in B\A} L_B(s)^2 )
```

This is a Euclidean distance in "split space", so it is sensitive to both topology and branch lengths; it is unbounded
above and its unit is substitutions per site.

**Other reported values.** `shared_splits = |splits(A) ∩ splits(B)|`, `splits_a`, `splits_b`, `n_tips`, and
`identical = (rf == 0)`.

Assumptions and interpretation:

* Both trees must be defined on **exactly** the same tip set (`trees do not share the same tip set` otherwise); there is
  no partial-overlap or quartet-based variant.
* RF treats all splits equally: a single-taxon misplacement costs two splits, and deep vs shallow disagreement is not
  weighted. This is the known low-resolution behaviour of RF — a large `nRF` means "different", a small one does not mean
  "similar in a biologically meaningful way".
* Because the split set excludes the root, re-rooting a tree does not change `rf` unless the root lies on a different
  edge that also changes which clades exist. Two differently rooted trees with the same unrooted topology have `rf = 0`.
* `normalized_rf` can be compared across tip counts; `rf` cannot.
* DoF: none — RF is a combinatorial distance, KF is a Euclidean norm. No p-value, no significance test, no correction for
  polytomies or for trees estimated with error.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| fewer than two inputs wired | hard error |
| tree table without `info.encoders[field]["parent"]` | hard error `tree table has no encoded parent column` |
| parent field stored as plain text (not encoder codes) | same hard error — it cannot be decoded |
| a negative branch length in either tree | hard error `node '<label>' has a negative branch length` |
| root carrying a non-zero branch length | hard error `the root must not carry a branch length` (a `0.0` or `NaN` root is accepted) |
| two roots / no root | hard error `expected exactly one root, found <k>` |
| non-identical tip sets | hard error `trees do not share the same tip set` |
| non-binary / star trees | **SILENT**: RF denominator stays `2(n-3)`, so `nRF` is deflated |
| branch lengths differ, topology equal | **SILENT** for `rf`/`identical`; only `branch_score` reflects it |
| `n <= 3` | `max_rf = 0`, `normalized_rf` set to `0.0` by convention |
| mixed units averaged | **SILENT**: averaging the `value` column mixes counts and distances |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `phylo_tree_distance: two trees are required` | only one input wired | wire both trees |
| `phylo_tree_distance (tree A): expected dims 'node' and 'field', got [...]` | axis names differ from the parameters | fix `node_dim`/`field_dim` |
| `phylo_tree_distance (tree A): tree table has no encoded parent column` | table built without a label encoder in `info` | use `phylo_neighbor_joining`/`neighbor_joining`/`upgma`/`NewickReader` output unchanged (do not strip `info`) |
| `phylo_tree_distance (tree A): node '20' has a negative branch length` | a negative limb survived upstream — typical for NJ on a `pairwise`-deletion matrix; the quoted value is the node label, and numeric labels occur when a producer numbered its nodes positionally | clean the alignment, use `complete` deletion, or build the tree with `neighbor_joining`/`upgma`, which clip |
| `phylo_tree_distance (tree A): the root must not carry a branch length` | root not normalised | set the root length to `0.0`/`NaN` |
| `phylo_tree_distance (tree A): expected exactly one root, found 2` | forest or multi-root table | rebuild the tree |
| `phylo_tree_distance: trees do not share the same tip set` | different taxa | prune to a common tip set |
| `phylo_tree_distance (tree B): parent codes contain missing values` | `NaN` in `parent` | rebuild the tree |

## 7. Complexity and resources

With `n` nodes per tree (roughly `2N-1`):

| phase | time | space |
| --- | --- | --- |
| `load_tree` x2 | `O(n)` | `O(n)` |
| `splits` x2 (descendant set per node) | `O(n^2)` worst case | `O(n^2)` sets |
| RF + KF | `O(S)` | `O(S)` |

Dominant line: the descendant-tip computation in `splits` (`_phylo_infer.py:186-202`). `estimate_memory` is
`max(size * 2, 4 MiB)` (`phylo_tree_distance.py:74-77`). Port cap 20 is irrelevant (two inputs). For hundreds of tips this
is still fast; `O(n^2)` set unions are the only superlinear term.

## 8. Environment, dependencies, resources

* Environment: `core`.
* Dependencies: `numpy` (and `math.sqrt`); no `Bio.Phylo` on this path; `supports_cuda: false`; no network.
* Resources: `memory_modes = ["full"]`, `estimate = estimate_memory`.

## 9. Recommended usage (verified recipes)

Two trees from one matrix -> `phylo_tree_distance`:

```json
{
  "nodes": [
    {"id": "aln", "kind": "source", "title": "Aligned family",
     "source": {"reader": "FastaReader", "path": "data/family.aln.fasta",
                "dims": ["sequence", "position"],
                "labels": {"sequence": "builtin", "position": "auto"}, "args": {}}},
    {"id": "dm", "kind": "operator", "operator": "phylo_distance_matrix",
     "params": {"model": "protein", "deletion": "pairwise", "output": "distance_matrix"}},
    {"id": "nj", "kind": "operator", "operator": "phylo_neighbor_joining",
     "params": {"output": "nj_tree"}},
    {"id": "up", "kind": "operator", "operator": "upgma",
     "params": {"output": "upgma_tree"}},
    {"id": "dist", "kind": "operator", "operator": "phylo_tree_distance",
     "params": {"node_dim": "node", "field_dim": "field",
                "statistic_dim": "statistic", "output": "tree_distance"}}
  ],
  "edges": [
    {"id": "aln-dm", "source": "aln", "target": "dm", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "dm-nj", "source": "dm", "target": "nj", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "dm-up", "source": "dm", "target": "up", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "nj-dist", "source": "nj", "target": "dist", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "up-dist", "source": "up", "target": "dist", "targetHandle": "in-1", "sourceHandle": "out"}
  ]
}
```

Proving jobs: `exec-3607eafd5e7d45a7a3732ec5bc743e1f` (step `sup1`, `ok`) compared NJ vs UPGMA built from the same
protein/pairwise matrix — `nRF` 0.4407 / 0.2143 / 0.4286 across three families; `exec-6412896aa940477f952f30f671149580`
(step `sup2`, `ok`) perturbed gap handling (`complete` vs `pairwise`) and distance model (`p` vs `protein`) and measured
`nRF` 0.343–0.571 (gap) and 0.847–1.000 (model) — model choice dominates the topology, gap handling matters less.

| do | don't |
| --- | --- |
| keep each tree's `info` (encoder) intact | strip or rebuild `info` before this step |
| use `neighbor_joining`/`upgma` (clipped limbs) or a cleaned `complete` matrix with `phylo_neighbor_joining` | feed a negative limb |
| report `nRF` with `n_tips` | average the `value` column |
| prune to a common tip set first | compare trees over different taxa |

## 10. Pitfalls

1. **Symptom**: `tree table has no encoded parent column`. **Root cause**: `load_tree` needs
   `info.encoders[field]["parent"].inverse_transform` (`_phylo_common.py:79-81`); a table persisted without `info`
   cannot be decoded. **Fix**: pass the tree form straight from its producer; never round-trip through a plain CSV.
2. **Symptom**: `node '20' has a negative branch length`. **Root cause**: an upstream NJ limb was negative
   (`_phylo_infer.py:128-129` does not clip); numeric labels come from producers that number nodes positionally.
   **Fix**: clean the alignment, use `complete` deletion, or build with `neighbor_joining`/`upgma` (clipped).
3. **Symptom**: `trees do not share the same tip set`. **Root cause**: different alignments or a filtered tree.
   **Fix**: prune both to the intersection.
4. **Symptom**: `rf = 0` but the trees look different. **Root cause**: RF ignores branch lengths; check `branch_score`.
   **Fix**: report both.
5. **Symptom**: `nRF` never reaches 1. **Root cause**: the denominator `2(n-3)` assumes binary trees; polytomies deflate
   it. **Fix**: resolve polytomies or report raw `rf`.

## 11. Pre-submit checklist

* [ ] Both inputs are tree tables with `info.encoders[field]["parent"]`.
* [ ] Tip sets are identical.
* [ ] No negative branch lengths (or the producer clips).
* [ ] Root length `0.0`/`NaN`, exactly one root.
* [ ] `n_tips`, `rf`, `nRF`, `branch_score` recorded together.

## 12. Evidence

| item | value |
| --- | --- |
| verified jobs | `exec-3607eafd5e7d45a7a3732ec5bc743e1f` (`sup1`), `exec-6412896aa940477f952f30f671149580` (`sup2`), both `ok` |
| verified results | `nRF` 0.4407 / 0.2143 / 0.4286 (NJ vs UPGMA); 0.343–0.571 (gap modes); 0.847–1.000 (p vs protein) |
| output shape | `[9, 1]`, dims `[statistic, value]` (`phylo_tree_distance.py:103-111`) |
| export payload | the nine-key summary (`:114`) |
| source | `library/seed/src/task/step/steps/phylo_tree_distance.py`; RF/KF in `library/seed/src/task/step/steps/_phylo_infer.py`; loader in `library/seed/src/task/step/steps/_phylo_common.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `phylo_tree_distance` |

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `figures/fig4_tree_robustness.png` | `7872de7f864b6435e37672a4f8433a57` | 67391 bytes |
| `tables/table10_bootstrap_support_summary.csv` | `6aa254a03fb4f805f44326807e349eee` | 416 bytes |

---
id: tree_consensus
kind: operator
title: Tree split consensus
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.tree_consensus:TreeConsensusStep
category: Phylogenetics
env: core
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-979e06241d024a5bb69b24fe1d2b1cf2, exec-92b61f5005e147a4803c028832b991aa, exec-5b3ca306e16544de89453e98d64a0601]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# tree_consensus — Tree split consensus

## 0. Contract in one paragraph

`tree_consensus` reads a 2-D table whose column labelled `tree` contains Newick strings, parses every tree, encodes each
non-trivial split by its smaller side, counts how often each split occurs, and returns one row per distinct split with
`support = count / total_trees`, the raw `count`, and `size =` the number of tips on the encoded side. It is the only
route in this batch for turning a set of replicate trees into clade support. Three schema parameters are declared
(`output`, `row_dim`, `field_dim`) but only `output` is read; omitting `output` raises `KeyError` because the code
indexes the parameter map directly.

## 1. Identity and provenance

| field | value |
| --- | --- |
| kind | operator |
| id | `tree_consensus` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.tree_consensus:TreeConsensusStep` |
| declaring module | `library/seed/src/task/step/steps/tree_consensus.py` (45 lines) |
| documentation sidecar | `library/seed/src/task/step/steps/tree_consensus.TreeConsensusStep.md` (7 lines) |
| library bundle | `operon-core` 1.0.4, protocol 3 / revision 3.7 |
| category | Phylogenetics |
| related operators | `phylo_bootstrap` (producer of replicate trees), `phylo_tree_distance`, `phylo_neighbor_joining` |

Declared purpose: "Support of clades across a set of trees." (`library/seed/src/task/step/steps/tree_consensus.TreeConsensusStep.md:5`),
followed by the claim "Synthetic data only." (`:7`) — **that claim is false**; see §10 and §12.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D, dims **hardcoded** `["row", "field"]` | the `field` axis must contain the label `tree`; the `row` axis carries one label per tree | a decoded text column: either an `info.encoders` entry for the `tree` field or a plain string | yes, arity 1 | `input dims must be ['row', 'field']`-style contract rejection; this operator's contract is `{dims: ["row","field"]}`, so `tree_consensus.py:13` (`form.dims[1]`) assumes the second axis is the field axis |
| out | 2-D `["entry", "statistic"]` (**hardcoded**) | `entry`: split labels joined with `|`; `statistic`: `support`, `count`, `size` | numeric `float64` | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `columns` | `_tree_common.py:136` | no | `["support", "count", "size"]` |
| `missing_code` | `_tree_common.py:136` | no | `NaN` |
| (none) | — | — | the input's `row_dim`/`field_dim` parameters never reach the contract: the input declaration is the literal `["row","field"]` (`tree_consensus.py:9`) |

Reading the tree column: `text_column(form, field, "tree")` (`_tree_common.py:142-156`) looks up
`form.labels[field]["tree"]`, takes that column of `form.data`, and decodes it through
`form.info["encoders"][field]["tree"].inverse_transform` when such an encoder exists, otherwise through `str(value)`.
A purely numeric table therefore yields `"1.0"` and fails Newick parsing — the tree column must be text-backed.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `output` | string | **none** | any form name | effectively yes | publication name; read as `ctx.step_params["output"]` | `KeyError: 'output'` if omitted |
| `row_dim` | string | `row` | any name | schema requires it | **ignored by the implementation** | — |
| `field_dim` | string | `field` | any name | schema requires it | **ignored by the implementation** | — |

### output

`parameters_schema` declares `{"type": "string"}` with no default, and `tree_consensus.py:45` uses subscript access
`ctx.step_params["output"]`. Always set it explicitly.

### row_dim / field_dim

Required by the JSON schema but never read: the code takes `field = form.dims[1]` (`:13`) and the row labels from
`form.labels[form.dims[0]]` (`:16`). Setting them to anything other than `row`/`field` changes neither the input
requirement (hardcoded in the contract) nor the output. `UPSTREAM:` dead parameters.

## 4. Code logic (step by step)

1. `form = inputs[0]` (`tree_consensus.py:12`).
2. `field = form.dims[1]` (`:13`) — the column axis name, whatever it is.
3. `texts = text_column(form, field, "tree")` (`:15`) — decoded Newick strings.
4. Row labels from `form.labels[form.dims[0]]`; if their count differs from `len(texts)` they are replaced by
   `tree0, tree1, ...` (`:16-18`). The labels are **not** used in the output.
5. For each text: `root = parse_newick(text)` (`:22`), `taxa = sorted(leaf names)` (`:23`), then a recursive `walk`
   that returns the leaf set and, for every non-root clade with `0 < len(clade) < n`, adds the canonical side
   (`:26-36`).
6. `counts[side] += 1`; `total += 1` per parsed tree (`:37-39`).
7. Emit one row per split in sorted label order: `[c/total, float(c), float(len(side))]` (`:42-44`) via `result_form`
   (`:45`).

Contract disagreements: the output dimension names are `entry`/`statistic`, not the declared `row_dim`/`field_dim`;
`support` divides by the number of **trees**, not by the number of distinct trees, so a duplicated input tree counts
twice; and a malformed Newick aborts the whole step instead of being skipped.

## 5. Mathematics

Let `T` be the set of input trees, `n` the number of distinct tips (taken per tree from its leaf names, `:23`), and for a
tree `t` let `C(t)` be the set of clades (tip sets) of its internal nodes excluding the root.

**Split encoding.** For a clade `A` with `0 < |A| < n`, the split is the unordered bipartition `{A, A^c}`. To canonicalise
it, encode the smaller side:

```
side(A) = A                     if |A| <= n/2
        = A^c                   if |A| >  n/2
label   = "|".join(sorted(side))
```

So a cherry of `n=6` tips `{A,B}` and the complementary clade of 4 tips both encode as `A|B`. Ties at exactly `n/2` keep
`A` (the `<=` test at `:31`). Trivial splits (`|A| = 1`) and the root split (`|A| = n`) are excluded by
`0 < len(clade) < n`.

**Support.** For each distinct split `s`:

```
count(s)   = |{ t in T : s in side(C(t)) }|
support(s) = count(s) / |T|
size(s)    = |side(s)|
```

Properties:

* `support` is a plain relative frequency in `[0, 1]`, not a probability and not a bootstrap-corrected value. It equals
  the bootstrap proportion only if `T` really are bootstrap replicates of one reference tree; if `T` are posterior trees
  it is a posterior clade probability under a different name.
* `sum(count)` over all splits is not `|T| * (number of splits per tree)` in general — a tree contributes as many counts
  as it has non-trivial internal edges, and identical splits across trees accumulate.
* `support = 1.0` means the split is present in every tree; `count = |T|` is the diagnostic for a hard polytomy vs
  missing data (a split present in 60 of 100 trees is usually read as weak support, but the same 60/100 arises from
  60 trees with the clade and 40 genuinely resolved alternatives — the statistic cannot distinguish these).
* `size` uses the canonical (smaller) side, so `size <= n/2` always. It is **not** the clade size of the biologically
  interesting group unless that group happens to be the smaller side; read `support`/`count` with the label, not `size`,
  to identify which clade is meant.
* No rooting information is used: rooting at a different tip does not change the split set, so the operator is
  root-invariant (as it should be for unrooted splits).
* Determinism: splits are emitted sorted by label (`:42`), so the row order is stable across runs.
* DoF / guards: no model, no likelihood, no correction for rogue taxa. A split seen once out of one tree has support
  `1.0` — support is meaningless with `|T| = 1`, and the operator does not warn.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| input dims not `["row","field"]` | engine contract rejection (`需要维度 row`) before `run()` |
| `field` axis has no `tree` label | `ValueError: column 'tree' not present on '<field>'` (`_tree_common.py:145-147`) |
| malformed / unbalanced Newick in any row | `ValueError: unbalanced Newick` (`_tree_common.py:50`) — the whole step fails, no partial consensus |
| trees with different tip sets | **SILENT**: counts accumulate per label; splits from different taxon sets are simply disjoint, and `total` includes all trees |
| duplicate identical trees | **SILENT**: counted once per copy, inflating `count` and `support` |
| numeric-only tree column | **SILENT-ish**: values become `"1.0"`, then Newick parsing fails |
| `output` omitted | `KeyError: 'output'` |
| single input tree | **SILENT**: every split reports `support = 1.0` |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `column 'tree' not present on 'field'` | the field axis label is not `tree` | rename the column label to `tree` |
| `unbalanced Newick` | truncated or malformed tree string | fix the producer; check for an empty string |
| `KeyError: 'output'` | `output` not set | set `output` explicitly |
| `需要维度 row` | input table dims are not row/field | rebuild the table with `row`/`field` dims |

## 7. Complexity and resources

With `R` trees of `n` tips each:

| phase | time | space |
| --- | --- | --- |
| parse each tree | `O(R n)` tokens | `O(R n)` if all held |
| walk + split encoding | `O(R n)` per tree set unions, `O(n log n)` sorting | `O(R n)` labels |
| emit | `O(S log S)` for `S` distinct splits | `O(S)` |

Dominant line: the `walk` recursion `tree_consensus.py:26-36`; each clade is materialised as a Python set, so cost is
`O(n)` per node in the worst case (balanced trees are cheaper). Practical limit: `S <= 2n - 3` distinct splits per tree,
so the output is small even for 1000 trees. `estimate_memory` is not specialised; memory mode `full`. Port cap 20 is not
a constraint here (one input port).

## 8. Environment, dependencies, resources

* Environment: `core`.
* Dependencies: pure Python (`re`, `collections`) plus `numpy` for the result form; no `Bio.Phylo` on this path —
  `parse_newick` is a local recursive-descent parser (`_tree_common.py:20-62`).
* `supports_cuda: false`; no network; `memory_modes = ["full"]`.

## 9. Recommended usage (verified recipes)

Replicate tree tables -> `tree_consensus`:

```json
{
  "nodes": [
    {"id": "trees", "kind": "operator", "operator": "<producer of a row/field table with a 'tree' text column>",
     "params": {}},
    {"id": "cons", "kind": "operator", "operator": "tree_consensus",
     "params": {"output": "split_support", "row_dim": "row", "field_dim": "field"}}
  ],
  "edges": [
    {"id": "trees-cons", "source": "trees", "target": "cons", "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Proving jobs (real engine trees, not synthetic): `exec-979e06241d024a5bb69b24fe1d2b1cf2` (step `cons-PF00001`),
`exec-92b61f5005e147a4803c028832b991aa` (`cons-PF00042`), `exec-5b3ca306e16544de89453e98d64a0601` (`cons-PF00240`) —
100 Newick trees each, 300 in total, all `ok`.

| do | don't |
| --- | --- |
| feed replicate trees sharing one tip set | mix families; different tip sets silently accumulate |
| set `output` explicitly | rely on a default (there is none) |
| read `count` alongside `support` | treat `support` as a posterior probability |
| name the column label `tree` | rely on `row_dim`/`field_dim` to rename it |

## 10. Pitfalls

1. **Symptom**: "Synthetic data only" in the sidecar makes you avoid real trees. **Root cause**: the sidecar statement is
   wrong; 300 real engine trees were processed successfully. **Fix**: `UPSTREAM:` documentation defect — trust the
   verified jobs, not the sentence at `tree_consensus.TreeConsensusStep.md:7`.
2. **Symptom**: `KeyError: 'output'`. **Root cause**: `output` has no schema default and is read with `[]`
   (`tree_consensus.py:45`). **Fix**: always set `output`.
3. **Symptom**: changing `row_dim`/`field_dim` has no effect. **Root cause**: both are dead parameters; the input dims are
   hardcoded `["row","field"]` in the contract. **Fix**: name the table dims `row`/`field`.
4. **Symptom**: `column 'tree' not present on 'field'`. **Root cause**: the tree column is not labelled `tree`.
   **Fix**: relabel the field.
5. **Symptom**: all supports are `1.0`. **Root cause**: a single input tree. **Fix**: supply replicates.

## 11. Pre-submit checklist

* [ ] Input table dims are `row` / `field` and the tree column label is `tree`.
* [ ] The tree column is text-backed (an encoder exists, or the values are strings).
* [ ] Every Newick string is balanced and non-empty.
* [ ] All trees share one tip set (or the mixture is intentional).
* [ ] `output` is set.

## 12. Evidence

| item | value |
| --- | --- |
| verified jobs | `exec-979e06241d024a5bb69b24fe1d2b1cf2`, `exec-92b61f5005e147a4803c028832b991aa`, `exec-5b3ca306e16544de89453e98d64a0601` — all `ok`, 300 real trees |
| verified chain | replicate `phylo_neighbor_joining` trees -> tree table -> `tree_consensus` |
| output shape | `[S, 3]`, `["entry","statistic"]`, columns `support`, `count`, `size` (`_tree_common.py:133-136`) |
| contradiction | `tree_consensus.TreeConsensusStep.md:7` says "Synthetic data only."; §12 jobs prove otherwise |
| source | `library/seed/src/task/step/steps/tree_consensus.py`; parser in `library/seed/src/task/step/steps/_tree_common.py` |
| coverage row | `docs/ops-sop/_generated/verified_usage.json` entry `tree_consensus` |

**Task artifact evidence (T04 workspace, `<workspace>/T04-protein-family-conservation/`):**

| artifact | md5 | size |
| --- | --- | --- |
| `results/boot/PF00001/t04_PF00001_bootstrap_support.csv` | `936182f4d74910000ae62e1b61ab3e32` | 65710 bytes |
| `figures/fig4_tree_robustness.png` | `7872de7f864b6435e37672a4f8433a57` | 67391 bytes |

The CSV header of that artifact is `entry,support,count,size` — exactly the four columns this operator emits (`support`,`count`,`size` plus the `entry` label axis, `_tree_common.py:133-136`), so it is a direct export of the operator output over 100 replicates of a 30-tip family.

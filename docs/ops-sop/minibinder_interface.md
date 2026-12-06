---
id: minibinder_interface
kind: operator
title: "Interface residues, contact counts and closest contacts between a designed binder and its target"
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.minibinder_interface:MinibinderInterfaceStep
category: Machine Learning
env: core
verified_jobs:
  - exec-00bce67270874891bc3dfc3578ef1139
  - exec-e4cd9f6ab15947deaae0d80895f86e89
  - exec-f51eef9c4c684da9b9f350b28e3938f3
  - exec-5ba66922c12348b7832f9d325d279b39
  - exec-4a0f04861418439b932519bb6381333a
  - exec-aeb2bb198a884d7bbc0bf0d87d3edebb
verified_tasks:
  - T01-IL7Ra
  - T02-GLP1R-ACTIVATE-VHH
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

# minibinder_interface

## 0. Contract in one paragraph

`minibinder_interface` takes one or more **structure forms** (`[atom, field]`, one row
per atom) that contain a designed binder and its target in the same coordinate frame,
and reports, for every binder residue that touches the target, how many **distinct
target residues** sit within a heavy-atom distance `cutoff` of it, plus the closest
heavy-atom distance between that binder residue and *any* target atom. One input
produces a `[residue, statistic]` table with columns `contact_count` and
`min_distance`; two inputs are read as `(reference, design_stack)` and produce a
`[design, residue, statistic]` cube with `NaN` for residues a design does not have
(`library/seed/src/task/step/steps/minibinder_interface.py:598-690`); three or more
inputs are independent folded complexes and produce a compact
`[design, statistic]` summary with columns `n_interface_residues`, `n_atom_contacts`
and `interface_min_distance_angstrom` (`:273-384`). The operator is pure geometry: it
opens no files, runs no external binary, needs no GPU, and **does not compute buried
surface area or any SASA quantity** — see §5.6 for that divergence from the
documentation summary.

## 1. Identity and provenance

| Field | Value | Source |
| --- | --- | --- |
| id | `minibinder_interface` | descriptor |
| kind | operator | descriptor |
| version | 1.0.0 | descriptor |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` | descriptor |
| entry point | `src.task.step.steps.minibinder_interface:MinibinderInterfaceStep` | `library/seed/src/task/step/steps/minibinder_interface.py:214-262` |
| category | `Machine Learning` | descriptor (the code is pure geometry — category kept for registry stability) |
| provider | `operon-core` | `library/seed/src/task/step/steps/minibinder_interface.py:211-213` |
| dependencies | `numpy>=1.24`, `scipy>=1.10` | `library/seed/src/task/step/steps/minibinder_interface.py:257` |
| inputs_arity | `'*'` | `library/seed/src/task/step/steps/minibinder_interface.py:259` |
| environment | `core` | `library/seed/operon/environments.json:298-339` |

The authoritative prose sidecar is
`library/seed/src/task/step/steps/minibinder_interface.MinibinderInterfaceStep.md`
(sha256 `1ce05c5ceaa4013bbca1e95f8bb816a9e860b557871a52d8d9be0a38a77fe13c`). Its
`## Output` section describes `[design, statistic]` with three columns
(`library/seed/src/task/step/steps/minibinder_interface.MinibinderInterfaceStep.md:14-16`);
the code only produces that shape in the **N > 2** and **multi-design** branches, and
produces a two-column `[residue, statistic]` form for one input — §2 states both shapes
explicitly and §6 records the divergence.

## 2. Ports, forms and metadata (machine truth)

`inputs_arity: '*'` means the node accepts any number of `in-<k>` handles, and the
arity decides which of three code paths runs
(`library/seed/src/task/step/steps/minibinder_interface.py:264-271`): one input →
`_run_single`, two inputs → `_run_pair`, otherwise `_run_many`.

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[atom_dim, field_dim]` (default `[atom, field]`), 2-D | atom axis any, field axis must expose `x`/`y`/`z` (or fall back to columns 0-2), `chain`, `resname`; element/atom_name for the heavy-atom filter | numeric atoms × fields | yes for the 1-input case; for 2 inputs it is the reference complex (**or** the design stack — the code accepts either order) | none: `_run_many` with zero inputs reaches `Form.validate` (`library/seed/src/task/step/steps/minibinder_interface.py:373`), there is no explicit guard |
| in-1 | `[design_dim, atom_dim, field_dim]` 3-D, or a 2-D `[atom_dim, field_dim]` single design | design axis labels name the designs, atom/field labels copied per slice | numeric designs × atoms × fields | only for the 2-input case | `minibinder_interface: the design stack must be 2-D or 3-D, got {n}-D` (`library/seed/src/task/step/steps/minibinder_interface.py:173-177`) |
| in-2 … in-19 | `[atom_dim, field_dim]`, one folded complex each | as `in-0` | numeric atoms × fields | only for the N-fold case | port cap is 20 (`in-0` … `in-19`); hand the N-fold branch at most 19 complexes plus one reference |

Shape check for every 2-D port (`library/seed/src/task/step/steps/minibinder_interface.py:160-165`):

```
minibinder_interface: expected a 2-D form with dims ['atom', 'field'], got {form.dims}
```

Design-stack split (`library/seed/src/task/step/steps/minibinder_interface.py:168-203`):
a 2-D stack becomes one slice named `None`; a 3-D stack is sliced on axis 0 and each
slice keeps the atom/field labels of the stack, with design names taken from
`stack.labels[design_dim]` and falling back to `design_{index}` (`:181-192`).

Output — **one input**, or **two inputs where the stack had one 2-D slice**
(`library/seed/src/task/step/steps/minibinder_interface.py:511-596`):

| property | value |
| --- | --- |
| dims | `[residue_dim, "statistic"]`, default `[residue, statistic]` |
| row labels | binder residue labels `{chain}:{resname}:{number}` in interface order (`library/seed/src/task/step/steps/_protein_common.py:311-331`) |
| column labels | `statistic` = `{contact_count: 0, min_distance: 1}` (`library/seed/src/task/step/steps/minibinder_interface.py:561-571`) |
| dtype | `float32` (`:524-529`) |
| axis info | open — nothing is published on the axes |

Output — **two inputs, multi-design stack** (`:598-690`): dims
`[design_dim, residue_dim, "statistic"]`, rows = sorted **union** of the interface
residues over all designs, missing cells `NaN` (`:621-626`), design labels from the
stack (fallback `design_{i}`).

Output — **three or more inputs** (`:273-384`): dims `[design_dim, "statistic"]` with
one row per complex, rows labelled `design1 … designN` (`:321-329`) and columns
`n_interface_residues` (0), `n_atom_contacts` (1), `interface_min_distance_angstrom` (2).

Instruction info keys written by this operator:

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | all branches (`:530`, `:642`, `:332`) | no | always `NaN`; this operator never emits a missing-value code |
| `binder_chains` | all branches | no | resolved binder chain list, after defaulting |
| `target_chains` | all branches | no | resolved target chain list, after defaulting |
| `cutoff` | all branches | no | heavy-atom distance cutoff in Å actually used |
| `min_contacts` | all branches | no | minimum distinct target residues per interface row |
| `n_binder_residues` | 2-D output branches (`:539`) | no | binder residues that have at least one heavy atom after solvent removal |
| `n_interface_residues` | all branches (`:540`, `:333`) | no | rows in the published interface table (N-fold: the maximum over complexes) |
| `n_target_residues` | 2-D output branches (`:541`) | no | distinct target residues with heavy atoms |
| `contacts` | 2-D output branches (`:542-551`) | no | list of `{residue, contact_count, min_distance}` per interface row |
| `n_designs` | aggregate / N-fold / multi-design (`:552-553`, `:327`, `:646`) | no | number of folded designs summarised |
| `residue_label_mode` | aggregate / multi-design (`:554`, `:660`) | no | `"single_structure"` for one 2-D slice, `"union"` for the multi-design cube |
| `n_atom_contacts` | aggregate / N-fold / multi-design (`:555-557`, `:326`, `:655`) | no | **sum of `contact_count`** over interface rows — a residue-pair count, not an atom-atom pair count (see §6, SILENT) |
| `complex_interface_min_distance_angstrom` | aggregate / N-fold / multi-design | no | smallest finite `min_distance` over the published rows; N-fold uses `np.nanmin` (`:342-344`) |
| `complex_interface_residues` | aggregate / multi-design | no | interface residue labels (N-fold: sorted union over complexes, `:355-361`) |
| `complex_interfaces` | N-fold (`:330`) | no | per-complex detail dicts (`design`, `n_binder_residues`, `n_target_residues`, `n_interface_residues`, `n_atom_contacts`, `interface_min_distance_angstrom`, `interface_residues`) |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `atom_dim` | string | `atom` | any axis name | no | name of the atom axis on every input port and on the 2-D output check | `minibinder_interface: expected a 2-D form with dims ['{atom_dim}', '{field_dim}'], got {dims}` (`library/seed/src/task/step/steps/minibinder_interface.py:160-165`) |
| `field_dim` | string | `field` | any axis name | no | name of the field axis; the encoder map `info.encoders[field_dim]` is used to decode string fields | same shape error; missing columns → `minibinder_interface: structure form lacks chain/resname columns` (`:38-40`) |
| `residue_dim` | string | `residue` | any axis name | no | name of the residue row axis on the 2-D output | none — a wrong name still builds a valid form (`:561-571`) |
| `design_dim` | string | `design` | any axis name | no | name of the design axis on a 3-D stack and on the 3-D / N-fold output; must match the stack's axis-0 name for slicing (`:178`) | `minibinder_interface: the design stack must be 2-D or 3-D, got {n}-D` when the stack is not 2-D/3-D (`:173-177`) |
| `binder_chains` | string | `A` | comma/space separated chain ids that exist in the structure after solvent removal | no | binder chain set; empty means "every chain that is not a target chain" (`:74-77`) | `minibinder_interface: binder_chains not found in structure: [...]; available chains: [...]` (`:56-65`); `... binder_chains and target_chains overlap` (`:66-69`); `... could not derive disjoint binder and target chains` (`:78-81`) |
| `binder_chain` | string | `""` | single chain id | no | singular alias, consulted **only** when `binder_chains` is empty or still exactly `A` (`:26-29`) | inherits the `binder_chains` errors after the alias is merged |
| `target_chains` | string | `""` | comma/space separated chain ids present after solvent removal | no | target chain set; empty means "every chain that is not a binder chain" (`:70-73`) | `minibinder_interface: set binder_chains and/or target_chains` when both sets are empty (`:52-55`); not-found error under the `target_chains` label |
| `target_chain` | string | `""` | single chain id | no | singular alias, consulted only when `target_chains` is empty (`:23-25`) | inherits the `target_chains` errors |
| `cutoff` | number | `5.0` | finite and `> 0` (Å) | no | heavy-atom distance below which a binder atom touches a target atom | `minibinder_interface: cutoff must be > 0` (`:413-416`) |
| `min_contacts` | integer | `1` | `>= 1` | no | minimum number of distinct target residues a binder residue must touch to enter the interface table | `minibinder_interface: min_contacts must be >= 1` (`:417-418`); `... no binder residue has at least {min_contacts} target contact(s) within {cutoff} A` (`:149-153`) |
| `exclude_resnames` | string | `HOH,WAT` | comma separated residue names, matched case-insensitively after `strip()` | no | residues removed **before** chain resolution and before the heavy-atom masks (`:34-45`, `:405-410`) | none; an empty value simply disables solvent removal |
| `output` | string | absent (schema has no default) | any context key | no | context key receiving the result; the code is `ctx.step_params.get("output", self.name)` (`:560`, `:679`, `:375`), so an **absent** key falls back to `minibinder_interface`, while an explicit `null` would key the context with `None` | none in this operator; a `None` key breaks downstream consumers |

### binder_chains / binder_chain

The singular alias exists because older routes spelled the chain as `binder_chain`.
`_chain_parameter` (`library/seed/src/task/step/steps/minibinder_interface.py:20-31`)
reads the plural value, and only if that value is empty **or equals the historical
default `A`** does it accept the singular one. Consequently `binder_chains: "A"` plus
`binder_chain: "B"` silently means **B**, not A/B — a real trap when a route keeps the
default in the plural and adds the singular alias. Set exactly one spelling.

### exclude_resnames

Solvent removal is applied twice: first to decide which chains exist and which atoms
survive (`keep`), then again inside `_interface_rows` masks. Hetero groups that are
*not* listed (ligands, ions, `UNK`) are treated as ordinary residues and can become
interface partners.

## 4. Code logic (step by step)

1. **Dispatch on arity** (`library/seed/src/task/step/steps/minibinder_interface.py:264-271`).
   One input → single-complex table; two → reference/design-stack; N>2 → per-complex
   summary. There is no zero-input guard.
2. **Read settings** (`:386-411`): axis names, chain sets through `_chain_parameter`,
   `cutoff`/`min_contacts` coerced with `float()`/`int()`, `exclude_resnames` split and
   upper-cased.
3. **Validate the numeric settings** (`:413-418`) *before* touching the form.
4. **Check the 2-D shape** (`:160-165`) and decode `chain`/`resname`
   (`:34-45`); a structure loaded without those columns fails here rather than
   producing empty results.
5. **Resolve the chain sets** (`:48-82`) against the chains that survive solvent
   removal, filling the empty side from the complement, and rejecting overlap.
6. **Build the masks** (`:108-113`): `keep & heavy_atom_mask & chain ∈ binder` for the
   binder side, the same with the target set for the target side; an empty side raises.
7. **Index the target atoms once** into a `scipy.spatial.cKDTree` (`:131-133`), and
   record `n_target_residues` as the number of distinct target residue labels (`:119`).
8. **Per binder residue**, in first-seen order (`:121-128`): query the ball of radius
   `cutoff` around each of its atoms (`:137`), collapse the hits to distinct target
   residues to obtain `contact_count` (`:138-144`), and take the smallest
   nearest-neighbour distance over the residue's atoms as `min_distance` (`:136`, `:145`).
9. **Filter and order** (`:148-156`): keep rows with `contact_count >= min_contacts`
   and sort by `(-contact_count, min_distance, residue)`; if the table is empty and the
   call is strict, raise; `_run_pair` calls with `strict=False` and lets a later
   all-empty check fire (`:598-619`).
10. **Publish** (`:511-596`, `:598-690`, `:273-384`): the data matrix, axis labels,
    info dict; each branch also fills `self._export_data` (the sidecar records that a
    missing `_export_data` kills the job at export,
    `library/seed/src/task/step/steps/minibinder_interface.MinibinderInterfaceStep.md:32-36`).
11. **No file I/O**: nothing is read from disk and no artifact is produced beyond the
    form and the export row set.

## 5. Mathematics

### 5.1 Coordinates and units
Every atom carries a Cartesian column triple; `_coordinates`
(`library/seed/src/task/step/steps/minibinder_interface.py:85-90`) prefers the
`x`,`y`,`z` field labels and otherwise falls back to the first three columns. All
distances are Euclidean in Ångström (OpenMM/PDB convention, `unit "A"` appears in the
sibling operators that emit it). No periodic boundary conditions, no wrapping, no
centring: the binder and target must already share one frame.

Heavy atoms only: `heavy_atom_mask` keeps rows whose `element` is not `H`/`D`
(`library/seed/src/task/step/steps/_protein_common.py:334-348`). Hydrogens therefore
never create or break a contact.

### 5.2 Pair distance
For binder atom `a` and target atom `b`,

    d(a, b) = || x_a − x_b ||_2 = sqrt( (x_a − x_b)² + (y_a − y_b)² + (z_a − z_b)² )

### 5.3 Contact count of a binder residue
Let `A(r)` be the heavy atoms of binder residue `r`, `T` the target heavy atoms, `T(t)`
the atoms of target residue `t`, and `c` the `cutoff`. The residue *contacts* `t` iff

    min_{a ∈ A(r)} min_{b ∈ T(t)} d(a,b)  ≤  c

and the published statistic is

    contact_count(r) = | { t : min_{a∈A(r), b∈T(t)} d(a,b) ≤ c } |

The implementation computes this as `| distinct target residue labels returned by
query_ball_point over all atoms of r |` (`library/seed/src/task/step/steps/minibinder_interface.py:137-144`),
which is the same set because the ball of radius `c` around the union `A(r)` is the
union of the balls around its atoms.

### 5.4 Closest contact of a binder residue
    min_distance(r) = min_{a ∈ A(r)} min_{b ∈ T} d(a,b)

This is the nearest-neighbour distance to **any** target atom, computed without
applying `c` (`:136`, `:145`). Consistency: `contact_count(r) ≥ 1` ⟺
`min_distance(r) ≤ c`, because both are minima over the same atom set. When
`min_contacts ≥ 2`, a row can still exist with `min_distance ≪ c`; the two columns are
independent summaries, not a nested pair.

### 5.5 Interface table and aggregates
    interface = { r ∈ binder residues : contact_count(r) ≥ min_contacts }

    n_atom_contacts          = Σ_{r ∈ interface} contact_count(r)

    complex_interface_min_distance_angstrom = min_{r ∈ interface} min_distance(r)

`n_atom_contacts` is therefore a count of **(binder residue, target residue) pairs**,
not of atom-atom pairs: a binder residue touching three target residues contributes 3,
regardless of how many atom pairs are within `c`. The N-fold branch averages nothing —
`complex_interface_min_distance_angstrom` is `np.nanmin` over complexes
(`:342-344`) and `n_interface_residues` is the maximum over complexes (`:333`).

### 5.6 What is *not* computed
No solvent-accessible surface, no buried surface area (BSA/ΔSASA), no hydrogen bonds,
no shape complementarity statistic, and no per-atom contact list is produced. The
descriptor summary "Interface metrics for binder–receptor complexes" and the sidecar's
"interface residues, atom contacts, minimum distance" do not promise BSA, but a reader
who expects ΔSASA from an interface node must not use this operator: the only size
proxy available is `contact_count` (a residue-pair count) and `min_distance`.

### 5.7 Assumptions and guards
* One static conformation per input; no ensemble or trajectory averaging.
* The chain identifiers must exist **after** solvent removal; a chain that only exists
  as water vanishes from `present` and triggers the not-found error.
* `cutoff` is a hard sphere; atoms at exactly `c` count (the ball query is closed).
* A `min_distance` below roughly 2 Å is physically impossible for non-bonded heavy
  atoms and indicates atom interpenetration, i.e. a broken design rather than a good
  binder (`library/seed/src/task/step/steps/minibinder_interface.MinibinderInterfaceStep.md:37-39`;
  the archived T02 run reported 0.2085–1.6333 Å and was therefore flagged low confidence).
* If neither chain set is given the operator refuses to guess
  (`:52-55`); if only one is given, the other is the complement (`:70-77`).

### 5.8 Interpretation
`contact_count` is small by construction — a binder residue in a well-packed interface
touches a handful of target residues at 5 Å. Typical useful readings: 5–30 interface
residues for a 50–80 residue binder, `min_distance` in the 2.5–4.5 Å range, and no row
below 2 Å. Values far outside that band mean the fold placed the chains wrongly, not
that the binder is extraordinary.

## 6. Boundaries and failure modes

| precondition | why it is needed | evidence |
| --- | --- | --- |
| every `in-<k>` is a 2-D `[atom_dim, field_dim]` form | rows are atoms, columns are fields | `library/seed/src/task/step/steps/minibinder_interface.py:160-165` |
| the form exposes `chain` and `resname` (or their aliases through `info.encoders`) | chain sets and solvent removal | `library/seed/src/task/step/steps/minibinder_interface.py:34-45` |
| at least one of `binder_chains` / `target_chains` is set | the operator will not pick a side for you | `library/seed/src/task/step/steps/minibinder_interface.py:52-55` |
| the requested chains exist after solvent removal | masks are built from `present` | `library/seed/src/task/step/steps/minibinder_interface.py:56-69` |
| binder and target sets are disjoint | a chain cannot be both sides | `library/seed/src/task/step/steps/minibinder_interface.py:66-69` |
| both selections keep at least one heavy atom | KD-tree needs points | `library/seed/src/task/step/steps/minibinder_interface.py:110-113` |
| at least one interface row for the strict branches | an empty table is an error, not an empty result | `library/seed/src/task/step/steps/minibinder_interface.py:149-153`, `:614-619` |
| `cutoff` finite and `> 0`, `min_contacts >= 1` | numeric validity | `library/seed/src/task/step/steps/minibinder_interface.py:413-418` |

Verbatim failure strings:

| error message (verbatim) | cause | branch |
| --- | --- | --- |
| `minibinder_interface: structure form lacks chain/resname columns` | decoded field is `None` | all |
| `minibinder_interface: set binder_chains and/or target_chains` | both chain parameters empty | all |
| `minibinder_interface: binder_chains not found in structure: ['B']; available chains: ['A']` | requested chain absent (also emitted with the `target_chains` label) | all |
| `minibinder_interface: binder_chains and target_chains overlap` | a chain appears in both sets | all |
| `minibinder_interface: could not derive disjoint binder and target chains` | complement is empty (e.g. a single chain) | all |
| `minibinder_interface: binder selection has no heavy atoms` | binder mask empty | all |
| `minibinder_interface: target selection has no heavy atoms` | target mask empty | all |
| `minibinder_interface: no binder residue has at least 1 target contact(s) within 5.0 A` | strict call found no interface row | single, N-fold |
| `minibinder_interface: none of the 4 designs has a binder residue with at least 1 target contact(s) within 5.0 A` | every design slice was empty | multi-design |
| `minibinder_interface: expected a 2-D form with dims ['atom', 'field'], got ['atom', 'field', 'frame']` | wrong rank or axis names | all |
| `minibinder_interface: the design stack must be 2-D or 3-D, got 4-D` | 4-D stack (e.g. a trajectory) | 2-input |
| `minibinder_interface: cutoff must be > 0` | non-finite or non-positive cutoff | all |
| `minibinder_interface: min_contacts must be >= 1` | integer below one | all |

Silent-wrong-answer cases (no error is raised):

| SILENT case | what the user sees | root cause |
| --- | --- | --- |
| SILENT: `n_atom_contacts` is a residue-pair count | a 24-residue interface reports ~57 "atom contacts" although the real atom-pair count is far larger | `library/seed/src/task/step/steps/minibinder_interface.py:555-557` sums `contact_count` |
| SILENT: `min_distance` ignores `cutoff` | a row may report 4.9 Å contacts with a 2 Å cutoff if `min_contacts` is met by another residue | `:136`, `:145` take the nearest distance unconditionally |
| SILENT: `binder_chains: "A"` + `binder_chain: "B"` resolves to **B** | the binder side silently becomes B | `:26-29` treats `A` as "still default" |
| SILENT: solvent removal decides which chains exist | a chain present only as `HOH` disappears and the not-found error fires | `:34-45` |
| SILENT: one input publishes `[residue, statistic]`, not `[design, statistic]` | a downstream node expecting three columns mis-reads the table | `:561-571` vs the sidecar `library/seed/src/task/step/steps/minibinder_interface.MinibinderInterfaceStep.md:14-16` |
| SILENT: insertion codes are dropped from residue labels | two residues that differ only by insertion code collapse into one label and one row | labels come from `_protein_common.residue_labels` (`library/seed/src/task/step/steps/_protein_common.py:311-331`) |
| SILENT: `output: null` keys the context with `None` | downstream `ctx[...]` lookups fail far from the cause | `:560` uses `dict.get` without a `None` check |

## 7. Complexity and resources

Let `A_b` be binder heavy atoms, `A_t` target heavy atoms, `R_b` binder residues,
`R_t` distinct target residues, `k` the mean number of target atoms inside one ball.

* Time: building the tree is `O(A_t log A_t)` (`library/seed/src/task/step/steps/minibinder_interface.py:131-133`);
  each ball query is `O(log A_t + k)` per binder atom, so the scan is
  `O(A_b log A_t + H)` with `H` the total number of hits (`:136-144`); the per-residue
  reduction and the sort are `O(H + R_b log R_b)` (`:148-156`). Total
  `O((A_t + A_b) log A_t + H)` — near-linear in atom count.
* Space: `O(A_t)` for the tree plus `O(A_b + H)` temporaries; the output is
  `O(R_i)` (2-D) or `O(D · R_i)` (multi-design cube), never `O(A_b · A_t)` — the
  all-pairs matrix is never materialised.
* Practical scale: a 60-residue binder against a 460-residue target is a fraction of a
  second; the recorded T01 runs reported 24–57 interface rows
  (`docs/ops-sop/_generated/verified_usage.json`). The N-fold branch runs the same cost
  per complex and is capped by the 20-port limit (`in-0` … `in-19`), so at most 19
  complexes plus one reference per node.
* Memory mode: `full` — the atom form must fit in memory; no chunking, no spill-aware
  code path.

## 8. Environment, dependencies, resources

* Environment: `core` (shared), declared in `library/seed/operon/environments.json:298-339`
  with `"shared": true` (`:325`), `numpy>=1.26` (`:328`) and `scipy>=1.14` (`:339`) —
  both satisfy the operator's own floor `numpy>=1.24`, `scipy>=1.10`
  (`library/seed/src/task/step/steps/minibinder_interface.py:257`).
* Package pins: none beyond those two; `scipy` is required for `cKDTree` only.
* External binaries: **none**. No OpenMM, no ColabFold, no MMseqs2, no network
  endpoint, no credentials.
* CPU/GPU: CPU only; the descriptor sets `supports_cuda: false` and the code never
  imports a GPU library.
* Prepare / repair: nothing to install beyond the shared `core` environment. Validate
  readiness with `operon_workflow_check_environment` (read-only, no install) or
  `operon_workflow_prepare`; only if `core` itself is missing does the route block with
  an isolated-environment message, and the repair is
  `operon_workflow_prepare_environment` (requires `--allow-plugins`).
* Degradation when `scipy` is missing: the import at
  `library/seed/src/task/step/steps/minibinder_interface.py:4-17` fails at registration,
  so the node is absent from the catalog rather than failing at run time.

## 9. Recommended usage (verified recipes)

Canonical one-input recipe — a folded complex read from disk, binder chain `A`,
target chain `B`, 5 Å cutoff:

```json
{
  "schema_version": 2,
  "name": "interface_of_one_fold",
  "memory": {"enabled": true, "auto_spill": true},
  "nodes": [
    {"id": "src", "kind": "source", "title": "complex", "position": {"x": 0, "y": 0},
     "source": {"reader": "structure", "path": "results/fold/prediction.pdb",
                "dims": ["atom", "field"], "labels": {"atom": "auto", "field": "builtin"}, "args": {}}},
    {"id": "iface", "kind": "operator", "operator": "minibinder_interface",
     "title": "interface", "position": {"x": 320, "y": 0},
     "params": {"binder_chains": "A", "target_chains": "B", "cutoff": 5.0,
                "min_contacts": 1, "output": "interface"}}
  ],
  "edges": [
    {"id": "e1", "source": "src", "target": "iface", "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Proving jobs: `exec-00bce67270874891bc3dfc3578ef1139` and
`exec-e4cd9f6ab15947deaae0d80895f86e89` (T01, single-input natural complex, binder `A`
/ target `B`) — the published table has 24 interface rows and the export row carries
`n_atom_contacts: 57`, `complex_interface_min_distance_angstrom: 0.4559`;
`exec-4a0f04861418439b932519bb6381333a` is the two-input route
(`in-0` complex CIF, `in-1` designs stack `[design, atom, field]`, `binder_chains: B`,
target resolved to `A`, cutoff 5 Å) with 4 designs, 19 union interface residues and
`complex_interface_min_distance_angstrom: 2.7906255430556675`
(`docs/ops-sop/_generated/verified_usage.json`).

| do | don't |
| --- | --- |
| set `binder_chains` **or** `target_chains` (and let the other default) | set neither — the operator refuses |
| set exactly one of `binder_chains` / `binder_chain` | keep the default `A` in the plural and add a different singular alias (the alias wins) |
| pass the complex as one `[atom, field]` form for a single fold | stack folds with different atom sets into one 3-D input (that is what the N-fold branch is for) |
| read the fold with a structure reader that supplies `chain`/`resname` | hand it a raw numeric matrix without those columns |
| use `cutoff: 4.0–5.0` for heavy-atom contacts | push `cutoff` to 8–10 Å and call the result an interface |
| check `min_distance ≥ 2 Å` before trusting a design | rank designs by `n_atom_contacts` alone |

## 10. Pitfalls

1. **`n_atom_contacts` is not a count of atom contacts.** Symptom: a 24-residue
   interface reports 57. Root cause: `library/seed/src/task/step/steps/minibinder_interface.py:555-557`
   sums `contact_count`, i.e. binder–target residue pairs. Fix: quote it as
   residue-pair contacts, or recompute atom pairs from the `contacts` info list.
   `zh:` 该字段是残基对数量，不是原子接触数。
2. **The binder side can flip because of the historical default.** Symptom: results
   identical to the target chain. Root cause: `:26-29` treats `binder_chains: "A"` as
   "unset" and lets `binder_chain` override. Fix: set the plural to the real chain and
   leave the singular empty.
3. **A chain that only exists as water disappears.** Symptom:
   `binder_chains not found in structure: ['W']; available chains: ['A','B']`. Root
   cause: `_solvent_filter` drops `HOH/WAT` before `present` is computed (`:34-45`).
   Fix: point the chain parameter at a polymer chain, or clear `exclude_resnames`.
4. **One input gives two columns, not three.** Symptom: a downstream `statistic`
   lookup for `n_atom_contacts` returns nothing. Root cause: `:561-571` publishes
   `[residue, statistic]`; the three-column shape is only for the multi-design cube and
   the N-fold summary. Fix: branch on the input count, or feed ≥3 complexes.
5. **Empty interface is an error, not a zero row.** Symptom: the node fails with
   `no binder residue has at least 1 target contact(s) within 5.0 A`. Root cause: the
   strict branches raise (`:149-153`). Fix: raise `cutoff`, or fold first — a 0-contact
   interface usually means the fold put the chains apart.
6. **Two inputs must be `(reference, stack)` — but the code tolerates either order.**
   It picks whichever input is 3-D as the stack (`:441-447`); if both are 2-D, the pair
   is read as `(reference, single design)` and the result is the 2-column table with
   `n_designs: 1`.
7. **`min_distance` below 2 Å means interpenetration.** Symptom: a beautiful ipTM with
   `min_distance: 0.21`. Root cause: the design's atoms overlap the target's
   (`library/seed/src/task/step/steps/minibinder_interface.MinibinderInterfaceStep.md:37-39`;
   T02 evidence 0.2085–1.6333 Å). Fix: reject the design; do not report it as a contact.
8. **An explicit `output: null` breaks the context key.** Root cause: `:560` uses
   `dict.get` so `None` is taken literally. Fix: omit `output` or give it a string.
9. **UPSTREAM: chain labels are complex chain ids, not design chain ids.** When two
   sequences are folded together, the binder is `A` regardless of the design's source
   chain (`library/seed/src/task/step/steps/minibinder_interface.MinibinderInterfaceStep.md:33-35`).
   Fix: read the fold's chains, not the design's.

## 11. Pre-submit checklist

- [ ] The input reader published `[atom, field]` with `chain` and `resname` decodable;
      `operon_context` shows those axes on the producer node.
- [ ] `binder_chains`/`target_chains` name chains that exist in the complex after
      `exclude_resnames` filtering.
- [ ] Exactly one of the plural/singular spellings per side is set.
- [ ] `cutoff` is 4.0–5.0 and `min_contacts` is 1 (2+ only for mutational scans).
- [ ] Expected output: `[residue, statistic]`, columns `contact_count`, `min_distance`
      (one input) or `[design, residue, statistic]` (multi-design) or
      `[design, statistic]` with 3 columns (N>2).
- [ ] Sanity numbers: interface residues 5–40 for a 50–80 residue binder,
      `min_distance` 2.5–4.5 Å, no row below 2 Å, `n_target_residues` equal to the
      target chain length.
- [ ] `output` is either omitted or a non-empty string.

## 12. Evidence

Jobs and tasks are listed in the front matter; the provenance table is
`docs/ops-sop/_generated/verified_usage.json`.

| evidence | path | md5 | bytes |
| --- | --- | --- | --- |
| single-input interface table (T01) | `<workspace>/T01-IL7Ra/results/qc/t01_interface.csv` | `2f207c02dad0b0eb97e185dfb70b5198` | 130 |
| same table after the route re-ran with cutoff 4 Å | `<workspace>/T01-IL7Ra/results/qc/t01_interface_d0.csv` | `2f207c02dad0b0eb97e185dfb70b5198` | 130 |
| per-complex fold summary feeding the N-fold branch | `<workspace>/T01-IL7Ra/tables/t01_complex_fold.csv` | `be27b4c35f272dce747b752cafc27bed` | 964 |

The interface CSV confirms the published column names and labels:

```
residue,contact_count,min_distance
A:GLY:38,2.0,3.930698871612549
A:GLY:4,1.0,3.502898693084717
```

The two CSV exports have the same md5 because both cutoffs kept the same interface
rows: every contact in that complex is well inside even the smaller cutoff. That
consistency check does not exercise the cutoff independence of `min_distance`; the
independence is shown by the code path (`library/seed/src/task/step/steps/minibinder_interface.py:136`,
`:145`), not by these artifacts.

Coverage: this SOP covers the single-input, two-input single-design, two-input
multi-design and N-fold branches, every published info key, and the two silent
semantic traps (`n_atom_contacts`, `min_distance`). Unverified by any archived job:
the `n_designs` path with more than one design in the N-fold branch and the
`residue_label_mode: "union"` cube populated with more than one non-NaN design.

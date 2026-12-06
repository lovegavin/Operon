---
id: structure_rmsd
kind: operator
title: Per-residue RMSD after a Kabsch superposition of two structures
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.structure_rmsd:StructureRmsdStep
category: Machine Learning
env: core
verified_verdict: full
sop_version: 1
verified_jobs: [exec-c4cb71cbd22f469f93a0a2946bfa81e5, exec-e50a01a7c3df42b6906c858fd9b21879]
verified_tasks: [T03-AlphaFold2-pLDDT-confidence]
updated: 2026-11-29
---

# structure_rmsd — per-residue RMSD after superposition

## 0. Contract in one paragraph

`structure_rmsd` takes exactly two structure forms — the mobile (model) structure on
`in-0` and the reference on `in-1` — matches their atoms by
`(chain, residue_number, atom_name, insertion_code)`, superposes the matched set (or the
subset named by `fit_residues`) with the Kabsch algorithm, and reports the **per-residue**
RMSD of every matched residue, sorted from worst to best. Atoms are restricted to heavy
atoms and, optionally, to the atom names in `atom_names` (default: all heavy atoms, so a
C-alpha-only comparison needs `atom_names: "CA"`). The output is a 2-D
`[residue, statistic]` form with the columns `rmsd` and `n_atoms`; the global fitted RMSD,
the fit size and the rigid transform are in the form info.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `structure_rmsd` |
| kind | operator (Step, SDK protocol v3) |
| entry point | `src.task.step.steps.structure_rmsd:StructureRmsdStep` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| category | `Machine Learning` (descriptor value; the operator is a pure structural metric — recorded as a taxonomy oddity in §10) |
| environment | `core` |
| canonical source | `src/task/step/steps/structure_rmsd.py` (341 lines) |
| descriptor | `docs/ops-sop/_generated/descriptors/structure_rmsd.json` |
| inputs arity | `2`, fixed — both inputs are required |

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[atom_dim, field_dim]` | open: reader-supplied | 2-D numeric form, columns resolved by alias (`x`/`Cartn_x`, `chain`/`label_asym_id`/`auth_asym_id`, `residue_number`, `atom_name`, `insertion_code`, `resname`, `element`/`type_symbol`) | yes | the step unpacks two forms; a missing input blocks preparation, and the source guards the column set (`src/task/step/steps/structure_rmsd.py:180-182`) |
| `in-1` | `[atom_dim, field_dim]` | open: reader-supplied | same as `in-0` | yes | same |
| `out` | `[residue_dim, "statistic"]` | axis 0: `{chain}:{resname}:{number}{insertion}` per residue; axis 1: `rmsd`, `n_atoms` | 2-D numeric, one row per matched residue | produced | — |

Axis-1 labels are declared at `src/task/step/steps/structure_rmsd.py:305-325` via the
`statistic` label map `{"rmsd": 0, "n_atoms": 1}`. Axis 0 labels are built at
`:216-218`, so an insertion code appears as a trailing character and a blank insertion
code leaves the label as `A:ALA:42`.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `rmsd` | `src/task/step/steps/structure_rmsd.py:305-325` | no | fitted RMSD over the fit atoms only, in Å |
| `fit_atoms` | same | no | number of atoms used for the superposition |
| `matched_atoms` | same | no | number of matched atoms before the `fit_residues` restriction |
| `residues` | same | no | number of output rows |
| `rotation` | same | no | 3×3 rotation matrix as nested lists |
| `translation` | same | no | length-3 translation, in Å |
| `mobile_chains` | same | no | sorted chain ids found on the mobile side |
| `reference_chains` | same | no | sorted chain ids found on the reference side |
| `atom_names` | same | no | the atom filter, or `"all"` |
| `min_rmsd` | same | no | the filter threshold that was applied |
| `unit` | same | no | `"A"` |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `atom_dim` | string | `"atom"` | axis name | no | atom axis of both inputs | wrong rank → `structure_rmsd: expected a [{atom_dim}, {field_dim}] PDB form for the {label} structure, got {dims}` (`:176-179`) |
| `field_dim` | string | `"field"` | axis name | no | every column lookup and the label lookup use this axis | missing column → `structure_rmsd: the {label} form has no '{column}' column` (`:182`) |
| `residue_dim` | string | `"residue"` | axis name | no | name of axis 0 of the output | — |
| `atom_names` | string | `""` | comma-separated atom names, e.g. `"CA"` or `"CA,N,C,O"`; empty = all heavy atoms | no | upper-cased and applied to **both** inputs as a membership filter | nothing left → `structure_rmsd: no atoms are left after the heavy-atom/atom-name filter` (`:200`) |
| `fit_residues` | string | `""` | `A:1-20,B:5` style entries separated by `,` or `;`; empty = all matched atoms | no | restricts the superposition to those residue spans; the reported per-residue RMSD still covers every matched residue | malformed entry → the `fit_residues entry ... is not of the form A:12-20 or A:12` family (`:48-75`); too few atoms → `structure_rmsd: fit_residues must cover at least three matched atoms, found {n}` (`:250-253`) |
| `min_rmsd` | number | `0.0` | ≥ 0 | no | drops output rows whose residue RMSD is below the threshold (`>= min_rmsd - 1e-12` is kept) | `structure_rmsd: min_rmsd must be zero or positive` (`:171`) |
| `output` | string | `"rmsd"` | any context key | no | context key receiving the result form | — |

### atom_names

The default is **empty**, which means *all heavy atoms*, not C-alpha. A C-alpha-only
superposition — the usual choice when comparing a predicted model with a crystal
structure — requires `atom_names: "CA"` explicitly. The filter is applied to both sides
after the heavy-atom mask (`src/task/step/steps/structure_rmsd.py:194-197`), so the
matched set is the intersection of the two selected atom sets.

### fit_residues

`fit_residues` exists so that a flexible loop or a His-tag does not drag the
superposition. The spans are parsed by chain (`parse_fit_residues`,
`src/task/step/steps/structure_rmsd.py:39-77`); an entry may be a range `A:12-20` or a
single number `A:12`. The residue must already be in the matched set — a span that names
an unmatched residue contributes nothing and can therefore trip the three-atom guard.
When the parameter is empty every matched atom is used (`:236-244`).

### min_rmsd

This is a *row filter*, not a fit parameter: the superposition already happened, and
rows below the threshold are removed from the output (`:283-287`). Its use is to keep
only the residues that actually moved; it never changes the reported global `rmsd`.

## 4. Code logic (step by step)

1. **Parameter read** (`src/task/step/steps/structure_rmsd.py:157-167`): dims, the
   atom-name filter (upper-cased set, `:162-166`) and `min_rmsd`.
2. **`min_rmsd` guard** (`:170-171`): negative values are rejected.
3. **Form guards** (`:174-187`): each input must be 2-D with the declared dims, must
   carry `x`, `y`, `z`, `chain`, `residue_number`, `atom_name`, and must be non-empty.
4. **Masks** (`:188-200`): heavy atoms on both sides, then the `atom_names` filter; an
   all-false mask is a hard failure.
5. **Matching** (`:202-218`): the reference atoms are indexed by
   `(chain, residue_number, atom_name, insertion_code)`; the mobile atoms are walked in
   order and each hit appends coordinates and a residue label.
6. **Match-size guard** (`:220-224`): fewer than three matched atoms cannot define a
   rigid transform.
7. **Fit set** (`:236-253`): `fit_residues` spans are parsed and applied through
   `_resident` (`:80-81`); fewer than three fit atoms is a hard failure.
8. **Superposition** (`:257-259`): `kabsch` on the fit atoms returns rotation,
   translation and the fitted RMSD.
9. **Per-atom and per-residue distance** (`:261-281`): every matched atom is transformed,
   its displacement norm is recorded, and each residue's value is the quadratic mean of
   its atoms' norms.
10. **Filter, sort, publish** (`:283-325`): rows below `min_rmsd` are dropped, the rest
    are sorted by descending RMSD then label, and the form plus info table are built.
    `export_data` (`:327-334`) and the printed line (`:336-339`) summarise the run.

**Missing-value policy.** There is no NaN path: an unmatched residue simply does not
appear, so the output is *shorter*, never padded. That makes `info.residues` the only
cheap check that the match was complete.

**Note on the column names.** The per-residue result carries the two statistic columns
`rmsd` and `n_atoms` (`src/task/step/steps/structure_rmsd.py:305-325`); there is no
`distance`, `occupancy` or `B-factor` column in this operator, and any CSV rendering of
the form uses the header implied by the labels, i.e. `residue,rmsd,n_atoms`.

## 5. Mathematics

### Kabsch superposition

For matched coordinate arrays `X` (mobile, `K×3`) and `Y` (reference, `K×3`) restricted
to the fit set, with centroids `x̄`, `ȳ`:

```
Xc = X - x̄ ,  Yc = Y - ȳ
C  = Xcᵀ · Yc                       # 3×3 covariance
C  = U Σ Vᵀ                         # singular value decomposition
d  = sign( det(Vᵀ Uᵀ) )             # +1 for a proper rotation
R  = V · diag(1, 1, d) · Uᵀ
t  = ȳ - R · x̄
```

(`src/task/step/steps/structure_rmsd.py:23-36`). The determinant correction is what makes
the result a rotation rather than a reflection: without it, a nearly planar point set can
be mirrored, which produces a physically meaningless but numerically smaller residual.

### Fitted RMSD

```
RMSD_fit = sqrt( (1/K) · Σ_{k=1..K} ‖ R·x_k + t − y_k ‖² )
```

with `K = info.fit_atoms`. This single number is reported in `info.rmsd` and in the
printed line.

### Per-residue RMSD

For a residue with matched atoms `S` (after the same transform):

```
rmsd_residue = sqrt( (1/|S|) · Σ_{k∈S} ‖ R·x_k + t − y_k ‖² )
```

The implementation stores per-atom displacement **norms**, then applies
`np.sqrt(np.mean(np.square(values)))` (`src/task/step/steps/structure_rmsd.py:271-281`).
Because the values are already norms, the square-mean-square-root is *not* the same as
the RMS of the vector components — it is the root-mean-square of the per-atom distances,
which equals the standard per-residue RMSD and stays non-negative. `n_atoms` is `|S|`.

### Assumptions, units and interpretation

* Units are Ångström; the transform in `info.rotation`/`info.translation` maps mobile
  coordinates into the reference frame, so `R·x + t` is directly comparable to `Y`.
* Matching is identity-based (`chain`, number, atom name, insertion code), so a
  renumbered model matches nothing and fails the three-atom guard; there is no
  sequence-based alignment.
* Only heavy atoms enter by default; hydrogens are dropped by `heavy_atom_mask` even if
  present.
* Interpretation: `rmsd` ≤ 1–2 Å over the fitted core is a close model; per-residue rows
  above ~3 Å localise the disagreement. Because the fit is global, the reported values
  are *post-fit* residuals — they are not a superposition-free distance, and a good
  global fit can still hide a wrong loop.
* Known bias: a flexible terminus with high per-residue RMSD contributes to the global
  value only through the fit set; using `fit_residues` to exclude it changes both the
  transform and every downstream residual.

## 6. Boundaries and failure modes

| precondition | why it is required | enforced at |
| --- | --- | --- |
| exactly two inputs | mobile and reference | `src/task/step/steps/structure_rmsd.py:157` |
| both forms 2-D with the declared dims | the column model needs the field axis | `:174-179` |
| required columns present | matching and coordinates | `:180-182` |
| both forms non-empty | nothing to match | `:184-187` |
| heavy atoms survive | filter semantics | `:194-197` |
| ≥ 3 matched atoms | a rigid transform needs three non-collinear points | `:220-224` |
| ≥ 3 fit atoms after `fit_residues` | same | `:250-253` |
| `min_rmsd` ≥ 0 | it is a distance threshold | `:170-171` |

| verbatim error | condition |
| --- | --- |
| `structure_rmsd: min_rmsd must be zero or positive` | negative `min_rmsd` (`:171`) |
| `structure_rmsd: expected a [atom, field] PDB form for the mobile structure, got [...]` | wrong rank/dims on `in-0` (`:176-179`) |
| `structure_rmsd: the reference form has no 'x' column` | missing coordinate column (`:182`) |
| `structure_rmsd: the mobile structure contains no atoms` | empty `in-0` (`:185`) |
| `structure_rmsd: the reference structure contains no atoms` | empty `in-1` (`:187`) |
| `structure_rmsd: no atoms are left after the heavy-atom/atom-name filter` | `atom_names` removed everything, or the form has no element information and every atom looked like hydrogen (`:200`) |
| `structure_rmsd: at least three matched atoms are required for a superposition, found {n}` | identity match produced < 3 atoms (`:221-224`) |
| `structure_rmsd: fit_residues must cover at least three matched atoms, found {n}` | spans too tight (`:250-253`) |
| `structure_rmsd: fit_residues entry 'X' is not of the form A:12-20 or A:12` | malformed span (`:48-50`) |
| `structure_rmsd: fit_residues does not name a chain` / `chain 'Z' is not in the structure (available chains: [...])` | span references a missing chain (`:55`, `:57-60`) |
| `structure_rmsd: fit_residues range 'A:x' is not numeric` | non-numeric span (`:66-68`) |
| `structure_rmsd: fit_residues range 'A:20-10' starts after it ends` | reversed range (`:75`) |

**SILENT** — a wrong but non-failing result:

* **SILENT** chain ids that differ between model and reference (e.g. a binder predicted
  as chain `A` against a crystal chain `B`) match **zero** atoms; the step fails only
  because of the three-atom guard, and with three coincidental matches it would report a
  meaningless RMSD.
* **SILENT** `atom_names: "CA"` on a structure whose C-alpha is written `C1` (mmCIF
  alias) leaves nothing and raises; but `atom_names: "ca"` is silently upper-cased and
  works, while a typo such as `"Cα"` removes everything without naming the culprit.
* **SILENT** `min_rmsd` is applied after the fit, so raising it never changes `info.rmsd`
  even though the visible table shrinks.
* **SILENT** `n_atoms` counts *matched* atoms of that residue; a partially matched
  residue (e.g. only `CA` present on one side) reports a clean RMSD over fewer atoms.

## 7. Complexity and resources

Let *N* and *M* be the atom counts of the two inputs and *K* the matched atoms.

* Masking and column decoding: `O(N + M)` (`src/task/step/steps/structure_rmsd.py:188-200`).
* Matching: one dictionary build over the reference (`O(M)`) and one lookup pass over the
  mobile (`O(N)`) — `:202-218`.
* Fit: one Kabsch on `K_fit` atoms, `O(K_fit)`, dominated by the 3×3 SVD (`:257-259`).
* Per-atom residuals: `O(K)` (`:261`); per-residue aggregation: `O(K)` (`:271-281`).
* Sort: `O(R log R)` for `R` output rows (`:288-293`).
* Space: `O(K)` coordinate/label arrays plus the output table; no pairwise matrix, so a
  100 000-atom complex stays linear.

Port count: 2 inputs on the current canvas (limit 20). Practical limit: the step is
memory-light and CPU-only; a full-atom complex of ~10⁵ atoms finishes in seconds.

## 8. Environment, dependencies, resources

* **Environment**: `core` (shared runtime). No isolated environment, no preparation.
* **Python packages**: `numpy` only, plus `src.core` and `_protein_common`
  (`src/task/step/steps/structure_rmsd.py:11-20`). `numpy>=1.26` is part of the `core`
  environment (`library/seed/operon/environments.json`).
* **External binaries**: none. **GPU**: not used (`supports_cuda: false` in the
  descriptor).
* **External resources**: none — both structures are port inputs, so no path is resolved
  on the execution host.
* **Degradation**: nothing to prepare; a missing structure is a graph/preparation error,
  not a runtime one.

## 9. Recommended usage (verified recipes)

```json
{
  "schema_version": 2,
  "name": "C-alpha RMSD of a predicted model against a reference",
  "base_dir": "examples/quickstart",
  "nodes": [
    {"id": "model", "kind": "source", "title": "model",
     "source": {"reader": "PdbReader", "path": "data/model.pdb",
                "dims": ["atom", "field"], "labels": {"atom": "auto", "field": "builtin"}}},
    {"id": "ref", "kind": "source", "title": "reference",
     "source": {"reader": "PdbReader", "path": "data/1L2Y.pdb",
                "dims": ["atom", "field"], "labels": {"atom": "auto", "field": "builtin"}}},
    {"id": "rmsd", "kind": "operator", "operator": "structure_rmsd", "title": "RMSD",
     "params": {"atom_dim": "atom", "field_dim": "field", "residue_dim": "residue",
                "atom_names": "CA", "fit_residues": "", "min_rmsd": 0.0,
                "output": "rmsd"}}
  ],
  "edges": [
    {"id": "m-r", "source": "model", "target": "rmsd", "targetHandle": "in-0", "sourceHandle": "out"},
    {"id": "f-r", "source": "ref", "target": "rmsd", "targetHandle": "in-1", "sourceHandle": "out"}
  ]
}
```

| do | don't |
| --- | --- |
| set `atom_names: "CA"` for a model-vs-crystal comparison | leave it empty and then wonder why side-chain rotamers dominate the RMSD |
| keep chain ids consistent between the two inputs | rely on the step to translate chain names — matching is identity-based |
| read `info.rmsd` for the global number and the table for localisation | average the per-residue column and call it the global RMSD (different atoms, different weights) |
| use `fit_residues` to exclude a flexible tag | use `min_rmsd` to "fix" the fit — it only filters rows |

**Proving job**: `exec-c4cb71cbd22f469f93a0a2946bfa81e5` (T03, step s6) and
`exec-e50a01a7c3df42b6906c858fd9b21879` (`l2y-tm.s4`), both `ok`.
Preceding readers: two `PdbReader`/`MmCifReader` nodes (or one reader plus a
`structure_extract_chain` output). Following exporter: `artifact_export` of the form, or
`metrics_summary`.

## 10. Pitfalls

1. **Everything filtered out.** Symptom:
   `structure_rmsd: no atoms are left after the heavy-atom/atom-name filter`. Root cause:
   `atom_names` names atoms that do not exist in this file, or the form has neither
   `element` nor a usable `atom_name` (`src/task/step/steps/structure_rmsd.py:194-197`,
   `_protein_common.heavy_atom_mask`). Fix: drop `atom_names` and inspect the reader
   labels.
2. **Zero matches.** Symptom:
   `structure_rmsd: at least three matched atoms are required for a superposition, found 0`.
   Root cause: chain ids or residue numbering differ between the two inputs (`:202-206`).
   Fix: extract/rename the chain first (`structure_extract_chain`).
3. **Empty table.** Symptom: the run succeeds but the form has zero rows. Root cause:
   `min_rmsd` above every residue's value (`:283-287`). Fix: lower it or read `info.rmsd`.
4. **Fit spans rejected.** Symptom:
   `fit_residues chain 'B' is not in the structure (available chains: ['A'])`. Root
   cause: spans are validated against the matched chains (`:57-60`). Fix: use a real
   chain id.
5. **Wrong category.** The descriptor says `Machine Learning` although the operator is a
   geometric metric. Recorded as a contract gap; it does not affect execution.
6. **Column names.** Do not look for `distance`/`occupancy` columns — the form emits
   `rmsd` and `n_atoms` (`:305-325`).

## 11. Pre-submit checklist

- [ ] `operon_context` shows both `in-0` and `in-1` wired.
- [ ] `atom_names` matches the atom naming of **both** files.
- [ ] `operon_validate` ready; both readers resolve their paths.
- [ ] After the run: `info.matched_atoms` ≥ 3 and `info.fit_atoms` == `info.matched_atoms`
      when `fit_residues` is empty.
- [ ] Sanity number: for two copies of the same file, `info.rmsd` must be `0.000` and
      every row `0.0`; for a 1 Å perturbation of one atom, the fitted RMSD must stay below
      that perturbation.
- [ ] Expected output shape: one row per matched residue × 2 statistics.

## 12. Evidence

| item | value |
| --- | --- |
| task | `T03-AlphaFold2-pLDDT-confidence` (steps s6 and `l2y-tm.s4`) |
| jobs | `exec-c4cb71cbd22f469f93a0a2946bfa81e5`, `exec-e50a01a7c3df42b6906c858fd9b21879` |
| status | both `ok` |
| exported evidence | `export()` returns `rmsd` (4 dp), `fit_atoms`, `matched_atoms`, `residues`, `mobile_chains`, `reference_chains` (`src/task/step/steps/structure_rmsd.py:327-334`) |
| coverage | `docs/ops-sop/_generated/verified_usage.json`, key `structure_rmsd` |

### Artifact checksums

| artifact | bytes | md5 | what it proves |
| --- | --- | --- | --- |
| `T03-AlphaFold2-pLDDT-confidence/results/req-2193fa354f553c55b4330e06/results/artifacts/exports/c38fb61bbb0b4a62aeee988b8cf59c78/t03v_rmsd_ubq.csv` | 2464 | `5b5a2f10b1a8237ed2e4a4a4f9e2f7e4` | per-residue RMSD export, header `residue,rmsd,n_atoms` |

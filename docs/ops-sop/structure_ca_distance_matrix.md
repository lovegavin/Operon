---
id: structure_ca_distance_matrix
kind: operator
title: Pairwise C-alpha distance matrix of a structure
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.structure_ca_distance_matrix:StructureCaDistanceMatrixStep
category: Machine Learning
env: core
verified_verdict: full
sop_version: 1
verified_jobs: [exec-82230242883a484eb499c2ebfb6daf33]
verified_tasks: [T04-protein-family-conservation]
updated: 2026-11-29
---

# structure_ca_distance_matrix — pairwise C-alpha distances

## 0. Contract in one paragraph

`structure_ca_distance_matrix` reads one structure form, keeps **one C-alpha atom per
residue** (first occurrence wins), optionally restricted to a set of chains, and emits the
dense `N × N` Euclidean matrix of C-alpha separations in Ångström. Both output axes carry
the same residue labels (`chain:resname:number`), so row *i*, column *j* is the distance
between residue *i* and residue *j*; the diagonal is zero and the matrix is symmetric.
The distances are computed in the input frame and are therefore invariant under rotation
and translation — no superposition is performed. The output is a 2-D
`[residue_dim, other_residue_dim]` form with `float32` data.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `structure_ca_distance_matrix` |
| kind | operator (Step, SDK protocol v3) |
| entry point | `src.task.step.steps.structure_ca_distance_matrix:StructureCaDistanceMatrixStep` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| category | `Machine Learning` (descriptor value; the metric is geometric — taxonomy oddity, §10) |
| environment | `core` |
| canonical source | `src/task/step/steps/structure_ca_distance_matrix.py` (187 lines) |
| descriptor | `docs/ops-sop/_generated/descriptors/structure_ca_distance_matrix.json` |
| inputs arity | `1` |

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[atom_dim, field_dim]` | open: reader-supplied | 2-D numeric structure form with columns `atom_name`, `chain`, `residue_number`, `resname`, `x`, `y`, `z` (plus optional `element`) | yes | `structure_ca_distance_matrix: a PDB form with dims [atom, field] is required, got [...]` (`src/task/step/steps/structure_ca_distance_matrix.py:136-140`) |
| `out` | `[residue_dim, other_residue_dim]` | **both** axes: the same residue labels, in structure order | 2-D numeric `float32`, `N × N` | produced | — |

Axis labels are attached to both axes from the same list
(`src/task/step/steps/structure_ca_distance_matrix.py:156-162`), which is what makes the
matrix self-describing: a downstream tool can read row/column headers instead of
guessing residue order.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | `src/task/step/steps/structure_ca_distance_matrix.py:163-169` | no | `NaN`; the matrix itself has no missing entries |
| `n_residues` | same | no | number of retained residues (= matrix order) |
| `residues` | same | no | the ordered residue labels |
| `chains` | same | no | sorted chain ids actually present after filtering |
| `unit` | same | no | `"A"` |

The export summary adds off-diagonal statistics (`:172-179`): `n_residues`, `chains`,
`min_distance`, `max_distance`, `mean_distance` — all computed on the strictly
off-diagonal entries, so the zeros do not drag the mean down.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `atom_dim` | string | `"atom"` | axis name | no | atom axis of the input | wrong dims → `... a PDB form with dims [atom, field] is required, got [...]` (`:136-140`) |
| `field_dim` | string | `"field"` | axis name | no | every column lookup uses this axis | missing column → `the PDB form has no 'resname' column` (`library/seed/src/task/step/steps/_structure_common.py:19-24`) |
| `residue_dim` | string | `"residue"` | axis name | no | name of axis 0 | must differ from `other_residue_dim` (`:130-133`) |
| `other_residue_dim` | string | `"residue_b"` | axis name | no | name of axis 1 | same |
| `chains` | string | `""` | comma/space separated chain ids; empty = every chain | no | keeps only C-alphas whose chain is listed | a requested chain with no retained C-alpha → `structure_ca_distance_matrix: chain(s) X were not found in the structure form` (`:146-153`) |
| `output` | string | `"ca_distances"` | any context key | no | context key receiving the matrix | — |

### chains

The filter is applied inside the C-alpha scan
(`src/task/step/steps/structure_ca_distance_matrix.py:36-37`), so the matrix order follows
the surviving residues in file order. The post-check at `:146-153` compares the
requested chain list with the chains **that actually produced a C-alpha entry** — a chain
that exists in the file but has no `CA` atoms is reported as "not found", which is the
intended diagnostic but reads oddly for a partially modelled chain.

### residue_dim / other_residue_dim

Both axes must have distinct names, because the form's label map is keyed by axis name.
The default pair `residue` / `residue_b` is safe; two identical names would make the
label map ambiguous, which is why the step rejects it before doing any work.

## 4. Code logic (step by step)

1. **Parameter read** (`src/task/step/steps/structure_ca_distance_matrix.py:123-129`):
   the four axis names, the output key and the chain list (split on commas/spaces).
2. **Axis guard** (`:130-133`): the two residue axes must differ.
3. **Form guard** (`:136-140`): the input must be exactly `[atom_dim, field_dim]`.
4. **C-alpha extraction** (`ca_atoms`, `:13-50`):
   * required columns are checked first (`:15-16`);
   * the atom-name, chain, residue-number and resname columns are decoded through the
     form's encoders (`:17-20`);
   * coordinates are taken from the `x`/`y`/`z` columns (`:21-27`);
   * heavy atoms only (`:27`), then `atom_name == "CA"` (`:33`), then the chain filter
     (`:36-37`);
   * the first C-alpha per `(chain, residue_number)` wins (`:38-41`);
   * the label is `f"{chain}:{resname}:{number}"` (`:44`), with blank/`nan` resnames
     replaced by `UNK` (`_resname`, `:53-57`).
5. **Size guard** (`:142-145`): at least two residues are needed for a matrix.
6. **Chain post-check** (`:146-153`): every requested chain must be represented.
7. **Matrix** (`distance_matrix`, `:60-63`): broadcast difference
   `coords[:, None, :] - coords[None, :, :]`, then `sqrt(sum(diff*diff, axis=-1))`,
   cast to `float32` (`:155`).
8. **Publication** (`:156-171`): dims, both label maps, info table, `validate()`;
   the off-diagonal summary and the printed range follow (`:172-184`).

**Missing-value policy.** Residues without a C-alpha are dropped, never padded, so the
matrix order can be shorter than the residue count of the file. `missing_code` is
declared for contract uniformity only — no cell is ever missing.

**Insertion codes are ignored.** The dedupe key is `(chain, str(residue_number))`
(`src/task/step/steps/structure_ca_distance_matrix.py:38`), so two residues with the same
number and different insertion codes collapse onto the first one. This differs from
`structure_rmsd`, whose key includes the insertion code.

## 5. Mathematics

### Definition

For retained C-alpha positions `p_1 … p_N ∈ ℝ³`:

```
D[i, j] = ‖ p_i − p_j ‖₂ = sqrt( (x_i−x_j)² + (y_i−y_j)² + (z_i−z_j)² )
```

(`src/task/step/steps/structure_ca_distance_matrix.py:60-63`). The implementation
computes it by broadcasting, i.e. the full `N×N×3` difference tensor is materialised
before the norm is taken — see §7 for the memory consequence.

### Properties the step relies on

* **Symmetry**: `D = Dᵀ`, because the norm is symmetric. The code computes both
  triangles (no symmetry shortcut), so every value appears twice.
* **Zero diagonal**: `D[i,i] = 0` exactly (identical coordinates). The step's own
  summary excludes the diagonal (`np.eye` mask, `:172-179`).
* **Frame invariance**: distances do not change under rotation or translation, so no
  superposition is needed and two structures can be compared by their matrices even when
  they were solved in different crystal frames.
* **No periodic images**: the input is a single model; a crystal contact across a
  periodic boundary is reported as the large intra-cell distance it is.

### Interpretation

* A C-alpha separation below ~8 Å is the usual coarse-grained definition of an amino-acid
  contact; ~5–6 Å is a tight contact. Thresholding the matrix therefore yields a contact
  map without any extra operator.
* The matrix is the natural input for distance-based structure comparison (e.g. a
  difference matrix `D_A − D_B` needs no alignment) and for contact-map losses.
* Units are Ångström and the label list fixes the mapping from index to residue, so a
  matrix is comparable across runs only when the two label lists agree.

## 6. Boundaries and failure modes

| precondition | why it is required | enforced at |
| --- | --- | --- |
| input is 2-D with `[atom_dim, field_dim]` | the column model needs the field axis | `src/task/step/steps/structure_ca_distance_matrix.py:136-140` |
| columns `atom_name`, `chain`, `residue_number`, `resname`, `x`, `y`, `z` | extraction and labelling | `:15-16` |
| ≥ 2 residues with a C-alpha | a 1×1 matrix is useless and usually a filtering bug | `:142-145` |
| every requested chain yields a C-alpha | otherwise the caller's intent was not met | `:146-153` |
| the two residue axis names differ | label-map ambiguity | `:130-133` |

| verbatim error | condition |
| --- | --- |
| `structure_ca_distance_matrix: residue_dim and other_residue_dim must differ` | both axis names equal (`:131-133`) |
| `structure_ca_distance_matrix: a PDB form with dims [atom, field] is required, got ['atom', 'field', 'extra']` | wrong rank/dims (`:137-140`) |
| `the PDB form has no 'resname' column` | a required column is absent (`library/seed/src/task/step/steps/_structure_common.py:24`) |
| `structure_ca_distance_matrix: at least two residues with a CA atom are required` | fewer than two C-alphas survived (`:143-145`) |
| `structure_ca_distance_matrix: chain(s) B were not found in the structure form` | requested chain produced no C-alpha (`:150-153`) |

**SILENT** — a wrong but non-failing result:

* **SILENT** insertion codes: residues `42` and `42A` collapse into one entry; the
  matrix is one row short with no warning (`:38-41`).
* **SILENT** alternate conformations: the first C-alpha per residue wins, so an
  alternate location with slightly different coordinates is silently discarded.
* **SILENT** chain aliasing: a structure whose chain column carries mmCIF
  `label_asym_id` values (`A`, `B`) matches the parameter, but a file whose chains are
  author ids with different names will select nothing and trip the "not found" error
  rather than mis-selecting.
* **SILENT** the coordinate lookup indexes the label map with the literal `x`/`y`/`z`
  (`:21-27`) while the column *check* is alias-aware
  (`library/seed/src/task/step/steps/_structure_common.py:19-24`); a reader that labelled
  the column `Cartn_x` passes the check and then fails with a `KeyError`, i.e. a contract
  inconsistency rather than a clean StepError.

## 7. Complexity and resources

Let *N* be the number of atoms in the input, *R* the number of retained residues, and
*C* the number of chains.

* Column decoding and the C-alpha scan: `O(N)` time, `O(R)` space
  (`src/task/step/steps/structure_ca_distance_matrix.py:13-50`).
* Difference tensor: `O(R²)` **temporary** memory for the `(R, R, 3)` broadcast
  (`:61`), before the norm reduces it to `O(R²)`.
* Output: `O(R²)` `float32` values, i.e. `4R²` bytes — 4 MB at `R = 1 000`, 36 MB at
  `R = 3 000`, 400 MB at `R = 10 000`.
* Time is `O(R²)` with a small constant; a 500-residue chain (≈125 000 cells) is
  instantaneous, a 3 000-residue complex is seconds but the form is already large enough
  that exporting it dominates.

Practical limit: keep `R` below a few thousand residues, and prefer a chain filter for
multi-chain complexes — the matrix is dense by design, so there is no sparse mode.
Port count: 1 input (limit 20), so nothing about the graph limits size.

## 8. Environment, dependencies, resources

* **Environment**: `core` (shared runtime). No preparation step.
* **Python packages**: `numpy` only, plus `src.core` and the helper modules
  (`src/task/step/steps/structure_ca_distance_matrix.py:3-11`).
* **External binaries**: none. **GPU**: not used.
* **External resources**: none — the structure arrives through `in-0`.
* **Degradation**: nothing to prepare; a missing column or a wrong rank is a runtime
  `StepError` naming the cause.

## 9. Recommended usage (verified recipes)

```json
{
  "schema_version": 2,
  "name": "C-alpha distance matrix of one chain",
  "base_dir": "examples/quickstart",
  "nodes": [
    {"id": "structure", "kind": "source", "title": "structure",
     "source": {"reader": "PdbReader", "path": "data/model.pdb",
                "dims": ["atom", "field"], "labels": {"atom": "auto", "field": "builtin"}}},
    {"id": "matrix", "kind": "operator", "operator": "structure_ca_distance_matrix",
     "title": "CA distances",
     "params": {"atom_dim": "atom", "field_dim": "field",
                "residue_dim": "residue", "other_residue_dim": "residue_b",
                "chains": "A", "output": "ca_distances"}}
  ],
  "edges": [
    {"id": "s-m", "source": "structure", "target": "matrix",
     "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

| do | don't |
| --- | --- |
| filter to the chain of interest | feed a 20-chain complex and export a 10⁴×10⁴ matrix |
| use the off-diagonal `min/max/mean` export for a quick sanity check | read the mean including the diagonal (zeros bias it) |
| compare matrices whose label lists are identical | compare raw index order across runs with different chain filters |
| remember the metric is superposition-free | align the structures first "to be safe" — distances do not need it |

**Proving job**: `exec-82230242883a484eb499c2ebfb6daf33` (T04, step s7), status `ok`.
Preceding reader: `PdbReader` / `MmCifReader`, or a `structure_extract_chain` output.
Following exporter: `artifact_export` (the dense matrix is usually written to disk rather
than to a report).

## 10. Pitfalls

1. **One row short.** Symptom: fewer rows than residues. Root cause: residues without a
   C-alpha are dropped, and insertion-code variants collapse onto the same key
   (`src/task/step/steps/structure_ca_distance_matrix.py:33-41`). Fix: check
   `info.n_residues` against the expected residue count.
2. **`chain(s) ... were not found`.** Symptom: the requested chain exists yet the run
   fails. Root cause: the post-check compares against chains that produced a C-alpha
   entry, not against the file (`:146-153`). Fix: drop `chains` or fix the chain id.
3. **KeyError instead of StepError.** Symptom: a raw `KeyError: 'x'`. Root cause: the
   column check is alias-aware but the coordinate extraction indexes the literal label
   (`:21-27` vs `library/seed/src/task/step/steps/_structure_common.py:19-24`). Fix: read
   the file so the coordinate columns are labelled `x`/`y`/`z` (the builtin PDB reader
   does).
4. **Huge artifact.** Symptom: an export of hundreds of MB. Root cause: dense `O(R²)`
   output by design (§7). Fix: chain filter, or a different operator (contact counts are
   not produced here).
5. **Same-name axes.** Symptom: `residue_dim and other_residue_dim must differ`. Fix:
   keep the defaults or pick two distinct names.

## 11. Pre-submit checklist

- [ ] `operon_context` shows one edge into `in-0`.
- [ ] `chains` matches the chain ids really present in the file.
- [ ] `operon_validate` ready.
- [ ] After the run: the matrix is square, symmetric, zero on the diagonal, and
      `info.n_residues` equals both axis lengths.
- [ ] Sanity number: for a compact single-domain protein the off-diagonal max should be
      roughly the molecular diameter (tens of Å), and the mean typically 20–40 Å.
- [ ] Expected output shape: `N × N` `float32` with identical residue labels on both axes.

## 12. Evidence

| item | value |
| --- | --- |
| task | `T04-protein-family-conservation` (step s7) |
| job | `exec-82230242883a484eb499c2ebfb6daf33` |
| status | `ok` |
| exported evidence | `export()` returns `n_residues`, `chains`, `min_distance`, `max_distance`, `mean_distance` over the off-diagonal (`src/task/step/steps/structure_ca_distance_matrix.py:181-187`) |
| coverage | `docs/ops-sop/_generated/verified_usage.json`, key `structure_ca_distance_matrix` |

### Artifact checksums

| artifact | bytes | md5 | what it proves |
| --- | --- | --- | --- |
| `T04-protein-family-conservation/results/req-3b54e6866881f334609d1c68/results/artifacts/exports/db1f226eae4a44939d130a9cb818f332/t04_1ubq_ca_distances.csv` | 107443 | `6eecf79de2de12d352a2d7e37b106a86` | C-alpha distance matrix export, first column `residue`, one column per `A:RES:N` |

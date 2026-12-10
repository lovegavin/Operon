# structure_relax_openmm

## Purpose

Energy-minimise one protein structure with OpenMM (vacuum, amber14, CUDA) so that
steric clashes left behind by a folding model can be judged fairly.

## Input

* one structure `Form`, dims `[atom, field]`.
* Column encoders may be present (`chain`, `residue_number`, `resname`,
  `atom_name`, `element`, `altloc`, `insertion_code`). They are decoded with
  `decoded_columns(...)`, which returns **numpy arrays**, not lists.

Pass exactly one complex per call. A `[design, atom, field]` stack is rejected:
call the operator once per design.

## Output

* structure `Form` `[atom, field]` (relaxed coordinates, same atom order contract).
* `info`: `initial_energy_kj_mol`, `final_energy_kj_mol`, `n_atoms`, `n_iterations`.

## Parameters

| name | default | meaning |
|---|---|---|
| `python_executable` | operon alphafold2 env python | interpreter that has `openmm` + `pdbfixer` |
| `forcefield` | `amber14-all.xml` | OpenMM force field |
| `platform` | `CUDA` | `CUDA` / `CPU` |
| `device` | `0` | CUDA device index |
| `max_iterations` | `2000` | minimisation steps |
| `timeout_seconds` | `900` | subprocess timeout |
| `filename` | `input.pdb` | staging file name |
| `atom_dim` / `field_dim` | from form | dimension labels |
| `output` | required | output name |

## Pitfalls (all observed in production)

1. **Never write `decoded_columns(...) or fallback`.** With encoders the decoder
   returns an array and `array or x` raises
   `The truth value of an array with more than one element is ambiguous`.
   Use `value = decoded_columns(...); col = fallback if value is None else value`.
2. Masking with decoded arrays has the same trap: `if bool(flag[index])` on an
   array fails — use `bool(np.asarray(flag[index]).item())`.
3. Vacuum minimisation is **not** a folding check. It removes soft clashes; a
   binder that leaves the epitope during minimisation was never bound.
4. Minimisation can diverge (`final_energy > initial_energy`). Treat
   non-convergence as "geometry untested", never as a pass.
5. The relaxed PDB is written under the job temp dir; read it back through the
   operator, do not expect a workspace artifact.
